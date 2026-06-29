"""Service orchestrator for the Vendor Balance Summary report.

Cross-DB strategy
-----------------
1. **employees DB** – list vendors that match the filters.
2. **reimbursement DB** – per-vendor SUM of ``vendor_bills.actual_amount``
   bucketed by status (PAID → billed, UNPAID/PARTIALLY_PAID → wip).
3. **attendance DB** – pull *un-billed* ``vendor_work_assignments``
   together with the work-site PO and the (type_id, activity_id) the
   assignment was scoped to.
4. **projects DB** – look up ``po_type_activities.amount`` for those
   (purchase_order_id, type_id, activity_id) triples.
5. Reduce to a per-vendor record and apply ``open = total - billed - wip``.

No cross-engine join is ever attempted; everything is stitched in
Python in line with ``docs/cross_db_manual_join_pattern.md``.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_vendor_balance
from app.crud.reports.finance.vendor_balance.formulas import (
    open_amount,
    round_money,
)
from app.crud.reports.finance.vendor_balance.queries import (
    get_activity_amount_map,
    get_bill_sums_by_vendor,
    get_unbilled_assignment_rows,
    get_vendors,
)
from app.crud.vendors.constants import VendorType
from app.schemas.reports._common import VendorRef
from app.schemas.reports.finance import (
    VendorBalanceFilter,
    VendorBalanceRecord,
    VendorBalanceResponse,
)


def _vendor_type_label(type_id: int | None) -> str:
    """Return a display label for a vendor type code."""
    if type_id is None:
        return "Unassigned"
    return VendorType.LABELS.get(type_id, f"Type {type_id}")


def _vendor_ref(
    vendor_id: int, vendor_code: str | None, display_name: str | None
) -> VendorRef:
    return VendorRef(
        id=vendor_id,
        vendor_code=vendor_code or f"VND-{vendor_id}",
        vendor_name=display_name or (vendor_code or f"Vendor {vendor_id}"),
    )


def compute_vendor_balance_summary(
    filters: VendorBalanceFilter,
    employees_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
    projects_db: Session,
) -> VendorBalanceResponse:
    """Produce the Vendor Balance Summary payload."""

    # --- 1. vendors ----------------------------------------------------
    vendors = get_vendors(
        employees_db=employees_db,
        vendor_search=filters.vendor,
        vendor_type=filters.vendor_type,
    )
    vendor_ids = [v[0] for v in vendors]

    # --- 2. bills (paid + wip) ----------------------------------------
    bill_sums = get_bill_sums_by_vendor(reimbursement_db, vendor_ids)

    # --- 3. unbilled assignments --------------------------------------
    unbilled_rows = get_unbilled_assignment_rows(attendance_db, vendor_ids)
    po_ids = sorted({row[1] for row in unbilled_rows if row[1] is not None})

    # --- 4. PO activity amount lookup ---------------------------------
    activity_amount_map = get_activity_amount_map(projects_db, po_ids)

    # --- 5. accumulate "open" per vendor ------------------------------
    open_by_vendor: Dict[int, float] = {vid: 0.0 for vid in vendor_ids}
    for vendor_id, po_id, type_id, activity_id in unbilled_rows:
        if po_id is None or type_id is None or activity_id is None:
            continue
        amount = activity_amount_map.get((po_id, type_id, activity_id), 0.0)
        open_by_vendor[vendor_id] = open_by_vendor.get(vendor_id, 0.0) + amount

    # --- 6. build records ---------------------------------------------
    records: List[VendorBalanceRecord] = []
    for vendor_id, vendor_code, display_name, vendor_type_id in vendors:
        bucket = bill_sums.get(vendor_id, {"billed": 0.0, "wip": 0.0})
        billed = round_money(bucket["billed"])
        wip = round_money(bucket["wip"])
        open_val = round_money(open_by_vendor.get(vendor_id, 0.0))
        total = round_money(billed + wip + open_val)
        # Re-derive open from the user's formula so the row is
        # internally consistent (and floors at zero).
        open_final = round_money(open_amount(total, billed, wip))

        if not filters.include_zero and total == 0:
            continue

        records.append(
            VendorBalanceRecord(
                vendor=_vendor_ref(vendor_id, vendor_code, display_name),
                type=_vendor_type_label(vendor_type_id),
                total_amount=total,
                total_billed=billed,
                wip=wip,
                open=open_final,
            )
        )

    # --- 7. sort + paginate -------------------------------------------
    records.sort(key=lambda r: (-r.total_amount, r.vendor.vendor_name.lower()))

    total_count = len(records)
    page = filters.page or 1
    page_size = filters.page_size or 10
    start = (page - 1) * page_size
    page_records = records[start : start + page_size]

    return build_vendor_balance(
        records=page_records,
        page=page,
        page_size=page_size,
        total_count=total_count,
    )
