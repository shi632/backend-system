"""Service layer for the Monthly Trend (Revenue & Margin %) chart.

Builds the per-month rollup across every project that has an active
budget for the requested calendar year:

* **Planned Revenue / Cost** -- each budget contributes
  ``projected_revenue / duration_months`` (resp. cost) to every month
  that falls inside its execution window
  ``[effective_start, effective_start + ceil(duration_months))``.
  ``effective_start`` is the budget's ``start_date`` when set,
  otherwise its ``created_at`` date (so budgets without an explicit
  start still anchor to a real month).
* **Actual Revenue** -- Σ approved ``work_done_submissions.amount``
  per month (``decided_at`` drives the bucket).
* **Actual Cost** -- Σ ``vendor_bill_assignments.expected_amount``
  per month (parent ``vendor_bills.bill_date`` drives the bucket),
  restricted to assignments that resolve to a budgeted project.
* **Actual Margin %** -- ``(actual_revenue - actual_cost) /
  actual_revenue * 100``; 0 when ``actual_revenue`` is 0.

Output is shaped for an ApexCharts mixed bar + line chart.
Cross-DB strategy follows ``docs/cross_db_manual_join_pattern.md``.
"""

import calendar
from datetime import date

from sqlalchemy.orm import Session

from app.crud.reports.projects.monthly_trend_revenue_margin.queries import (
    get_active_budget_plan_slices,
    get_actual_revenue_rows,
    get_billed_assignment_rows,
    get_project_id_for_assignments,
)
from app.schemas.reports.projects import (
    MonthlyTrendRevenueMarginResponse,
    MonthlyTrendSeries,
)


def _budget_window_months(
    start_date: "date | None",
    duration_months: float,
) -> "set[tuple[int, int]]":
    """Return ``{(year, month), ...}`` covered by a budget.

    Window is half-open: ``[start_date, start_date + ceil(duration))``.
    Returns an empty set when the budget has no ``start_date`` or its
    duration is non-positive -- such budgets can't be placed on a
    specific calendar month and therefore contribute nothing.
    """
    if start_date is None or duration_months <= 0:
        return set()

    months_span = int(duration_months) + (1 if duration_months % 1 > 0 else 0)
    out: set[tuple[int, int]] = set()
    base = start_date.year * 12 + (start_date.month - 1)
    for offset in range(months_span):
        idx = base + offset
        out.add((idx // 12, idx % 12 + 1))
    return out


def compute_monthly_trend_revenue_margin(
    year: int,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
) -> MonthlyTrendRevenueMarginResponse:
    """Compute the Monthly Trend payload for the given calendar ``year``."""

    # --- 1. Enumerate the 12 months of the requested year. ------------
    from_date_val = date(year, 1, 1)
    to_date_val = date(year, 12, 31)
    months: list[tuple[int, int]] = [(year, m) for m in range(1, 13)]

    # --- 2. Plan side -- spread each budget across its window months. -
    plan_slices = get_active_budget_plan_slices(projects_db)
    project_ids = [row[0] for row in plan_slices]

    planned_rev_by_month: dict[tuple[int, int], float] = {ym: 0.0 for ym in months}
    planned_cost_by_month: dict[tuple[int, int], float] = {ym: 0.0 for ym in months}

    for _pid, revenue, total_cost, duration, start_date in plan_slices:
        if duration <= 0:
            continue
        monthly_rev = revenue / duration
        monthly_cost = total_cost / duration
        window = _budget_window_months(start_date, duration)
        if not window:
            continue
        for ym in months:
            if ym not in window:
                continue
            planned_rev_by_month[ym] += monthly_rev
            planned_cost_by_month[ym] += monthly_cost

    # --- 3. Actual side -- pull rows once, bucket in Python. -----------
    actual_rev_by_month: dict[tuple[int, int], float] = {ym: 0.0 for ym in months}
    for decided_at, amount in get_actual_revenue_rows(
        attendance_db,
        project_ids,
        from_date=from_date_val,
        to_date=to_date_val,
    ):
        ym = (decided_at.year, decided_at.month)
        if ym in actual_rev_by_month:
            actual_rev_by_month[ym] += amount

    actual_cost_by_month: dict[tuple[int, int], float] = {ym: 0.0 for ym in months}
    billed_rows = get_billed_assignment_rows(
        reimbursement_db, from_date=from_date_val, to_date=to_date_val
    )
    if billed_rows:
        assignment_to_project = get_project_id_for_assignments(
            attendance_db, {row[0] for row in billed_rows}
        )
        budgeted_set = set(project_ids)
        for assignment_id, bill_date, amount in billed_rows:
            project_id = assignment_to_project.get(assignment_id)
            if project_id is None or project_id not in budgeted_set:
                continue
            ym = (bill_date.year, bill_date.month)
            if ym in actual_cost_by_month:
                actual_cost_by_month[ym] += amount

    # --- 4. Pivot to ApexCharts shape (x-axis = short month names). ---
    categories: list[str] = []
    planned_rev_data: list[float] = []
    actual_rev_data: list[float] = []
    actual_margin_data: list[float] = []

    for ym in months:
        _y, month = ym
        categories.append(calendar.month_abbr[month])
        planned_rev_data.append(round(planned_rev_by_month[ym], 2))

        actual_rev = actual_rev_by_month[ym]
        actual_cost = actual_cost_by_month[ym]
        actual_rev_data.append(round(actual_rev, 2))

        margin_pct = (
            ((actual_rev - actual_cost) / actual_rev * 100.0)
            if actual_rev > 0
            else 0.0
        )
        actual_margin_data.append(round(margin_pct, 2))

    return MonthlyTrendRevenueMarginResponse(
        year=year,
        categories=categories,
        series=[
            MonthlyTrendSeries(
                name="Planned Revenue",
                type="column",
                data=planned_rev_data,
            ),
            MonthlyTrendSeries(
                name="Actual Revenue",
                type="column",
                data=actual_rev_data,
            ),
            MonthlyTrendSeries(
                name="Actual Margin %",
                type="line",
                data=actual_margin_data,
            ),
        ],
    )
