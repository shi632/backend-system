"""Orchestrator: GET /budget/emp/analytics."""

from sqlalchemy.orm import Session

from app.crud.budget.constants import EmployeeAnalyticsStatus
from app.models.model import Circle
from app.schemas.budget import EmployeeAnalyticsFilters, EmpAnalyticsListOut
from app.utils.response import ErrorResponse, SuccessResponse

from ._fetchers import (
    _build_pm_by_budget,
    _count_active_days_bulk,
    _count_approved_sites_by_emp_pair,
    _fetch_active_budgets,
    _fetch_circles,
    _fetch_employee_basics,
    _fetch_per_site_subtotals,
    _fetch_projects,
    _fetch_site_targets_for_budgets,
    _fetch_team_members_for_budgets,
)
from ._kpi_blocks import (
    _build_revenue_block,
    _build_sites_block,
    _calc_efficiency,
)
from ._period import _parse_month


def get_employees_budget_analytics(
    *,
    filters: EmployeeAnalyticsFilters,
    db: Session,
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    """Per-employee monthly analytics across every budget active in the month."""

    try:
        month_start, month_end = _parse_month(filters.month)
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc), success=False)

    page = filters.page
    page_size = filters.page_size
    month_label = month_start.strftime("%Y-%m")

    def _empty_payload(total: int = 0) -> EmpAnalyticsListOut:
        # Centralised so the empty-state response shape matches the
        # populated one byte-for-byte.
        return EmpAnalyticsListOut(
            page=page,
            page_size=page_size,
            total_count=total,
            total_records=total,
            total_pages=max(1, (total + page_size - 1) // page_size),
            month=month_label,
            items=[],
        )

    # ---- 1. Budgets active in this month ---------------------------------
    budgets = _fetch_active_budgets(db, month_start, month_end)
    # `project_id` filter narrows the universe of budgets up-front so the
    # employee eligibility set, achievement counts, pagination and totals
    # all naturally reflect the filter.
    if filters.project_id is not None:
        budgets = [b for b in budgets if b.project_id == filters.project_id]
    if not budgets:
        return SuccessResponse(
            code=200,
            message="No analytics for this period.",
            data=_empty_payload(),
        )

    budget_ids = [b.id for b in budgets]
    budgets_by_id = {b.id: b for b in budgets}

    # ---- 2. Pull all employee-bearing rows in one trip each --------------
    site_targets = _fetch_site_targets_for_budgets(db, budget_ids)
    team_members = _fetch_team_members_for_budgets(db, budget_ids)
    per_site_by_budget = _fetch_per_site_subtotals(db, budget_ids)
    pm_by_budget = _build_pm_by_budget(team_members)

    # Eligibility: appear in either site-targets or team-members on an
    # active budget. We track (employee_id, budget_id) so we can fan out
    # per-budget and merge per-employee later. Dummy / placeholder team
    # rows (employee_id is None) carry no real employee, so they cannot
    # contribute to per-employee analytics and are skipped.
    emp_budget_pairs: set[tuple[int, int]] = set()
    for t in site_targets:
        if t.employee_id is None:
            continue
        emp_budget_pairs.add((t.employee_id, t.budget_id))
    for m in team_members:
        if m.employee_id is None:
            continue
        emp_budget_pairs.add((m.employee_id, m.budget_id))

    # Only site-target rows contribute to sites/revenue *target*. Team-only
    # rows still surface so the planner sees their attendance / efficiency.
    target_by_emp_budget: dict[tuple[int, int], int] = {}
    for t in site_targets:
        if t.employee_id is None:
            continue
        target_by_emp_budget[(t.employee_id, t.budget_id)] = int(
            t.sites_per_month or 0
        )

    if not emp_budget_pairs:
        return SuccessResponse(
            code=200,
            message="No employees assigned in this period.",
            data=_empty_payload(),
        )

    # ---- 3. Bulk-fetch supporting refs ----------------------------------
    project_ids = {b.project_id for b in budgets}
    circle_ids = {b.circle_id for b in budgets}
    pair_set = {(b.project_id, b.circle_id) for b in budgets}

    projects = _fetch_projects(db, project_ids)
    circles = _fetch_circles(db, circle_ids)

    employee_ids = {emp_id for emp_id, _ in emp_budget_pairs}
    pm_emp_ids = set(pm_by_budget.values())
    emp_basics = _fetch_employee_basics(employees_db, employee_ids | pm_emp_ids)

    # ---- 4. Attendance + achievement ------------------------------------
    approved_by_triple = _count_approved_sites_by_emp_pair(
        attendance_db, employee_ids, pair_set, month_start, month_end
    )
    active_days_by_emp = _count_active_days_bulk(
        attendance_db, employee_ids, month_start, month_end
    )

    # ---- 5. Merge per-budget contributions into one row per employee ----
    revenue_target: dict[int, float] = {}
    revenue_achieved: dict[int, float] = {}
    sites_target: dict[int, int] = {}
    sites_achieved: dict[int, int] = {}
    projects_by_emp: dict[int, dict[int, str]] = {}
    circles_by_emp: dict[int, dict[int, Circle]] = {}
    pms_by_emp: dict[int, list[str]] = {}

    for emp_id, b_id in emp_budget_pairs:
        budget = budgets_by_id.get(b_id)
        if budget is None:
            continue

        per_site_rate = per_site_by_budget.get(b_id, 0.0)
        t_sites = target_by_emp_budget.get((emp_id, b_id), 0)
        a_sites = approved_by_triple.get(
            (emp_id, budget.project_id, budget.circle_id), 0
        )

        revenue_target[emp_id] = revenue_target.get(emp_id, 0.0) + (
            float(t_sites) * float(per_site_rate)
        )
        revenue_achieved[emp_id] = revenue_achieved.get(emp_id, 0.0) + (
            float(a_sites) * float(per_site_rate)
        )
        sites_target[emp_id] = sites_target.get(emp_id, 0) + t_sites
        sites_achieved[emp_id] = sites_achieved.get(emp_id, 0) + a_sites

        projects_by_emp.setdefault(emp_id, {})[budget.project_id] = (
            projects.get(budget.project_id, "")
        )
        circle_obj = circles.get(budget.circle_id)
        if circle_obj is not None:
            circles_by_emp.setdefault(emp_id, {})[budget.circle_id] = circle_obj

        pm_id = pm_by_budget.get(b_id)
        if pm_id:
            pm_name = (emp_basics.get(pm_id) or {}).get("name", "")
            if pm_name and pm_name not in pms_by_emp.setdefault(emp_id, []):
                pms_by_emp[emp_id].append(pm_name)

    # ---- 6. Build records (sorted by name) -------------------------------
    records: list[dict] = []
    for emp_id in employee_ids:
        basic = emp_basics.get(emp_id) or {
            "id": emp_id,
            "name": "",
            "designation": "",
        }
        ad = int(active_days_by_emp.get(emp_id, 0))
        t_sites = sites_target.get(emp_id, 0)
        a_sites = sites_achieved.get(emp_id, 0)
        records.append(
            {
                "employee": {
                    **basic,
                    "pm": ", ".join(pms_by_emp.get(emp_id, [])),
                },
                "projects": [
                    {"id": pid, "name": pname}
                    for pid, pname in projects_by_emp.get(emp_id, {}).items()
                ],
                "circles": [
                    {"id": c.id, "code": c.code, "name": c.name}
                    for c in circles_by_emp.get(emp_id, {}).values()
                ],
                "revenue": _build_revenue_block(
                    revenue_target.get(emp_id, 0.0),
                    revenue_achieved.get(emp_id, 0.0),
                ),
                "sites": _build_sites_block(t_sites, a_sites),
                "attendance": {"active_days": ad},
                "efficiency": _calc_efficiency(a_sites, t_sites, ad),
            }
        )

    records.sort(key=lambda r: (r["employee"].get("name") or "").lower())

    # ---- 7. Optional search + pagination --------------------------------
    # Search matches employee name / short_name OR any of their
    # project/circle names so the planner can filter the list to
    # "who worked on Project X this month". Case-insensitive substring
    # match; cheap on the merged list.
    if filters.search:
        needle = filters.search.lower()

        def _matches(rec: dict) -> bool:
            emp = rec.get("employee") or {}
            if needle in (emp.get("name") or "").lower():
                return True
            if needle in (emp.get("short_name") or "").lower():
                return True
            for p in rec.get("projects", []):
                if needle in (p.get("name") or "").lower():
                    return True
            for c in rec.get("circles", []):
                if needle in (c.get("name") or "").lower() or needle in (
                    c.get("code") or ""
                ).lower():
                    return True
            return False

        records = [r for r in records if _matches(r)]

    # ---- 7b. Status filter (on sites achievement %) ---------------------
    # Bucket boundary and labels both live on EmployeeAnalyticsStatus so
    # tuning the threshold or renaming a bucket is a one-line change.
    # Driven by the sites block since site delivery is the primary KPI.
    if filters.status:
        threshold = EmployeeAnalyticsStatus.THRESHOLD_PERCENT

        def _pct(rec: dict) -> float:
            raw = (rec.get("sites") or {}).get("achievement_percentage") or "0%"
            try:
                return float(str(raw).rstrip("%"))
            except ValueError:
                return 0.0

        if filters.status == EmployeeAnalyticsStatus.ON_TRACK:
            records = [r for r in records if _pct(r) >= threshold]
        elif filters.status == EmployeeAnalyticsStatus.UNDER_ALLOCATED:
            records = [r for r in records if _pct(r) < threshold]

    total = len(records)
    if filters.is_export:
        # Export mode: bypass pagination, return every matching record on
        # a single page so the caller can dump the full dataset for the
        # selected month.
        page_records = records
        out_page = 1
        out_page_size = total if total > 0 else page_size
        total_pages = 1
    else:
        total_pages = max(1, (total + page_size - 1) // page_size)
        offset = (page - 1) * page_size
        page_records = records[offset : offset + page_size]
        out_page = page
        out_page_size = page_size

    return SuccessResponse(
        code=200,
        message="Employee analytics fetched successfully.",
        data=EmpAnalyticsListOut(
            page=out_page,
            page_size=out_page_size,
            total_count=total,
            total_records=len(page_records),
            total_pages=total_pages,
            month=month_label,
            items=page_records,
        ),
    )
