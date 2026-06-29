"""Service layer for the Project Comparison (Plan vs Actual) snapshot.

Pulls the latest active budget per project as the Plan, aggregates
work-done (revenue) and vendor-bill allocations (cost) as the Actuals
for the requested date window, then folds everything into the
aggregate :class:`ProjectComparisonResponse`.

Cross-DB strategy follows ``docs/cross_db_manual_join_pattern.md``.
"""

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.reports.finance.pnl_by_project.queries import (
    get_direct_cost_by_project,
    get_work_done_revenue_by_project,
)
from app.crud.reports.projects.comparison.formulas import (
    format_percentage,
    margin_pct,
    plan_minus_actual,
    round_money,
)
from app.crud.reports.projects.comparison.queries import (
    APPROVED_STATUSES,
    DRAFT_STATUSES,
    SUBMITTED_STATUSES,
    get_latest_budget_status_by_project,
    get_latest_budget_totals_by_project,
    get_site_counts_by_project,
)
from app.schemas.reports.projects import (
    ProjectComparisonMargin,
    ProjectComparisonMoney,
    ProjectComparisonResponse,
    ProjectComparisonSites,
    ProjectComparisonTracked,
)


def compute_project_comparison(
    from_date: Optional[date],
    to_date: Optional[date],
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
) -> ProjectComparisonResponse:
    """Compute the Project Comparison snapshot payload."""

    # --- 1. Plan side (one row per project, latest active budget). -----
    budget_totals = get_latest_budget_totals_by_project(projects_db)
    status_map = get_latest_budget_status_by_project(projects_db)
    project_ids = list(budget_totals.keys())

    planned_revenue_total = 0.0
    planned_cost_total = 0.0
    planned_sites_total = 0
    for revenue, cost, sites in budget_totals.values():
        planned_revenue_total += revenue
        planned_cost_total += cost
        planned_sites_total += sites

    # --- 2. Actuals (date-windowed, scoped to in-scope project ids). ---
    revenue_map = get_work_done_revenue_by_project(
        attendance_db, project_ids, from_date=from_date, to_date=to_date
    )
    cost_map = get_direct_cost_by_project(
        reimbursement_db,
        attendance_db,
        project_ids,
        from_date=from_date,
        to_date=to_date,
    )
    actual_revenue_total = sum(revenue_map.values())
    actual_cost_total = sum(cost_map.values())

    # --- 3. Sites (all-time -- planned scope is matched against the
    #        current execution state, not a date-windowed subset). ----
    site_counts = get_site_counts_by_project(attendance_db, project_ids)
    actual_sites_total = 0
    completed_sites_total = 0
    for actual_sites, completed_sites in site_counts.values():
        actual_sites_total += actual_sites
        completed_sites_total += completed_sites

    # --- 4. Tracked counts by latest-budget status. --------------------
    tracked_count = len(project_ids)
    approved = sum(1 for s in status_map.values() if s in APPROVED_STATUSES)
    submitted = sum(1 for s in status_map.values() if s in SUBMITTED_STATUSES)
    draft = sum(1 for s in status_map.values() if s in DRAFT_STATUSES)

    # --- 5. Build the response. ----------------------------------------
    planned_margin = margin_pct(planned_revenue_total, planned_cost_total)
    actual_margin = margin_pct(actual_revenue_total, actual_cost_total)
    complete_pct = (
        (completed_sites_total / planned_sites_total) * 100.0
        if planned_sites_total
        else 0.0
    )

    return ProjectComparisonResponse(
        project_tracked=ProjectComparisonTracked(
            count=tracked_count,
            approved=approved,
            submitted=submitted,
            draft=draft,
        ),
        project_revenue=ProjectComparisonMoney(
            plan_vs_actual=plan_minus_actual(
                planned_revenue_total, actual_revenue_total
            ),
            planned=round_money(planned_revenue_total),
            actual=round_money(actual_revenue_total),
        ),
        project_cost=ProjectComparisonMoney(
            plan_vs_actual=plan_minus_actual(
                planned_cost_total, actual_cost_total
            ),
            planned=round_money(planned_cost_total),
            actual=round_money(actual_cost_total),
        ),
        project_margin=ProjectComparisonMargin(
            planned=format_percentage(planned_margin),
            actual=format_percentage(actual_margin),
        ),
        sites=ProjectComparisonSites(
            planned=planned_sites_total,
            actual=actual_sites_total,
            completed=completed_sites_total,
            complete_percentage=format_percentage(complete_pct),
        ),
    )
