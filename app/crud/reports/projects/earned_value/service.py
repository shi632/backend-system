"""Earned Value Report orchestrator."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_earned_value
from app.crud.reports.projects.earned_value.formulas import (
    cost_variance,
    safe_index,
    schedule_variance,
)
from app.crud.reports.projects.snapshot import (
    ProjectSnapshot,
    compute_project_snapshots,
)
from app.schemas.reports._common import ProjectRef
from app.schemas.reports.projects import (
    EarnedValueFilter,
    EarnedValueRecord,
    EarnedValueResponse,
)


def _to_record(snap: ProjectSnapshot, wbs_level: int) -> EarnedValueRecord:
    return EarnedValueRecord(
        project=ProjectRef(
            id=snap.project_id,
            project_code=snap.project_code,
            project_name=snap.project_name,
        ),
        as_of_date=snap.as_of.isoformat(),
        wbs_level=wbs_level,
        bac=snap.bac,
        pv=snap.pv,
        ev=snap.ev,
        ac=snap.ac,
        sv=schedule_variance(snap.ev, snap.pv),
        cv=cost_variance(snap.ev, snap.ac),
        spi=safe_index(snap.ev, snap.pv),
        cpi=safe_index(snap.ev, snap.ac),
    )


def compute_earned_value(
    filters: EarnedValueFilter,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
) -> EarnedValueResponse:
    """Return the paginated Earned Value payload."""
    snapshots = compute_project_snapshots(
        as_of=filters.as_of_date,
        project=filters.project,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )

    # Worst CPI first so flagged projects float to the top.
    snapshots.sort(
        key=lambda s: (safe_index(s.ev, s.ac), s.project_name.lower())
    )
    total_count = len(snapshots)

    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page = snapshots[start:end]

    records = [_to_record(s, filters.wbs_level) for s in page]
    return build_earned_value(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )
