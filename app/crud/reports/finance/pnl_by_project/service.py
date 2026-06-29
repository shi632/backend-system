"""Service layer for the Plan vs Actual by Project report.

Pulls the latest active budget per project as the "Plan", aggregates
work-done (revenue) and vendor-bill allocations (cost) as the
"Actuals", then derives the variance / achievement / margin columns
in `formulas.py`.

Cross-DB strategy follows `docs/cross_db_manual_join_pattern.md` --
each helper in `queries.py` is scoped to a single physical DB and the
service stitches the maps in Python.
"""

from datetime import date
from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.budget.constants import BudgetStatus
from app.crud.reports.builders import build_pnl_by_project
from app.crud.reports.finance.pnl_by_project.formulas import (
    achievement_pct,
    margin_pct,
    round_money,
    variance,
)
from app.crud.reports.finance.pnl_by_project.queries import (
    _resolve_status_filter,
    get_circles_by_project,
    get_direct_cost_by_project,
    get_employee_names,
    get_latest_budgets_by_project,
    get_pm_employee_id_by_project,
    get_project_ids_for_pm_employees,
    get_work_done_revenue_by_project,
)
from app.models.model import Employee
from app.schemas.reports._common import ClientRef, ProjectRef
from app.schemas.reports.finance import (
    PnLByProjectFilter,
    PnLByProjectRecord,
    PnLByProjectResponse,
)
from app.utils.utils import search_filter


