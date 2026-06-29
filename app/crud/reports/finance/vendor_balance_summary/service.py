"""Service layer for the Vendor Balance Summary report.

Combines vendor master rows (employees DB) with open-bill aggregates
(reimbursement DB) into a paginated payload. The two databases are
queried independently and merged in Python — see
``docs/cross_db_manual_join_pattern.md``.
"""

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_vendor_balance
from app.crud.reports.finance.vendor_balance_summary.queries import (
    VENDOR_TYPE_CODE,
    VENDOR_TYPE_LABEL,
    VENDOR_TYPE_NAME,
    build_vendor_query,
    get_open_balances_by_vendor,
    paginate_vendors,
)
from app.schemas.reports._common import VendorRef
from app.schemas.reports.finance import (
    VendorBalanceFilter,
    VendorBalanceRecord,
    VendorBalanceResponse,
)


def compute_vendor_balance_summary(
    filters: VendorBalanceFilter,
    employees_db: Session,
    reimbursement_db: Session,
) -> VendorBalanceResponse:
    """Compute the paginated Vendor Balance Summary payload.

    Two pagination modes:

    * ``include_zero_balances=False`` (default) — drives pagination off
      the set of vendors that have any open balance as of
      ``as_of_date``. Aggregates are computed once and the resulting
      vendor-id set is intersected with the master query.
    * ``include_zero_balances=True`` — drives pagination off the vendor
      master and looks up aggregates only for the visible page. Vendors
      with no open bills appear with zeros.
    """
    as_of = filters.as_of_date
    as_of_label = as_of.isoformat()
    vendor_type_id = (
        VENDOR_TYPE_CODE[filters.vendor_type.value]
        if filters.vendor_type is not None
        else None
    )

    base_q = build_vendor_query(
        employees_db,
        vendor_type_id=vendor_type_id,
        search=filters.search,
    )

    if filters.include_zero_balances:
        rows, total_count = paginate_vendors(
            base_q, filters.page, filters.page_size
        )
        page_vendor_ids = [v.id for v in rows]
        open_by_vendor = get_open_balances_by_vendor(
            reimbursement_db, as_of, vendor_ids=page_vendor_ids
        )
    else:
        # Restrict the master query to vendors that actually have an
        # open balance as of ``as_of``. Aggregating up-front keeps
        # pagination correct (total_count == number of matching
        # vendors, not number of matching bills).
        open_by_vendor = get_open_balances_by_vendor(reimbursement_db, as_of)
        nonzero_ids = [
            vid for vid, (_count, total) in open_by_vendor.items() if total > 0
        ]
        if not nonzero_ids:
            return build_vendor_balance(
                records=[],
                page=filters.page,
                page_size=filters.page_size,
                total_count=0,
            )
        base_q = base_q.filter(_in_vendor_ids(nonzero_ids))
        rows, total_count = paginate_vendors(
            base_q, filters.page, filters.page_size
        )

    records = [
        _to_record(vendor, open_by_vendor.get(vendor.id, (0, 0.0)), as_of_label)
        for vendor in rows
    ]
    return build_vendor_balance(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _in_vendor_ids(ids: list[int]):
    """Local import to keep the heavy SQLAlchemy import out of the service signature."""
    from app.models.model import Vendor

    return Vendor.id.in_(ids)


def _to_record(
    vendor,
    open_stats: tuple[int, float],
    as_of_label: str,
) -> VendorBalanceRecord:
    open_bills, open_total = open_stats
    type_code = vendor.vendor_type_id
    return VendorBalanceRecord(
        vendor=VendorRef(
            id=vendor.id,
            vendor_code=vendor.vendor_code,
            vendor_name=vendor.display_name,
        ),
        type=VENDOR_TYPE_LABEL.get(type_code, "Unassigned"),
        vendor_type=VENDOR_TYPE_NAME.get(type_code),
        open_bills=open_bills,
        open_total=float(open_total),
        as_of_date=as_of_label,
    )
