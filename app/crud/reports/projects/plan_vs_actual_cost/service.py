"""Service layer for the Plan vs Actual Cost by Project chart.

Pulls the per-project monthly Plan (latest active budget's
``projected_total_cost / duration_months`` -- gated by the budget
window) and the Actual cost (vendor-bill allocations) for the
requested ``(month, year)``, then folds both into the dual-bar
payload.

Cross-DB strategy follows ``docs/cross_db_manual_join_pattern.md``.
"""

import calendar
from datetime import date

from sqlalchemy.orm import Session

from app.crud.reports.finance.pnl_by_project.queries import (
    get_direct_cost_by_project,
)
from app.crud.reports.projects.plan_vs_actual_cost.queries import (
    get_planned_monthly_cost_by_project,
)
from app.schemas.reports._common import ProjectRef
from app.schemas.reports.projects import (
    PlanVsActualCostResponse,
    PlanVsActualCostSeries,
)


def compute_plan_vs_actual_cost(
    month: int,
    year: int,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
) -> PlanVsActualCostResponse:
    """Compute the dual-bar Plan vs Actual Cost payload."""

    # --- 1. Planned side (latest active budget, monthly slice). --------
    planned_map = get_planned_monthly_cost_by_project(
        projects_db, month=month, year=year
    )
    project_ids = list(planned_map.keys())

    # --- 2. Actual side (vendor-bill allocations in the month window). -
    first_day = date(year, month, 1)
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    actual_map = get_direct_cost_by_project(
        reimbursement_db,
        attendance_db,
        project_ids,
        from_date=first_day,
        to_date=last_day,
    )

    # --- 3. Sort projects (stable, alphabetical by synthesised code). --
    sorted_items = sorted(
        planned_map.items(),
        key=lambda item: f"PRJ-{item[1][1].id}".lower(),
    )

    # --- 4. Pivot to ApexCharts shape. ---------------------------------
    categories: list[str] = []
    projects: list[ProjectRef] = []
    planned_data: list[float] = []
    actual_data: list[float] = []

    for pid, (planned, project) in sorted_items:
        project_code = f"PRJ-{project.id}"
        categories.append(project_code)
        projects.append(
            ProjectRef(
                id=int(project.id),
                project_code=project_code,
                project_name=str(project.name or ""),
            )
        )
        planned_data.append(round(float(planned), 2))
        actual_data.append(round(float(actual_map.get(pid, 0.0)), 2))

    return PlanVsActualCostResponse(
        month_year=f"{month:02d}-{year:04d}",
        period_label=f"{calendar.month_name[month]} {year}",
        categories=categories,
        series=[
            PlanVsActualCostSeries(name="Planned", data=planned_data),
            PlanVsActualCostSeries(name="Actual", data=actual_data),
        ],
        projects=projects,
    )