def compute_pnl_by_project(
    filters: PnLByProjectFilter,
    from_date: Optional[date],
    to_date: Optional[date],
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
    employees_db: Session,
) -> PnLByProjectResponse:
    """Compute the paginated Plan vs Actual by Project payload."""

    status_code = _resolve_status_filter(filters.status)
    variance_bucket = _resolve_variance_filter(filters.variance)

    # --- 0. search → cross-DB pre-resolution ---------------------------
    # Search is a single substring applied across client name, project
    # name, and PM name. PM lives in employees DB and the project↔PM
    # link lives in attendance DB, so resolve PM-matched project_ids
    # up-front and let the projects-DB query OR them with the column
    # matches.
    search_term = (filters.search or "").strip() or None
    pm_project_ids: list[int] = []
    if search_term:
        emp_query = employees_db.query(Employee.employee_id).filter(
            Employee.is_active == 1
        )
        emp_query = search_filter(
            emp_query,
            search_term,
            Employee.first_name,
            Employee.middle_name,
            Employee.last_name,
            Employee.short_name,
            Employee.employee_code,
        )
        matching_employee_ids = [row.employee_id for row in emp_query.all()]
        if matching_employee_ids:
            pm_project_ids = get_project_ids_for_pm_employees(
                attendance_db, matching_employee_ids
            )

    # --- 1. plan (budget) + project + client ---------------------------
    budget_rows = get_latest_budgets_by_project(
        projects_db,
        status_code,
        search=search_term,
        pm_project_ids=pm_project_ids,
    )
    budget_rows.sort(key=lambda row: (row[1].name.lower(), row[1].id))

    # --- 2. variance filter requires actuals for every row, so the
    #        slice has to happen *after* filtering. Without it we can
    #        keep the original optimisation of fetching actuals only
    #        for the visible page.
    if variance_bucket is None:
        total_count = len(budget_rows)
        start = (filters.page - 1) * filters.page_size
        end = start + filters.page_size
        page_rows = budget_rows[start:end]
        page_project_ids = [project.id for _, project, _ in page_rows]
        revenue_map = get_work_done_revenue_by_project(
            attendance_db, page_project_ids, from_date=from_date, to_date=to_date
        )
        cost_map = get_direct_cost_by_project(
            reimbursement_db,
            attendance_db,
            page_project_ids,
            from_date=from_date,
            to_date=to_date,
        )
    else:
        all_project_ids = [project.id for _, project, _ in budget_rows]
        revenue_map = get_work_done_revenue_by_project(
            attendance_db, all_project_ids, from_date=from_date, to_date=to_date
        )
        cost_map = get_direct_cost_by_project(
            reimbursement_db,
            attendance_db,
            all_project_ids,
            from_date=from_date,
            to_date=to_date,
        )
        budget_rows = [
            row for row in budget_rows
            if _matches_variance_bucket(
                bucket=variance_bucket,
                plan_revenue=float(row[0].projected_revenue or 0.0),
                plan_cost=float(row[0].projected_total_cost or 0.0),
                actual_revenue=revenue_map.get(row[1].id, 0.0),
                actual_cost=cost_map.get(row[1].id, 0.0),
            )
        ]
        total_count = len(budget_rows)
        start = (filters.page - 1) * filters.page_size
        end = start + filters.page_size
        page_rows = budget_rows[start:end]
        page_project_ids = [project.id for _, project, _ in page_rows]

    circles_map = get_circles_by_project(projects_db, page_project_ids)
    pm_emp_id_map = get_pm_employee_id_by_project(attendance_db, page_project_ids)
    pm_name_map = get_employee_names(employees_db, pm_emp_id_map.values())

    records: List[PnLByProjectRecord] = [
        _to_record(
            budget=budget,
            project=project,
            client=client,
            circle_codes=_format_circles(circles_map.get(project.id, [])),
            pm_name=pm_name_map.get(pm_emp_id_map.get(project.id) or 0),
            actual_revenue=revenue_map.get(project.id, 0.0),
            actual_cost=cost_map.get(project.id, 0.0),
        )
        for budget, project, client in page_rows
    ]

    return build_pnl_by_project(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


_VARIANCE_BUCKETS = {"over_budget", "revenue_shortfall", "on_above_plan"}


def _resolve_variance_filter(value: Optional[str]) -> Optional[str]:
    """Normalise the variance bucket; raise ValueError for unknown input."""
    if not value:
        return None
    normalized = value.strip().lower().replace(" ", "_").replace("-", "_")
    if normalized not in _VARIANCE_BUCKETS:
        raise ValueError(
            "variance must be one of: "
            + ", ".join(sorted(_VARIANCE_BUCKETS))
        )
    return normalized


def _matches_variance_bucket(
    bucket: str,
    plan_revenue: float,
    plan_cost: float,
    actual_revenue: float,
    actual_cost: float,
) -> bool:
    if bucket == "over_budget":
        return actual_cost > plan_cost
    if bucket == "revenue_shortfall":
        return actual_revenue < plan_revenue
    if bucket == "on_above_plan":
        return actual_revenue >= plan_revenue
    return True


def _format_circles(circles) -> Optional[str]:
    """Join multiple circle codes with comma for the single-column view."""
    codes = [c.code for c in circles if c.code]
    return ", ".join(codes) if codes else None


def _to_record(
    budget,
    project,
    client,
    circle_codes: Optional[str],
    pm_name: Optional[str],
    actual_revenue: float,
    actual_cost: float,
) -> PnLByProjectRecord:
    plan_revenue = float(budget.projected_revenue or 0.0)
    plan_cost = float(budget.projected_total_cost or 0.0)
    actual_revenue = round_money(actual_revenue)
    actual_cost = round_money(actual_cost)

    client_ref = (
        ClientRef(
            id=client.id,
            company_name=client.company_name or "",
            display_name=client.display_name or client.company_name or "",
        )
        if client is not None
        else None
    )

    project_code = f"PRJ-{project.id}"

    return PnLByProjectRecord(
        project=ProjectRef(
            id=project.id,
            project_code=project_code,
            project_name=project.name,
        ),
        client=client_ref,
        circle=circle_codes,
        pm=pm_name,
        plan_revenue=round_money(plan_revenue),
        actual_revenue=actual_revenue,
        variance_revenue=variance(actual_revenue, plan_revenue),
        revenue_achievement_percentage=achievement_pct(
            actual_revenue, plan_revenue
        ),
        plan_cost=round_money(plan_cost),
        actual_cost=actual_cost,
        variance_cost=variance(actual_cost, plan_cost),
        margin_percentage=margin_pct(actual_revenue, actual_cost),
        status=BudgetStatus.label(budget.status) or "UNKNOWN",
    )
