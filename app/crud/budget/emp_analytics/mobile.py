"""Mobile dashboard orchestrators for the logged-in employee.

Two mobile-app tabs, both scoped to the current user and a single
calendar month:

    * GET /budget/emp/my-targets  -- the "My Targets" header KPIs
    * GET /budget/emp/my-projects -- one card per project the user is on

This module holds only the orchestration. Supporting pieces live where
they belong:
    * schemas  -> app.schemas.budget.mobile
    * fetchers -> ._fetchers
    * builders -> ._kpi_blocks
    * helpers  -> .mobile_helpers
"""

from sqlalchemy.orm import Session

from app.schemas.budget import (
    EmpMobileFilters,
    MyProjectsOut,
    MyTargetsOut,
)
from app.utils.response import ErrorResponse, SuccessResponse

from ._fetchers import (
    _count_active_days_bulk,
    _count_approved_sites_by_emp_pair,
    _fetch_active_budgets,
    _fetch_circles,
    _fetch_clients,
    _fetch_employee_basics,
    _fetch_per_site_subtotals,
    _fetch_project_client_ids,
    _fetch_projects,
    _fetch_reporting_manager_name,
    _fetch_site_targets_for_budgets,
    _fetch_team_members_for_budgets,
    _sum_worked_seconds,
)
from ._kpi_blocks import (
    _achievement_pct_value,
    _build_active_days_block,
    _build_hours_block,
    _build_revenue_block,
    _build_sites_block,
    _calc_efficiency,
)
from ._period import _parse_month
from .mobile_helpers import (
    classify_status,
    employee_budget_ids,
    resolve_employee_id,
)


def get_my_targets(
    *,
    filters: EmpMobileFilters,
    db: Session,
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    """`GET /budget/emp/my-targets` -- the logged-in user's monthly KPIs."""

    try:
        month_start, month_end = _parse_month(filters.month)
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc), success=False)

    employee_id = resolve_employee_id(current_user)
    if employee_id is None:
        return ErrorResponse(
            code=400, message="No employee linked to this account."
        )

    month_label = month_start.strftime("%Y-%m")
    basics = _fetch_employee_basics(employees_db, {employee_id})
    basic = basics.get(employee_id) or {
        "id": employee_id,
        "name": "",
        "designation": "",
    }
    reporting_manager = _fetch_reporting_manager_name(employees_db, employee_id)

    # ---- Budgets active this month the employee is on -------------------
    budgets = _fetch_active_budgets(db, month_start, month_end)
    budgets_by_id = {b.id: b for b in budgets}
    budget_ids = list(budgets_by_id)

    site_targets = _fetch_site_targets_for_budgets(db, budget_ids)
    team_members = _fetch_team_members_for_budgets(db, budget_ids)
    per_site_by_budget = _fetch_per_site_subtotals(db, budget_ids)

    emp_budget_ids = employee_budget_ids(
        site_targets=site_targets,
        team_members=team_members,
        employee_id=employee_id,
    )
    target_by_budget = {
        t.budget_id: int(t.sites_per_month or 0)
        for t in site_targets
        if t.employee_id == employee_id
    }

    pair_set = {
        (budgets_by_id[b].project_id, budgets_by_id[b].circle_id)
        for b in emp_budget_ids
        if b in budgets_by_id
    }
    approved_by_triple = _count_approved_sites_by_emp_pair(
        attendance_db, {employee_id}, pair_set, month_start, month_end
    )

    revenue_target = revenue_achieved = 0.0
    sites_target = sites_achieved = 0
    for b_id in emp_budget_ids:
        budget = budgets_by_id.get(b_id)
        if budget is None:
            continue
        per_site_rate = per_site_by_budget.get(b_id, 0.0)
        t_sites = target_by_budget.get(b_id, 0)
        a_sites = approved_by_triple.get(
            (employee_id, budget.project_id, budget.circle_id), 0
        )
        revenue_target += float(t_sites) * float(per_site_rate)
        revenue_achieved += float(a_sites) * float(per_site_rate)
        sites_target += t_sites
        sites_achieved += a_sites

    # ---- Attendance: active days + worked hours ------------------------
    active_days = int(
        _count_active_days_bulk(
            attendance_db, {employee_id}, month_start, month_end
        ).get(employee_id, 0)
    )
    worked_seconds = _sum_worked_seconds(
        attendance_db, employee_id, month_start, month_end
    )

    status = classify_status(
        _achievement_pct_value(sites_target, sites_achieved)
    )

    return SuccessResponse(
        code=200,
        message="My targets fetched successfully.",
        data=MyTargetsOut(
            employee={
                "id": basic.get("id", employee_id),
                "name": basic.get("name", ""),
                "designation": basic.get("designation", ""),
                "reporting_manager": reporting_manager,
            },
            month=month_label,
            status=status,
            revenue=_build_revenue_block(revenue_target, revenue_achieved),
            sites=_build_sites_block(sites_target, sites_achieved),
            active_days=_build_active_days_block(active_days),
            hours_worked=_build_hours_block(worked_seconds),
            efficiency=_calc_efficiency(
                sites_achieved, sites_target, active_days
            ),
        ),
    )


