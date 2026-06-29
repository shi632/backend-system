"""Database queries for the Vendor Balance Summary report.

Two physical databases are involved (and never ORM-joined; see
``docs/cross_db_manual_join_pattern.md``):

* **employees DB** — :class:`Vendor` master used for paginated row
  driving and type / search filters.
* **reimbursement DB** — :class:`VendorBill` aggregated to produce the
  per-vendor open-bill count and outstanding total.
"""

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Query, Session

from app.crud.reports.finance.vendor_balance_summary.formulas import (
    is_currently_open,
    is_paid_after,
    open_amount_expr,
)
from app.crud.vendors.constants import VendorType as VendorTypeConst
from app.models.model import Vendor, VendorBill


# Schema-enum value → integer code stored in ``vendors.vendor_type_id``.
# Derived from the canonical ``VendorType.NAMES`` map so adding a new
# vendor type in ``app/crud/vendors/constants.py`` automatically flows
# through to the report's filter and label without changes here.
VENDOR_TYPE_CODE: dict[str, int] = {
    name.lower(): code for name, code in VendorTypeConst.NAMES.items()
}

# Integer code → display label / machine name.
VENDOR_TYPE_LABEL: dict[int, str] = dict(VendorTypeConst.LABELS)
VENDOR_TYPE_NAME: dict[int, str] = {
    code: name for name, code in VENDOR_TYPE_CODE.items()
}


def get_open_balances_by_vendor(
    reimbursement_db: Session,
    as_of_date: date,
    vendor_ids: Optional[Iterable[int]] = None,
) -> dict[int, tuple[int, float]]:
    """Return ``{vendor_id: (open_bills, open_total)}`` as of ``as_of_date``.

    A bill is "open as of D" when:

    * ``bill_date <= D`` and ``is_active = 1``, and
    * it is currently UNPAID / PARTIALLY_PAID, **or**
      it was paid after D (``paid_at > D``).

    The outstanding amount uses ``balance`` for currently-open bills
    (refreshed live from Zoho) and falls back to ``billed_amount`` for
    bills paid after D, where the historical outstanding equals the
    full bill grand total.
    """
    paid_after = is_paid_after(as_of_date)
    currently_open = is_currently_open()
    open_amount = open_amount_expr(as_of_date)

    q = (
        reimbursement_db.query(
            VendorBill.vendor_id,
            func.count(VendorBill.id),
            func.coalesce(func.sum(open_amount), 0.0),
        )
        .filter(
            VendorBill.is_active == 1,
            VendorBill.bill_date <= as_of_date,
            or_(currently_open, paid_after),
        )
        .group_by(VendorBill.vendor_id)
    )
    if vendor_ids is not None:
        ids = list(vendor_ids)
        if not ids:
            return {}
        q = q.filter(VendorBill.vendor_id.in_(ids))

    return {
        int(vid): (int(count), float(total))
        for vid, count, total in q.all()
    }


def build_vendor_query(
    employees_db: Session,
    vendor_type_id: Optional[int] = None,
    search: Optional[str] = None,
) -> Query:
    """Vendor master query with the report's filters applied.

    Active vendors only. ``search`` is a case-insensitive substring
    match against ``display_name``, ``company_name`` and ``vendor_code``.
    """
    q = employees_db.query(Vendor).filter(Vendor.status == 1)
    if vendor_type_id is not None:
        q = q.filter(Vendor.vendor_type_id == vendor_type_id)
    if search:
        pattern = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Vendor.display_name.ilike(pattern),
                Vendor.company_name.ilike(pattern),
                Vendor.vendor_code.ilike(pattern),
            )
        )
    return q


def paginate_vendors(
    query: Query,
    page: int,
    page_size: int,
) -> tuple[list[Vendor], int]:
    """Apply ordering + LIMIT/OFFSET and return ``(rows, total_count)``.

    Counts are taken from the same query (minus order/limit) so any
    upstream filter is honored.
    """
    total_count = query.with_entities(func.count(Vendor.id)).order_by(None).scalar() or 0
    rows = (
        query.order_by(Vendor.display_name.asc(), Vendor.id.asc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
        .all()
    )
    return rows, int(total_count)
