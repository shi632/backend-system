"""Service layer for the Plan vs Actual Revenue by Project chart.

Pulls the per-project monthly Plan (latest active budget's
``projected_revenue / duration_months`` -- gated by the budget window)
and the Actual revenue (Σ approved work-done) for the requested
``(month, year)``, then folds both into the dual-bar payload.

Cross-DB strategy follows ``docs/cross_db_manual_join_pattern.md``.
"""

import calendar
from datetime import date

from sqlalchemy.orm import Session

from app.crud.reports.projects.plan_vs_actual_revenue.queries import (
    get_actual_monthly_revenue_by_project,
    get_planned_monthly_revenue_by_project,
)
from app.schemas.reports._common import ProjectRef
from app.schemas.reports.projects import (
    PlanVsActualRevenueResponse,
    PlanVsActualRevenueSeries,
)


def compute_plan_vs_actual_revenue(
    month: int,
    year: int,
    projects_db: Session,
    attendance_db: Session,
) -> PlanVsActualRevenueResponse:
    """Compute the dual-bar Plan vs Actual Revenue payload."""

    # --- 1. Planned side (latest active budget, monthly slice). --------
    planned_map = get_planned_monthly_revenue_by_project(
        projects_db, month=month, year=year
    )
    project_ids = list(planned_map.keys())

    # --- 2. Actual side (approved work-done in the month window). ------
    first_day = date(year, month, 1)
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    actual_map = get_actual_monthly_revenue_by_project(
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

    return PlanVsActualRevenueResponse(
        month_year=f"{month:02d}-{year:04d}",
        period_label=f"{calendar.month_name[month]} {year}",
        categories=categories,
        series=[
            PlanVsActualRevenueSeries(name="Planned", data=planned_data),
            PlanVsActualRevenueSeries(name="Actual", data=actual_data),
        ],
        projects=projects,
    )
