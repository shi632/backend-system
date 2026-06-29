"""Service orchestrator for the WCC / Sign-off Pipeline report.

Pulls per-WCC rows from the attendance DB (after resolving the
project filter against the projects DB), buckets them by pipeline
stage, and rolls up count + avg-dwell-days + total-value.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_wcc_pipeline
from app.crud.reports.wcc.pipeline.constants import PIPELINE_BUCKETS
from app.crud.reports.wcc.pipeline.formulas import (
    average,
    dwell_days,
    round_money,
)
from app.crud.reports.wcc.pipeline.queries import (
    fetch_pipeline_rows,
    get_activity_amounts,
    get_project_ids_by_search,
)
from app.schemas.reports.wcc import (
    WccPipelineFilter,
    WccPipelineRecord,
    WccPipelineResponse,
    WccPipelineStage,
)
from app.utils.utils import get_date_range_from_filter


def _resolve_period(filters: WccPipelineFilter) -> Tuple[Optional[object], Optional[object]]:
    """Resolve ``date_filter`` / ``from_date`` / ``to_date`` to a date range.

    ``date_filter`` (preset) wins over ``from_date`` / ``to_date``.
    Returns a ``(from_date, to_date)`` tuple — either side may be
    ``None`` when no scoping is needed.
    """
    if filters.date_filter:
        from_d, to_d = get_date_range_from_filter(filters.date_filter)
        return from_d, to_d

    from datetime import date as _date

    def _parse(value):
        if not value:
            return None
        try:
            return _date.fromisoformat(value)
        except (TypeError, ValueError):
            return None

    return _parse(filters.from_date), _parse(filters.to_date)


def compute_wcc_pipeline(
    filters: WccPipelineFilter,
    projects_db: Session,
    attendance_db: Session,
) -> WccPipelineResponse:
    """Compute the paginated WCC / Sign-off Pipeline payload."""
    # Restrict to the requested stage when supplied.
    if filters.stage is not None:
        buckets = [b for b in PIPELINE_BUCKETS if b[0] == filters.stage]
    else:
        buckets = list(PIPELINE_BUCKETS)

    status_codes = [code for _, _, code in buckets]

    # Resolve project filter against the projects DB.
    project_ids = get_project_ids_by_search(projects_db, filters.project)
    if project_ids is not None and not project_ids:
        return build_wcc_pipeline(
            records=[],
            page=filters.page,
            page_size=filters.page_size,
            total_count=0,
            total_value=0.0,
            total_wccs=0,
        )

    from_date, to_date = _resolve_period(filters)

    rows = fetch_pipeline_rows(
        attendance_db=attendance_db,
        status_codes=status_codes,
        project_ids=project_ids,
        from_date=from_date,
        to_date=to_date,
    )

    # Pull the activity-amount lookup from the projects DB once, for
    # every distinct ``po_type_activity_id`` referenced by the WCCs in
    # scope. The WCC's total value = activity.amount (per unit / per
    # WCC line — bundle-level sums roll up via the per-stage Σ).
    activity_ids = sorted({r[2] for r in rows if r[2] is not None})
    activity_amount_by_id = get_activity_amounts(projects_db, activity_ids)

    # Bucket rows by status.
    by_status: Dict[int, Dict[str, list | float]] = {
        code: {"count": 0, "value": 0.0, "dwell_values": []} for code in status_codes
    }
    now = datetime.now(tz=timezone.utc)
    for wcc_status, _wcc_id, activity_id, updated_at in rows:
        bucket = by_status.setdefault(
            wcc_status, {"count": 0, "value": 0.0, "dwell_values": []}
        )
        bucket["count"] = int(bucket["count"]) + 1
        amount = activity_amount_by_id.get(activity_id, 0.0) if activity_id else 0.0
        bucket["value"] = float(bucket["value"]) + float(amount or 0.0)
        dd = dwell_days(now, updated_at)
        if dd is not None:
            bucket["dwell_values"].append(dd)

    # Materialise records in the fixed pipeline order.
    records: List[WccPipelineRecord] = []
    for stage_enum, stage_label, code in buckets:
        bucket = by_status.get(code, {"count": 0, "value": 0.0, "dwell_values": []})
        records.append(
            WccPipelineRecord(
                stage=stage_enum,
                stage_label=stage_label,
                status_code=code,
                count=int(bucket["count"]),
                avg_dwell_days=round(average(list(bucket["dwell_values"])), 2),
                total_value=round_money(float(bucket["value"])),
            )
        )

    total_value = sum(r.total_value for r in records)
    total_wccs = sum(r.count for r in records)
    total_count = len(records)

    # Pagination (stages are few; supported for response-contract parity).
    page = filters.page
    page_size = filters.page_size
    start = (page - 1) * page_size
    end = start + page_size
    page_records = records[start:end]

    return build_wcc_pipeline(
        records=page_records,
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_value=total_value,
        total_wccs=total_wccs,
    )
