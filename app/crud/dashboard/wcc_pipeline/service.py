"""Orchestrator for the WCC Pipeline KPI.

Single read against the attendance DB grouped by ``wcc_status``,
projected onto the fixed :data:`PIPELINE_BUCKETS` order and shaped via
:func:`build_bar_chart`. No date scoping — the pipeline is a live
snapshot of every assignment's current stage.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.crud.dashboard.builders import build_bar_chart
from app.crud.dashboard.wcc_pipeline.constants import PIPELINE_BUCKETS
from app.crud.dashboard.wcc_pipeline.queries import fetch_pipeline_counts
from app.schemas.dashboard import BarChartResponse


_SERIES_NAME = "Count"


def compute_wcc_pipeline(attendance_db: Session) -> BarChartResponse:
    """Compute the WCC Pipeline chart payload."""
    status_codes = [code for _, code in PIPELINE_BUCKETS]
    counts_by_status = fetch_pipeline_counts(attendance_db, status_codes)

    categories = [label for label, _ in PIPELINE_BUCKETS]
    counts = [counts_by_status.get(code, 0) for _, code in PIPELINE_BUCKETS]

    return build_bar_chart(
        categories=categories,
        series=[(_SERIES_NAME, counts)],
    )
