"""
POST /vendor/bills/sync — pull bill state from Zoho and refresh local rows.
The "Sync Zoho" button on the bills page calls this.

Two modes:

1. **Full sync** (default, when `bill_id` is None):
   - Pulls ALL bills from Zoho via `/bills` (paginated).
   - For each Zoho bill: get full detail.
     * If a local `vendor_bills` row exists (matched by `zoho_bill_id`) → UPDATE it.
     * Otherwise → INSERT a new `vendor_bills` row (bill_type='external'),
       provided we can resolve its Zoho vendor_id to a local vendors.id
       (run vendor sync first if not). Bills from unknown vendors are skipped
       at the header level but their line items are still captured.
   - Line items are always persisted into `inventory_bill_lines` so the
     Movement Log can show bill numbers.

2. **Single-bill sync** (webhook path, when `bill_id` is given):
   - Refreshes just the one local vendor_bills row + its line items.
   - Skips the Zoho list pull entirely.

Status mapping (full or single):
  - open/overdue → 1 (UNPAID)
  - paid → 2 (PAID)
  - partially_paid → 3 (PARTIALLY_PAID)
  - void/voided/cancelled → soft-delete (is_active=0)
  - last_synced_at = now on every touched row.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.vendors.bills.constants import VendorBillStatus
from app.crud.vendors.bills.helpers import is_role_allowed_for_bills
from app.crud.vendors.zoho.client import ZohoBooksClient
from app.models.model import InventoryBillLine, InventoryItem, Vendor, VendorBill
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_PAID_STATUSES = {"paid"}
_PARTIALLY_PAID_STATUSES = {"partially_paid"}
_VOID_STATUSES = {"void", "voided", "cancelled"}


def sync_vendor_bills_from_zoho(
    *,
    employees_db: Session,
    reimbursement_db: Session,
    projects_db: Session,
    current_user: dict,
    bill_id: Optional[int] = None,
):
    """
    If `bill_id` is given, sync just that bill. Otherwise sync all active
    bills.

    `projects_db` is required because line items land in
    inventory_bill_lines (projects DB), even though the bill header is in
    reimbursement DB.
    """
    if not is_role_allowed_for_bills(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to sync vendor bills."
        )

    try:
        zoho_client = ZohoBooksClient(employees_db=employees_db)
    except RuntimeError as e:
        return ErrorResponse(code=4001, message=f"Zoho client init failed: {e}")

    # Build the list of zoho_bill_ids to process. In single-bill (webhook)
    # mode we resolve from the local row; in full-sync mode we pull from
    # Zoho's /bills paginated list.
    if bill_id is not None:
        local_b = (
            reimbursement_db.query(VendorBill)
            .filter(VendorBill.id == bill_id, VendorBill.is_active == 1)
            .first()
        )
        if not local_b:
            return SuccessResponse(
                code=200,
                message="No bills to sync.",
                data={"updated": 0, "paid_now": 0, "voided_now": 0, "errors": []},
            )
        zoho_bill_ids = [local_b.zoho_bill_id]
    else:
        zoho_bill_ids = _list_all_zoho_bill_ids(zoho_client)

    if not zoho_bill_ids:
        return SuccessResponse(
            code=200,
            message="No bills found on Zoho.",
            data={"updated": 0, "paid_now": 0, "voided_now": 0, "errors": []},
        )

    # Pre-fetch all matching local rows for the IDs we're about to process,
    # keyed by zoho_bill_id. Misses are fine — those bills exist only on
    # Zoho and will be INSERTED below (true upsert, like vendors/items sync).
    local_by_zoho_id = {
        b.zoho_bill_id: b
        for b in reimbursement_db.query(VendorBill)
        .filter(VendorBill.zoho_bill_id.in_([str(z) for z in zoho_bill_ids]))
        .all()
    }

    # Resolve Zoho vendor_id (contact_id) → local vendors.id in one query.
    # Needed so newly-imported Zoho-only bills get a proper vendor_id.
    vendor_by_zoho_contact_id = {
        v.zoho_contact_id: v.id
        for v in employees_db.query(Vendor)
        .filter(Vendor.zoho_contact_id.isnot(None))
        .all()
    }

    updated = 0
    created = 0
    paid_now = 0
    voided_now = 0
    skipped_unknown_vendor = 0
    errors = []
    now = datetime.utcnow()

    for zid in zoho_bill_ids:
        zid_str = str(zid)
        try:
            resp = zoho_client.get_bill(zid_str)
        except RuntimeError as e:
            errors.append({"zoho_bill_id": zid_str, "reason": str(e)})
            continue

        zoho_bill = resp.get("bill") or {}
        zoho_status = zoho_bill.get("status")
        zs = (zoho_status or "").lower()
        bill_voided = zs in _VOID_STATUSES

        sub_total = float(zoho_bill.get("sub_total") or 0)
        tax_total = float(zoho_bill.get("tax_total") or 0)
        grand_total = float(zoho_bill.get("total") or sub_total)
        balance = float(zoho_bill.get("balance") or 0)
        new_code = VendorBillStatus.code_from_zoho(zoho_status)

        b = local_by_zoho_id.get(zid_str)
        if b is not None:
            # ── UPDATE: refresh existing local vendor_bills row ──
            b.sub_total = round(sub_total, 2)
            b.tax_amount = round(tax_total, 2)
            b.billed_amount = round(grand_total, 2)
            b.balance = round(balance, 2)
            b.amount_difference = round((b.actual_amount or 0) - grand_total, 2)
            b.zoho_status = zoho_status
            b.last_synced_at = now

            if bill_voided:
                if b.is_active == 1:
                    b.is_active = 0
                    voided_now += 1
                b.status = 0
            elif zs in _PAID_STATUSES:
                if b.status != VendorBillStatus.PAID:
                    b.status = VendorBillStatus.PAID
                    b.paid_at = now
                    paid_now += 1
            elif zs in _PARTIALLY_PAID_STATUSES:
                b.status = VendorBillStatus.PARTIALLY_PAID
                if b.paid_at is None:
                    b.paid_at = now
            elif new_code is not None:
                b.status = new_code
            # else: unmapped status → leave b.status as-is
            updated += 1
        else:
            # ── INSERT: this bill exists on Zoho but not in our DB ──
            # Resolve vendor by Zoho contact_id. If unknown, skip header
            # creation (line items still get persisted below with NULL vendor).
            zoho_contact_id = zoho_bill.get("vendor_id")
            local_vendor_id = vendor_by_zoho_contact_id.get(
                str(zoho_contact_id) if zoho_contact_id is not None else None
            )
            if not local_vendor_id:
                skipped_unknown_vendor += 1
                errors.append({
                    "zoho_bill_id": zid_str,
                    "reason": (
                        f"Vendor not synced locally (zoho_contact_id="
                        f"{zoho_contact_id}). Run vendor sync first."
                    ),
                })
            else:
                bill_number = zoho_bill.get("bill_number") or zid_str
                bill_date = _parse_bill_date(zoho_bill.get("date")) or _parse_bill_date(
                    zoho_bill.get("bill_date")
                ) or now.date()
                due_date = _parse_bill_date(zoho_bill.get("due_date"))

                if bill_voided:
                    status_val = 0
                    is_active_val = 0
                elif zs in _PAID_STATUSES:
                    status_val = VendorBillStatus.PAID
                    is_active_val = 1
                elif zs in _PARTIALLY_PAID_STATUSES:
                    status_val = VendorBillStatus.PARTIALLY_PAID
                    is_active_val = 1
                elif new_code is not None:
                    status_val = new_code
                    is_active_val = 1
                else:
                    status_val = VendorBillStatus.UNPAID
                    is_active_val = 1

                new_bill = VendorBill(
                    id=generate_random_digit_id(employees_db),
                    zoho_bill_id=zid_str,
                    bill_number=bill_number,
                    vendor_id=local_vendor_id,
                    bill_type="external",  # Zoho-originated, not from our generate flow
                    bill_date=bill_date,
                    due_date=due_date,
                    period_start=None,
                    period_end=None,
                    actual_amount=round(grand_total, 2),  # no WFMS source rows; assume billed = actual
                    sub_total=round(sub_total, 2),
                    billed_amount=round(grand_total, 2),
                    amount_difference=0,
                    tax_amount=round(tax_total, 2),
                    balance=round(balance, 2),
                    status=status_val,
                    zoho_status=zoho_status,
                    notes=zoho_bill.get("notes"),
                    generated_by=current_user["employee_id"],
                    generated_at=now,
                    last_synced_at=now,
                    paid_at=now if status_val == VendorBillStatus.PAID else None,
                    is_active=is_active_val,
                )
                reimbursement_db.add(new_bill)
                reimbursement_db.flush()
                # Make sure line-item upsert below sees the new header
                b = new_bill
                local_by_zoho_id[zid_str] = new_bill
                created += 1
                if status_val == VendorBillStatus.PAID:
                    paid_now += 1
                if bill_voided:
                    voided_now += 1

        # ── Always persist line items, even for bills not in vendor_bills ──
        try:
            _sync_bill_lines(
                projects_db=projects_db,
                employees_db=employees_db,
                bill_row=b,                # may be None — handled inside helper
                zoho_bill_id=zid_str,
                zoho_bill=zoho_bill,
                bill_voided=bill_voided,
            )
        except Exception as e:
            projects_db.rollback()
            errors.append(
                {"zoho_bill_id": zid_str, "reason": f"line_items: {e}"}
            )

    reimbursement_db.commit()
    projects_db.commit()

    total_touched = updated + created
    return SuccessResponse(
        code=200,
        message=f"Synced {total_touched} bill(s) from Zoho ({created} new, {updated} updated).",
        data={
            "updated": updated,
            "created": created,
            "paid_now": paid_now,
            "voided_now": voided_now,
            "skipped_unknown_vendor": skipped_unknown_vendor,
            "errors": errors,
        },
    )


def _parse_bill_date(value):
    """Zoho returns bill_date as 'YYYY-MM-DD'. Map to a `date` or None."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _to_decimal(value) -> Decimal:
    """Zoho sends rate/quantity as strings or numbers; coerce to Decimal."""
    if value is None or value == "":
        return Decimal(0)
    try:
        return Decimal(str(value))
    except (TypeError, ValueError):
        return Decimal(0)


