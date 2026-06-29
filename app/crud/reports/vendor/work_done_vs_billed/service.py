"""Work Done vs Billed orchestrator.

Aggregates per-vendor bill totals in the reimbursement DB, decorates
them with vendor metadata from the employees DB, derives the gap and
gap-percentage, then applies threshold + pagination.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_work_done_vs_billed
from app.crud.reports.vendor.work_done_vs_billed.formulas import (
    billing_gap,
    gap_percentage,
    passes_gap_threshold,
)
from app.crud.reports.vendor.work_done_vs_billed.queries import (
    aggregate_bills_per_vendor,
    filter_vendor_ids_by_name,
    get_vendor_meta,
)
from app.crud.vendors.constants import VendorType as VendorTypeConst
from app.schemas.reports._common import VendorRef
from app.schemas.reports.vendor import (
    WorkDoneVsBilledFilter,
    WorkDoneVsBilledRecord,
    WorkDoneVsBilledResponse,
)
from app.utils.utils import get_date_range_from_filter


def _resolve_window(
    filters: WorkDoneVsBilledFilter,
) -> tuple[Optional[date], Optional[date]]:
    """Resolve the report period to ``(from_date, to_date)``.

    Precedence: ``date_filter`` preset > explicit ``from_date`` /
    ``to_date`` > unbounded (``None`` on both sides). Partial explicit
    ranges are caught by the caller.
    """
    if filters.date_filter:
        preset_from, preset_to = get_date_range_from_filter(filters.date_filter)
        return preset_from, preset_to

    def _parse(raw: Optional[str]) -> Optional[date]:
        if not raw:
            return None
        if isinstance(raw, date):
            return raw
        try:
            return datetime.strptime(str(raw), "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return None

    return _parse(filters.from_date), _parse(filters.to_date)


def _vendor_type_label(code: Optional[int]) -> str:
    if code is None:
        return "Unknown"
    return VendorTypeConst.label(code) or "Unknown"


def compute_work_done_vs_billed(
    filters: WorkDoneVsBilledFilter,
    employees_db: Session,
    reimbursement_db: Session,
) -> WorkDoneVsBilledResponse:
    """Return a paginated Work Done vs Billed report payload."""
    from_date, to_date = _resolve_window(filters)

    # 1. Aggregate bills per vendor (reimbursement DB).
    agg = aggregate_bills_per_vendor(reimbursement_db, from_date, to_date)
    if not agg:
        return build_work_done_vs_billed(
            records=[],
            page=filters.page,
            page_size=filters.page_size,
            total_count=0,
        )

    # 2. Decorate with vendor meta + apply vendor_type filter (employees DB).
    vendor_type_code = (
        VendorTypeConst.NAMES.get(filters.vendor_type.name)
        if filters.vendor_type
        else None
    )
    vendor_ids = [vid for vid, _a, _b in agg]
    meta = get_vendor_meta(employees_db, vendor_ids, vendor_type_code)

    # 3. Optional project / vendor-name substring filter.
    if filters.project:
        allowed = filter_vendor_ids_by_name(
            employees_db, list(meta.keys()), filters.project
        )
        meta = {vid: m for vid, m in meta.items() if vid in allowed}

    # 4. Build records with gap derivations + threshold filter.
    records: list[WorkDoneVsBilledRecord] = []
    for vendor_id, actual, billed in agg:
        if vendor_id not in meta:
            continue  # filtered out by vendor_type / project
        vendor_code, display_name, vtype = meta[vendor_id]
        gap = billing_gap(actual, billed)
        gap_pct = gap_percentage(actual, billed)
        if not passes_gap_threshold(gap_pct, filters.gap_threshold):
            continue
        records.append(
            WorkDoneVsBilledRecord(
                vendor=VendorRef(
                    id=vendor_id,
                    vendor_code=vendor_code,
                    vendor_name=display_name,
                ),
                type=_vendor_type_label(vtype),
                work_done=round(actual, 2),
                billed=round(billed, 2),
                gap=gap,
                gap_percentage=gap_pct,
            )
        )

    # 5. Sort by absolute gap desc (largest variance first), then name.
    records.sort(key=lambda r: (-abs(r.gap_percentage), r.vendor.vendor_name.lower()))

    # 6. Paginate.
    total_count = len(records)
    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page_rows = records[start:end]

    return build_work_done_vs_billed(
        records=page_rows,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )
