"""Service layer for the per-project EVM snapshot.

Returns ``[ProjectSnapshot, ...]`` for every project that matches the
caller's filter set. Both project-finance reports consume this list
and apply their own derived indices.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.reports.projects.snapshot.formulas import (
    earned_value,
    elapsed_fraction,
    physical_progress,
    planned_value,
)
from app.crud.reports.projects.snapshot.queries import (
    build_project_query,
    get_actual_cost_map,
    get_bac_map,
    get_worksite_progress_map,
)


@dataclass(frozen=True)
class ProjectSnapshot:
    """Per-project EVM snapshot as of a single date."""

    project_id: int
    project_code: str
    project_name: str
    as_of: date
    bac: float
    pv: float
    ev: float
    ac: float
    start_date: Optional[date]
    duration_months: float


def _project_code_for(project_id: int) -> str:
    return f"PRJ-{project_id}"


def compute_project_snapshots(
    *,
    as_of: date,
    project: Optional[str],
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
) -> list[ProjectSnapshot]:
    """Build the (BAC, PV, EV, AC) snapshot for every matching project."""
    candidates = build_project_query(projects_db, project=project).all()
    if not candidates:
        return []

    project_ids = [project_row.id for project_row, _client in candidates]

    bac_map = get_bac_map(projects_db, project_ids)
    progress_map = get_worksite_progress_map(attendance_db, project_ids, as_of)
    ac_map = get_actual_cost_map(
        reimbursement_db, attendance_db, project_ids, as_of
    )

    snapshots: list[ProjectSnapshot] = []
    for project_row, _client in candidates:
        pid = int(project_row.id)
        bac, start_date, duration_months = bac_map.get(pid, (0.0, None, 0.0))
        completed, total = progress_map.get(pid, (0, 0))

        schedule_frac = elapsed_fraction(start_date, duration_months, as_of)
        progress_frac = physical_progress(completed, total)

        pv = planned_value(bac, schedule_frac)
        ev = earned_value(bac, progress_frac)
        ac = round(float(ac_map.get(pid, 0.0)), 2)

        snapshots.append(
            ProjectSnapshot(
                project_id=pid,
                project_code=_project_code_for(pid),
                project_name=project_row.name,
                as_of=as_of,
                bac=round(bac, 2),
                pv=pv,
                ev=ev,
                ac=ac,
                start_date=start_date,
                duration_months=duration_months,
            )
        )
    return snapshots
