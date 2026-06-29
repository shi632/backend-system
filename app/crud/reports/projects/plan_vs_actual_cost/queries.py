"""Database queries for the Plan vs Actual Cost by Project chart.

The planned slice mirrors the Plan-vs-Actual-Revenue helper -- one row
per project from the latest active budget, with
``projected_total_cost / duration_months`` gated by the budget
execution window. The actuals are sourced via the shared
``get_direct_cost_by_project`` helper in the ``pnl_by_project``
sibling module so both reports agree on what "actual cost" means.
"""

from datetime import date

from sqlalchemy.orm import Session

from app.models.budget import ProjectBudget
from app.models.model import Project


def get_planned_monthly_cost_by_project(
    projects_db: Session,
    month: int,
    year: int,
) -> dict[int, tuple[float, "Project"]]:
    """Return ``{project_id: (planned_monthly_cost, Project)}``.

    Reads the latest active budget per project (highest ``version``,
    tie-broken by ``id``). The monthly figure is
    ``projected_total_cost / duration_months`` *only* when the
    selected ``(month, year)`` falls inside the budget execution
    window ``[start_date, start_date + duration_months)``. When the
    budget's ``start_date`` is NULL the window check is skipped and
    the average monthly figure is always returned.

    Projects without any active budget are not included in the
    result; the caller should default missing keys to ``0.0`` if they
    want them in the chart with a zero plan bar.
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
        total_cost = float(budget.projected_total_cost or 0.0)
        monthly = (total_cost / duration) if duration > 0 else 0.0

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