def _list_all_zoho_bill_ids(zoho_client: ZohoBooksClient) -> list:
    """
    Pull every bill_id from Zoho via paginated /bills.
    Used by full-sync mode to know what's actually on Zoho today.
    """
    out = []
    page = 1
    while True:
        resp = zoho_client.list_bills(page=page, per_page=200)
        bills = resp.get("bills") or []
        for b in bills:
            bid = b.get("bill_id")
            if bid:
                out.append(bid)
        page_context = resp.get("page_context") or {}
        if not page_context.get("has_more_page"):
            break
        page += 1
    return out


def _sync_bill_lines(
    *,
    projects_db: Session,
    employees_db: Session,
    bill_row: Optional[VendorBill],
    zoho_bill_id: str,
    zoho_bill: dict,
    bill_voided: bool,
):
    """
    Upsert inventory_bill_lines for one bill.

    `bill_row` is the matching local vendor_bills row, OR None if the bill
    exists only on Zoho. When None, vendor_bill_id and vendor_id on the
    persisted line rows stay NULL but bill_number / bill_date / line item
    data are still captured from the Zoho payload — enough for the
    Movement Log to surface the bill_number under `reference`.

    Behavior:
      - Bill voided → mark every line for this bill as is_active=0.
      - For each Zoho line with a real item_id (procurement picked an
        item from the dropdown, not free-text):
          * upsert by (zoho_bill_id, zoho_line_item_id)
          * resolve to local inventory_items.id when possible
      - Lines without a Zoho item_id (services, ad-hoc charges) are skipped.
      - Any prior line for this bill NOT in the new payload is soft-deleted.
    """
    if bill_voided:
        (
            projects_db.query(InventoryBillLine)
            .filter(InventoryBillLine.zoho_bill_id == zoho_bill_id)
            .update({"is_active": 0}, synchronize_session=False)
        )
        return

    # Fields with fallbacks — Zoho payload first, local row second.
    bill_number = zoho_bill.get("bill_number") or (bill_row.bill_number if bill_row else None)
    bill_date = _parse_bill_date(zoho_bill.get("bill_date")) or (bill_row.bill_date if bill_row else None)
    vendor_bill_local_id = bill_row.id if bill_row else None
    vendor_id = bill_row.vendor_id if bill_row else None
    zoho_line_items = zoho_bill.get("line_items") or []

    # Resolve Zoho item_ids → our local inventory_items.id in one query.
    zoho_item_ids = {
        li.get("item_id") for li in zoho_line_items if li.get("item_id")
    }
    item_map = {
        i.zoho_item_id: i.id
        for i in projects_db.query(InventoryItem)
        .filter(InventoryItem.zoho_item_id.in_(zoho_item_ids))
        .all()
    } if zoho_item_ids else {}

    # Fetch existing local lines for this bill — used for upsert + soft-delete sweep.
    existing_lines = (
        projects_db.query(InventoryBillLine)
        .filter(InventoryBillLine.zoho_bill_id == zoho_bill_id)
        .all()
    )
    existing_by_line_id = {row.zoho_line_item_id: row for row in existing_lines}
    seen_line_ids: set = set()

    for li in zoho_line_items:
        zoho_line_item_id = li.get("line_item_id")
        if not zoho_line_item_id:
            continue
        zoho_item_id = li.get("item_id")

        # Skip free-form / description-only lines (no item picked on Zoho).
        if not zoho_item_id:
            continue

        local_item_id = item_map.get(zoho_item_id)
        seen_line_ids.add(zoho_line_item_id)
        qty = _to_decimal(li.get("quantity"))
        rate = _to_decimal(li.get("rate"))

        row = existing_by_line_id.get(zoho_line_item_id)
        if row:
            row.bill_number = bill_number
            row.bill_date = bill_date
            row.vendor_bill_id = vendor_bill_local_id
            row.vendor_id = vendor_id
            row.zoho_item_id = zoho_item_id
            row.item_id = local_item_id
            row.quantity = qty
            row.rate = rate
            row.is_active = 1
        else:
            projects_db.add(
                InventoryBillLine(
                    id=generate_random_digit_id(employees_db),
                    vendor_bill_id=vendor_bill_local_id,
                    zoho_bill_id=zoho_bill_id,
                    zoho_line_item_id=zoho_line_item_id,
                    bill_number=bill_number,
                    bill_date=bill_date,
                    vendor_id=vendor_id,
                    zoho_item_id=zoho_item_id,
                    item_id=local_item_id,
                    quantity=qty,
                    rate=rate,
                    is_active=1,
                )
            )

    # Soft-delete lines removed on Zoho since last sync.
    for line_id, row in existing_by_line_id.items():
        if line_id not in seen_line_ids and row.is_active == 1:
            row.is_active = 0

    projects_db.flush()
