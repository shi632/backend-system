"""SQL helpers for the WCC / Sign-off Pipeline report.

Each helper is scoped to a single SQLAlchemy ``Session`` (i.e. a
single database engine) so we never cross-engine-join. Cross-DB
results are stitched in :mod:`.service`.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional, Tuple

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.model import (
    POTypeActivity,
    Project,
    WCCSubmission,
    WorkSite,
)


# ---------------------------------------------------------------------------
# projects DB
# ---------------------------------------------------------------------------


def get_project_ids_by_search(
    projects_db: Session,
    project: Optional[str],
) -> Optional[List[int]]:
    """Resolve a project code/name substring to a list of project ids.

    Returns ``None`` when no filter is supplied (= "all projects"). An
    empty list means the filter was supplied but matched nothing.
    """
    if not project:
        return None
    needle = project.strip()
    if not needle:
        return None

    like = f"%{needle.lower()}%"
    code_part = needle.lower().replace("prj-", "").strip()

    filters = [func.lower(Project.name).like(like)]
    if code_part.isdigit():
        filters.append(Project.id == int(code_part))

    rows = (
        projects_db.query(Project.id)
        .filter(Project.is_active == 1, or_(*filters))
        .all()
    )
    return [r[0] for r in rows]


# ---------------------------------------------------------------------------
# attendance DB
# ---------------------------------------------------------------------------


def fetch_pipeline_rows(
    attendance_db: Session,
    status_codes: List[int],
    project_ids: Optional[List[int]],
    from_date: Optional[date],
    to_date: Optional[date],
) -> List[Tuple[int, int, Optional[int], Optional[datetime]]]:
    """Return per-WCC tuples for the requested status codes.

    Each row is ``(wcc_status, wcc_id, po_type_activity_id, updated_at)``.
    Pulled at the row level (not pre-aggregated in SQL) so the service
    can compute dwell-day averages and look up the activity amount in
    the projects DB.
    """
    if not status_codes:
        return []

    q = (
        attendance_db.query(
            WCCSubmission.wcc_status,
            WCCSubmission.id,
            WCCSubmission.po_type_activity_id,
            WCCSubmission.updated_at,
        )
        .filter(WCCSubmission.wcc_status.in_(status_codes))
    )

    if project_ids is not None:
        if not project_ids:
            return []
        q = q.join(WorkSite, WorkSite.id == WCCSubmission.work_site_id).filter(
            WorkSite.project_id.in_(project_ids)
        )

    if from_date is not None:
        q = q.filter(func.date(WCCSubmission.created_at) >= from_date)
    if to_date is not None:
        q = q.filter(func.date(WCCSubmission.created_at) <= to_date)

    return q.all()


def get_activity_amounts(
    projects_db: Session,
    activity_ids: List[int],
) -> dict:
    """Return ``{po_type_activity_id: amount}`` for the given ids.

    Inactive rows are excluded; missing rows simply don't appear in
    the result (the caller treats them as zero).
    """
    if not activity_ids:
        return {}
    rows = (
        projects_db.query(POTypeActivity.id, POTypeActivity.amount)
        .filter(
            POTypeActivity.id.in_(activity_ids),
            POTypeActivity.is_active == 1,
        )
        .all()
    )
    return {aid: float(amt or 0.0) for aid, amt in rows}
