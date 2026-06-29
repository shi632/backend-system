"""
Generate a vendor bill — POST L2_ACCEPTED assignments to Zoho Books, persist
locally, mark assignments as BILLED.

Flow:
  1. Pick L2_ACCEPTED vendor_work_assignments (one vendor only).
  2. Resolve PO rate per assignment via WorkSite → PO → POType → POTypeActivity.
  3. POST to Zoho /bills with line items (no tax — user adds GST on Zoho).
  4. Insert vendor_bills row + N vendor_bill_assignments rows.
  5. Flip assignments → status=7 (BILLED), set vendor_bill_id.
"""

from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.config import ZOHO_SUBCONTRACTOR_ACCOUNT_ID
from app.crud.vendors.bills.constants import VendorBillStatus
from app.crud.vendors.bills.helpers import is_role_allowed_for_bills
from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.crud.vendors.zoho.client import ZohoBooksClient
from app.models.model import (
    Activity,
    POType,
    POTypeActivity,
    PurchaseOrder,
    Vendor,
    VendorBill,
    VendorBillAssignment,
    VendorWorkAssignment,
    WorkSite,
    WorkSiteActivity,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_L2_ACCEPTED = VendorWorkStatus.L2_ACCEPTED
_BILLED = VendorWorkStatus.BILLED
_STATUS_UNPAID = VendorBillStatus.UNPAID


def generate_vendor_bill(
    *,
    vendor_work_assignment_ids: List[int],
    bill_number: str,
    bill_date,
    due_date,
    notes: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_bills(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to generate vendor bills."
        )

    if not ZOHO_SUBCONTRACTOR_ACCOUNT_ID:
        return ErrorResponse(
            code=500,
            message="ZOHO_SUBCONTRACTOR_ACCOUNT_ID is not configured. Set it in env.",
        )

    requested_ids = list(dict.fromkeys(vendor_work_assignment_ids))

    # ── 1. Validate assignments ──
    assignments = (
        attendance_db.query(VendorWorkAssignment)
        .filter(VendorWorkAssignment.id.in_(requested_ids))
        .all()
    )
    found_ids = {a.id for a in assignments}
    missing = set(requested_ids) - found_ids
    if missing:
        return ErrorResponse(
            code=400, message=f"Assignments not found: {sorted(missing)}"
        )

    not_l2 = [
        {"id": a.id, "current_status": VendorWorkStatus.name(a.status)}
        for a in assignments
        if a.status != _L2_ACCEPTED
    ]
    if not_l2:
        return ErrorResponse(
            code=400,
            message="All assignments must be at status L2_ACCEPTED to be billed.",
            data={"invalid": not_l2},
        )

    vendor_ids = {a.vendor_id for a in assignments}
    if len(vendor_ids) != 1:
        return ErrorResponse(
            code=400,
            message="All assignments must belong to a single vendor.",
            data={"vendor_ids": sorted(vendor_ids)},
        )
    vendor_id = next(iter(vendor_ids))

    # ── 2. Vendor lookup ──
    vendor = employees_db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        return ErrorResponse(code=404, message=f"Vendor {vendor_id} not found.")
    if not vendor.zoho_contact_id:
        return ErrorResponse(
            code=400,
            message=(
                f"Vendor '{vendor.display_name}' has no zoho_contact_id. "
                "Sync vendors from Zoho before generating a bill."
            ),
        )

    # ── 3. bill_number unique per vendor ──
    existing = (
        reimbursement_db.query(VendorBill)
        .filter(
            VendorBill.vendor_id == vendor_id,
            VendorBill.bill_number == bill_number,
            VendorBill.is_active == 1,
        )
        .first()
    )
    if existing:
        return ErrorResponse(
            code=400,
            message=(
                f"A bill with bill_number '{bill_number}' already exists for this vendor."
            ),
        )

    # ── 4. Resolve rates ──
    wsa_ids = {a.work_site_activity_id for a in assignments}
    site_ids = {a.work_site_id for a in assignments}
    wsas = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(wsa_ids))
        .all()
        if wsa_ids
        else []
    )
    sites = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(site_ids)).all()
        if site_ids
        else []
    )
    wsa_map = {w.id: w for w in wsas}
    site_map = {s.id: s for s in sites}

    activity_ids = {wsa.activity_id for wsa in wsas}
    activities_map: dict = {}
    if activity_ids:
        for act in (
            projects_db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
        ):
            activities_map[act.id] = act

    po_ids = {s.purchase_order_id for s in sites if s and s.purchase_order_id}
    po_map: dict = {}
    if po_ids:
        for po in projects_db.query(PurchaseOrder).filter(PurchaseOrder.id.in_(po_ids)).all():
            po_map[po.id] = po

    po_type_map: dict = {}
    pt_ids: set = set()
    if po_ids:
        for pt in (
            projects_db.query(POType)
            .filter(POType.purchase_order_id.in_(po_ids), POType.is_active == 1)
            .all()
        ):
            po_type_map[(pt.purchase_order_id, pt.type_id)] = pt.id
            pt_ids.add(pt.id)

    pt_activity_amount: dict = {}
    if pt_ids:
        for pta in (
            projects_db.query(POTypeActivity)
            .filter(
                POTypeActivity.po_type_id.in_(pt_ids),
                POTypeActivity.is_active == 1,
            )
            .all()
        ):
            pt_activity_amount[(pta.po_type_id, pta.activity_id)] = pta.amount

    def resolve_rate(assignment) -> float:
        wsa = wsa_map.get(assignment.work_site_activity_id)
        site = site_map.get(assignment.work_site_id)
        if not wsa or not site or not site.purchase_order_id:
            return 0.0
        po_type_id = po_type_map.get((site.purchase_order_id, wsa.type_id))
        if not po_type_id:
            return 0.0
        amount = pt_activity_amount.get((po_type_id, wsa.activity_id))
        return float(amount or 0)

    # ── 5. Build Zoho payload ──
    line_items = []
    actual_amount = 0.0
    period_start = None
    period_end = None
    rate_by_assignment: dict = {}

    for a in assignments:
        rate = resolve_rate(a)
        rate_by_assignment[a.id] = rate

        wsa = wsa_map.get(a.work_site_activity_id)
        site = site_map.get(a.work_site_id)
        activity = activities_map.get(wsa.activity_id) if wsa else None
        activity_name = (
            getattr(activity, "name", None) if activity else None
        ) or "Activity"
        site_label = (
            getattr(site, "site_id", None)
            or getattr(site, "name", None)
            or f"site-{a.work_site_id}"
        )

        line_items.append(
            {
                "name": activity_name,
                "description": f"{site_label} – {activity_name}",
                "account_id": ZOHO_SUBCONTRACTOR_ACCOUNT_ID,
                "rate": rate,
                "quantity": 1,
            }
        )
        actual_amount += rate

        a_date = a.completed_at or a.accepted_at or a.created_at
        if a_date:
            d = a_date.date() if hasattr(a_date, "date") else a_date
            if period_start is None or d < period_start:
                period_start = d
            if period_end is None or d > period_end:
                period_end = d

    zoho_payload: dict = {
        "vendor_id": vendor.zoho_contact_id,
        "bill_number": bill_number,
        "date": bill_date.isoformat() if bill_date else None,
        "line_items": line_items,
    }
    if due_date:
        zoho_payload["due_date"] = due_date.isoformat()
    if notes:
        zoho_payload["notes"] = notes

    # ── 6. POST to Zoho ──
    try:
        zoho_client = ZohoBooksClient(employees_db=employees_db)
    except RuntimeError as e:
        return ErrorResponse(code=4001, message=f"Zoho client init failed: {e}")
    try:
        zoho_resp = zoho_client.create_bill(zoho_payload)
    except RuntimeError as e:
        return ErrorResponse(code=4001, message=f"Zoho create-bill failed: {e}")

    zoho_bill = zoho_resp.get("bill") or {}
    zoho_bill_id = zoho_bill.get("bill_id")
    if not zoho_bill_id:
        return ErrorResponse(
            code=502,
            message="Zoho did not return a bill_id.",
            data={"zoho_response": zoho_resp},
        )

    sub_total = float(zoho_bill.get("sub_total") or 0)
    tax_total = float(zoho_bill.get("tax_total") or 0)
    grand_total = float(zoho_bill.get("total") or sub_total)
    balance = float(zoho_bill.get("balance") or grand_total)
    zoho_status = zoho_bill.get("status")

    # ── 7. Persist locally ──
    now = datetime.utcnow()
    bill_row = VendorBill(
        id=generate_random_digit_id(employees_db),
        zoho_bill_id=str(zoho_bill_id),
        bill_number=bill_number,
        vendor_id=vendor_id,
        bill_type="service",
        bill_date=bill_date,
        due_date=due_date,
        period_start=period_start,
        period_end=period_end,
        actual_amount=round(actual_amount, 2),
        sub_total=round(sub_total, 2),
        billed_amount=round(grand_total, 2),
        amount_difference=round(actual_amount - grand_total, 2),
        tax_amount=round(tax_total, 2),
        balance=round(balance, 2),
        status=_STATUS_UNPAID,
        zoho_status=zoho_status,
        notes=notes,
        generated_by=current_user["employee_id"],
        generated_at=now,
        last_synced_at=now,
    )
    reimbursement_db.add(bill_row)
    reimbursement_db.flush()

    for a in assignments:
        link = VendorBillAssignment(
            id=generate_random_digit_id(employees_db),
            vendor_bill_id=bill_row.id,
            vendor_work_assignment_id=a.id,
            expected_amount=round(rate_by_assignment.get(a.id, 0.0), 2),
        )
        reimbursement_db.add(link)

    # ── 8. Flip assignments to BILLED ──
    for a in assignments:
        a.status = _BILLED
        a.vendor_bill_id = bill_row.id

    reimbursement_db.commit()
    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message="Bill generated successfully.",
        data={
            "id": bill_row.id,
            "zoho_bill_id": bill_row.zoho_bill_id,
            "bill_number": bill_row.bill_number,
            "grand_total": bill_row.billed_amount,
            "actual_amount": bill_row.actual_amount,
            "amount_difference": bill_row.amount_difference,
        },
    )