def get_my_projects(
    *,
    filters: EmpMobileFilters,
    db: Session,
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    """`GET /budget/emp/my-projects` -- one card per budget the user is on."""

    try:
        month_start, month_end = _parse_month(filters.month)
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc), success=False)

    employee_id = resolve_employee_id(current_user)
    if employee_id is None:
        return ErrorResponse(
            code=400, message="No employee linked to this account."
        )

    month_label = month_start.strftime("%Y-%m")

    budgets = _fetch_active_budgets(db, month_start, month_end)
    budgets_by_id = {b.id: b for b in budgets}
    budget_ids = list(budgets_by_id)

    site_targets = _fetch_site_targets_for_budgets(db, budget_ids)
    team_members = _fetch_team_members_for_budgets(db, budget_ids)
    per_site_by_budget = _fetch_per_site_subtotals(db, budget_ids)

    emp_budget_ids = employee_budget_ids(
        site_targets=site_targets,
        team_members=team_members,
        employee_id=employee_id,
    )
    if not emp_budget_ids:
        return SuccessResponse(
            code=200,
            message="No projects for this period.",
            data=MyProjectsOut(month=month_label, total_count=0, items=[]),
        )

    target_by_budget = {
        t.budget_id: int(t.sites_per_month or 0)
        for t in site_targets
        if t.employee_id == employee_id
    }

    # ---- Supporting refs (projects / clients / circles) ----------------
    emp_budgets = [
        budgets_by_id[b] for b in emp_budget_ids if b in budgets_by_id
    ]
    project_ids = {b.project_id for b in emp_budgets}
    circle_ids = {b.circle_id for b in emp_budgets}
    pair_set = {(b.project_id, b.circle_id) for b in emp_budgets}

    projects = _fetch_projects(db, project_ids)
    circles = _fetch_circles(db, circle_ids)
    project_client = _fetch_project_client_ids(db, project_ids)
    clients = _fetch_clients(db, {cid for cid in project_client.values() if cid})

    approved_by_triple = _count_approved_sites_by_emp_pair(
        attendance_db, {employee_id}, pair_set, month_start, month_end
    )

    items = []
    for budget in emp_budgets:
        per_site_rate = per_site_by_budget.get(budget.id, 0.0)
        t_sites = target_by_budget.get(budget.id, 0)
        a_sites = approved_by_triple.get(
            (employee_id, budget.project_id, budget.circle_id), 0
        )
        circle = circles.get(budget.circle_id)
        client_id = project_client.get(budget.project_id)
        client = clients.get(client_id) if client_id else None

        items.append(
            {
                "project": {
                    "id": budget.project_id,
                    "name": projects.get(budget.project_id, ""),
                },
                "client": {
                    "id": client.id if client else None,
                    "name": client.company_name if client else None,
                },
                "circle": {
                    "id": budget.circle_id,
                    "code": circle.code if circle else None,
                    "name": circle.name if circle else None,
                },
                "status": classify_status(
                    _achievement_pct_value(t_sites, a_sites)
                ),
                "sites": _build_sites_block(t_sites, a_sites),
                "revenue": _build_revenue_block(
                    float(t_sites) * float(per_site_rate),
                    float(a_sites) * float(per_site_rate),
                ),
            }
        )

    # Stable, readable order: by project name then circle name.
    items.sort(
        key=lambda it: (
            (it["project"]["name"] or "").lower(),
            (it["circle"]["name"] or "").lower(),
        )
    )

    return SuccessResponse(
        code=200,
        message="My projects fetched successfully.",
        data=MyProjectsOut(
            month=month_label, total_count=len(items), items=items
        ),
    )
