"""Read queries powering the Work Done vs Billed report.

Two DBs are involved and never ORM-joined:

* Reimbursement DB → ``vendor_bills`` (``actual_amount`` /
  ``billed_amount`` aggregated per vendor over the period).
* Employees DB    → ``vendors`` (display name, vendor code, type).

The service layer stitches them together in Python.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.model import Vendor, VendorBill


def aggregate_bills_per_vendor(
    reimbursement_db: Session,
    from_date: Optional[date],
    to_date: Optional[date],
) -> list[tuple[int, float, float]]:
    """Return ``[(vendor_id, sum_actual, sum_billed), ...]`` over the window.

    ``is_active = 1`` excludes voided bills. Inclusive on both ends.
    Dates filter on ``bill_date`` (the Zoho bill date — same field the
    list page sorts on).
    """
    q = (
        reimbursement_db.query(
            VendorBill.vendor_id.label("vendor_id"),
            func.coalesce(func.sum(VendorBill.actual_amount), 0.0).label("actual"),
            func.coalesce(func.sum(VendorBill.billed_amount), 0.0).label("billed"),
        )
        .filter(VendorBill.is_active == 1)
    )
    if from_date is not None:
        q = q.filter(VendorBill.bill_date >= from_date)
    if to_date is not None:
        q = q.filter(VendorBill.bill_date <= to_date)
    q = q.group_by(VendorBill.vendor_id)

    return [
        (int(r.vendor_id), float(r.actual or 0.0), float(r.billed or 0.0))
        for r in q.all()
    ]


def get_vendor_meta(
    employees_db: Session,
    vendor_ids: Iterable[int],
    vendor_type_code: Optional[int] = None,
) -> dict[int, tuple[str, str, Optional[int]]]:
    """Return ``{vendor_id: (vendor_code, display_name, vendor_type_id)}``.

    Optional ``vendor_type_code`` filters the result set to vendors of
    that specific type (used by the ``vendor_type`` query param).
    """
    ids = list(vendor_ids)
    if not ids:
        return {}

    q = employees_db.query(
        Vendor.id, Vendor.vendor_code, Vendor.display_name, Vendor.vendor_type_id
    ).filter(Vendor.id.in_(ids))
    if vendor_type_code is not None:
        q = q.filter(Vendor.vendor_type_id == vendor_type_code)

    return {
        int(r.id): (r.vendor_code, r.display_name, r.vendor_type_id)
        for r in q.all()
    }


def filter_vendor_ids_by_name(
    employees_db: Session,
    vendor_ids: Iterable[int],
    needle: str,
) -> set[int]:
    """Return the subset of ``vendor_ids`` matching the substring needle.

    Matches on ``vendor_code`` OR ``display_name`` (case-insensitive).
    Used to honour the ``project`` query param as a vendor-name search
    (the bill table carries no project FK).
    """
    ids = list(vendor_ids)
    if not ids or not needle:
        return set(map(int, ids))
    pattern = f"%{needle.strip()}%"
    rows = (
        employees_db.query(Vendor.id)
        .filter(
            Vendor.id.in_(ids),
            or_(Vendor.vendor_code.ilike(pattern), Vendor.display_name.ilike(pattern)),
        )
        .all()
    )
    return {int(r.id) for r in rows}
