"""SQL helpers for the Vendor Balance Summary report.

Vendor lives in the **employees** DB, vendor work assignments live in
the **attendance** DB, vendor bills live in the **reimbursement** DB,
and the activity rate (``po_type_activities.amount``) lives in the
**projects** DB. Each helper is scoped to a single DB; the service
stitches the results in Python (no cross-engine joins).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.crud.vendors.bills.constants import VendorBillStatus
from app.models.model import (
    POType,
    POTypeActivity,
    Vendor,
    VendorBill,
    VendorWorkAssignment,
    WorkSite,
    WorkSiteActivity,
)


# ---------------------------------------------------------------------------
# employees DB
# ---------------------------------------------------------------------------


def get_vendors(
    employees_db: Session,
    vendor_search: Optional[str],
    vendor_type: Optional[int],
) -> List[Tuple[int, str, str, Optional[int]]]:
    """Return active vendors matching the search / type filters.

    Each row is ``(id, vendor_code, display_name, vendor_type_id)``.
    """
    q = employees_db.query(
        Vendor.id,
        Vendor.vendor_code,
        Vendor.display_name,
        Vendor.vendor_type_id,
    )

    if vendor_search:
        needle = vendor_search.strip()
        if needle:
            like = f"%{needle.lower()}%"
            q = q.filter(
                or_(
                    func.lower(Vendor.vendor_code).like(like),
                    func.lower(Vendor.display_name).like(like),
                )
            )

    if vendor_type is not None:
        q = q.filter(Vendor.vendor_type_id == vendor_type)

    return q.order_by(Vendor.display_name.asc()).all()


# ---------------------------------------------------------------------------
# reimbursement DB
# ---------------------------------------------------------------------------


def get_bill_sums_by_vendor(
    reimbursement_db: Session,
    vendor_ids: List[int],
) -> Dict[int, Dict[str, float]]:
    """Return ``{vendor_id: {"billed": Σ paid, "wip": Σ unpaid+partial}}``.

    Uses ``vendor_bills.actual_amount`` (the frozen sum of assignment
    rates) so the values line up with what the assignments were
    "supposed to bill at". Voided bills (``is_active = 0``) are
    excluded.
    """
    if not vendor_ids:
        return {}
    rows = (
        reimbursement_db.query(
            VendorBill.vendor_id,
            VendorBill.status,
            func.coalesce(func.sum(VendorBill.actual_amount), 0.0),
        )
        .filter(
            VendorBill.vendor_id.in_(vendor_ids),
            VendorBill.is_active == 1,
        )
        .group_by(VendorBill.vendor_id, VendorBill.status)
        .all()
    )
    out: Dict[int, Dict[str, float]] = {
        vid: {"billed": 0.0, "wip": 0.0} for vid in vendor_ids
    }
    for vendor_id, status, total in rows:
        amount = float(total or 0.0)
        bucket = out.setdefault(vendor_id, {"billed": 0.0, "wip": 0.0})
        if status == VendorBillStatus.PAID:
            bucket["billed"] += amount
        elif status in (
            VendorBillStatus.UNPAID,
            VendorBillStatus.PARTIALLY_PAID,
        ):
            bucket["wip"] += amount
    return out


# ---------------------------------------------------------------------------
# attendance DB
# ---------------------------------------------------------------------------


def get_unbilled_assignment_rows(
    attendance_db: Session,
    vendor_ids: List[int],
) -> List[Tuple[int, int, int, int]]:
    """Return per-assignment tuples for unbilled vendor work.

    Each row is ``(vendor_id, work_site_id, purchase_order_id,
    activity_lookup_key_id)`` — actually
    ``(vendor_id, purchase_order_id, type_id, activity_id)`` — joined
    to ``work_site_activities`` + ``work_sites`` so the service has
    everything it needs to look up the rate in the projects DB.
    """
    if not vendor_ids:
        return []
    rows = (
        attendance_db.query(
            VendorWorkAssignment.vendor_id,
            WorkSite.purchase_order_id,
            WorkSiteActivity.type_id,
            WorkSiteActivity.activity_id,
        )
        .join(
            WorkSiteActivity,
            WorkSiteActivity.id == VendorWorkAssignment.work_site_activity_id,
        )
        .join(WorkSite, WorkSite.id == VendorWorkAssignment.work_site_id)
        .filter(
            VendorWorkAssignment.vendor_id.in_(vendor_ids),
            VendorWorkAssignment.vendor_bill_id.is_(None),
        )
        .all()
    )
    return rows


# ---------------------------------------------------------------------------
# projects DB
# ---------------------------------------------------------------------------


def get_activity_amount_map(
    projects_db: Session,
    purchase_order_ids: List[int],
) -> Dict[Tuple[int, int, int], float]:
    """Return ``{(purchase_order_id, type_id, activity_id): amount}``.

    Joins ``po_types`` (filtered to the requested POs) with
    ``po_type_activities``, both restricted to ``is_active = 1``.
    """
    if not purchase_order_ids:
        return {}
    rows = (
        projects_db.query(
            POType.purchase_order_id,
            POType.type_id,
            POTypeActivity.activity_id,
            POTypeActivity.amount,
        )
        .join(POTypeActivity, POTypeActivity.po_type_id == POType.id)
        .filter(
            POType.purchase_order_id.in_(purchase_order_ids),
            POType.is_active == 1,
            POTypeActivity.is_active == 1,
        )
        .all()
    )
    return {
        (po_id, type_id, activity_id): float(amount or 0.0)
        for po_id, type_id, activity_id, amount in rows
    }
