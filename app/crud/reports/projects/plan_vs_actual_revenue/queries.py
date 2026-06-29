"""Database queries for the Plan vs Actual Revenue by Project chart.

Two physical DBs participate (never ORM-joined):

* **projects DB** -- :class:`Project` (master + display fields) and
  :class:`ProjectBudget` for the per-project plan (latest active
  budget's ``projected_revenue`` spread over ``duration_months``).
* **attendance DB** -- :class:`WorkDoneSubmission` joined to
  :class:`WorkSite` for actual revenue in the selected month
  (status = APPROVED, ``decided_at`` inside the month window).
"""

from datetime import date
from typing import Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.work_done.constants import WorkDoneStatus
from app.models.budget import ProjectBudget
from app.models.model import Project, WorkDoneSubmission, WorkSite


# ---------------------------------------------------------------------------
# projects DB
# ---------------------------------------------------------------------------


def get_planned_monthly_revenue_by_project(
    projects_db: Session,
    month: int,
    year: int,
) -> dict[int, tuple[float, "Project"]]:
    """Return ``{project_id: (planned_monthly_revenue, Project)}``.

    Reads the latest active budget per project (highest ``version``,
    tie-broken by ``id``). The monthly figure is
    ``projected_revenue / duration_months`` *only* when the selected
    ``(month, year)`` falls inside the budget execution window
    ``[start_date, start_date + duration_months)``. When the budget's
    ``start_date`` is NULL the window check is skipped and the average
    monthly figure is always returned.

    Projects without any active budget are not included in the result;
    the caller should default missing keys to ``0.0`` if they want them
    in the chart with a zero plan bar.
    """
    rows = (
        projects_db.query(ProjectBudget, Project)
        .join(Project, Project.id == ProjectBudget.project_id)
        .filter(
            ProjectBudget.is_active == 1,
            Project.is_active == 1,
        )
        .order_by(
            ProjectBudget.project_id.asc(),
            ProjectBudget.version.desc(),
            ProjectBudget.id.desc(),
        )
        .all()
    )

    target = date(year, month, 1)

    latest: dict[int, tuple[float, Project]] = {}
    for budget, project in rows:
        pid = int(project.id)
        if pid in latest:
            continue

        duration = float(budget.duration_months or 0.0)
        revenue = float(budget.projected_revenue or 0.0)
        monthly = (revenue / duration) if duration > 0 else 0.0

        if budget.start_date is not None:
            start = budget.start_date
            # End-of-window: start + ceil(duration) months (exclusive).
            # ceil avoids dropping a fractional tail month.
            months_span = int(duration) + (1 if duration % 1 > 0 else 0)
            end_year = start.year + (start.month - 1 + months_span) // 12
            end_month = (start.month - 1 + months_span) % 12 + 1
            end = date(end_year, end_month, 1)
            if not (start <= target < end):
                monthly = 0.0

        latest[pid] = (monthly, project)
    return latest


# ---------------------------------------------------------------------------
# attendance DB
# ---------------------------------------------------------------------------


def get_actual_monthly_revenue_by_project(
    attendance_db: Session,
    project_ids: Iterable[int],
    from_date: date,
    to_date: date,
) -> dict[int, float]:
    """Return ``{project_id: Σ approved work_done amount}`` for the window.

    Window is inclusive on both ends (caller supplies first-of-month
    and last-of-month). Only APPROVED submissions count
    (``status = 2``). The window is applied to ``decided_at`` so the
    actual reflects when revenue was recognised, not first drafted.
    """
    ids = list(project_ids)
    if not ids:
        return {}

    rows = (
        attendance_db.query(
            WorkSite.project_id,
            func.coalesce(func.sum(WorkDoneSubmission.amount), 0.0),
        )
        .join(WorkSite, WorkSite.id == WorkDoneSubmission.work_site_id)
        .filter(
            WorkSite.project_id.in_(ids),
            WorkDoneSubmission.status == WorkDoneStatus.SUBMITTED,
            WorkDoneSubmission.decided_at >= from_date,
            WorkDoneSubmission.decided_at <= to_date,
        )
        .group_by(WorkSite.project_id)
        .all()
    )

    return {int(pid): float(total or 0.0) for pid, total in rows}
