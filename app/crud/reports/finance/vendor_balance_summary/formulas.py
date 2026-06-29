"""SQL formulas for the Vendor Balance Summary report.

Centralises the "is this bill open as of D?" and the matching
"how much was outstanding then?" expressions so the SQL fragments
have one named home and any rule change happens in exactly one
place.

These helpers return SQLAlchemy column expressions — keep them
pure (no I/O, no DB). The query layer composes them into the
aggregate query.
"""

from datetime import date

from sqlalchemy import and_, case, func
from sqlalchemy.sql import ColumnElement

from app.crud.vendors.bills.constants import VendorBillStatus
from app.models.model import VendorBill


def is_paid_after(as_of_date: date) -> ColumnElement:
    """Predicate: the bill was paid *after* ``as_of_date``.

    Such a bill was still open at the as-of point even though its
    current status is PAID.
    """
    return and_(
        VendorBill.paid_at.isnot(None),
        VendorBill.paid_at > as_of_date,
    )


def is_currently_open() -> ColumnElement:
    """Predicate: the bill's current status is UNPAID / PARTIALLY_PAID."""
    return VendorBill.status.in_(
        [VendorBillStatus.UNPAID, VendorBillStatus.PARTIALLY_PAID]
    )


def open_amount_expr(as_of_date: date) -> ColumnElement:
    """Outstanding amount per-bill as of ``as_of_date``.

    * Currently-open bills → live ``balance`` from Zoho (0 fallback).
    * Bills paid after the as-of date → the full ``billed_amount``
      (their historical outstanding equals the grand total).
    """
    return case(
        (is_paid_after(as_of_date), VendorBill.billed_amount),
        else_=func.coalesce(VendorBill.balance, 0.0),
    )
