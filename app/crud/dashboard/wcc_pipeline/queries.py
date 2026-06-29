"""Database queries for the WCC Pipeline KPI.

Single read against the attendance DB: ``GROUP BY wcc_status`` over
``work_assignments`` filtered to the pipeline status codes.
"""

from __future__ import annotations

from typing import Dict, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import AssignWork


def fetch_pipeline_counts(
    attendance_db: Session,
    status_codes: Iterable[int],
) -> Dict[int, int]:
    """Return ``{wcc_status: count}`` for the requested status codes."""
    rows = (
        attendance_db.query(AssignWork.wcc_status, func.count(AssignWork.id))
        .filter(AssignWork.wcc_status.in_(list(status_codes)))
        .group_by(AssignWork.wcc_status)
        .all()
    )
    return {status: count for status, count in rows}
