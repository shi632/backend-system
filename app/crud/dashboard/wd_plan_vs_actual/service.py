"""Orchestrator for the Work Done (Plan vs Actual) KPI.

Pipeline:
    1. ``date_filter`` resolves to a list of month buckets via
       :mod:`app.crud.dashboard.income_vs_expense.period` — same
       semantics as every other dashboard chart.
    2. ACTIVE project budgets are pulled once; each contributes a
       per-bucket planned amount prorated by the day overlap between
       the bucket and the budget's
       ``[start_date, start_date + duration_months)`` window.
    3. Actual revenue per month is read in a single grouped query
       over ``work_done_submissions`` (statuses 1/2) bucketed by
       ``submitted_at``.
    4. Both series are shaped into the standard ``BarChartResponse``
       via :func:`build_bar_chart`, preserving the existing endpoint
       contract.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.dashboard.builders import build_bar_chart
from app.crud.dashboard.income_vs_expense.calculations import (
    safe_sum,
    to_chart_amount,
)
from app.crud.dashboard.income_vs_expense.period import (
    Bucket,
    overall_range,
    resolve_buckets,
)
from app.crud.dashboard.portfolio_health.constants import DAYS_PER_MONTH
from app.crud.dashboard.wd_plan_vs_actual.queries import (
    ActiveBudgetWindow,
    fetch_active_budget_windows,
    fetch_wd_actual_by_month,
)
from app.schemas.dashboard import BarChartResponse, DateFilter


_PLAN_SERIES = "Plan"
_ACTUAL_SERIES = "Actual"


def _bucket_plan_contribution(
    budget: ActiveBudgetWindow, bucket: Bucket
) -> Decimal:
    """Return this budget's prorated plan amount for ``bucket``.

    Linear amortization across the project window: each day of the
    budget contributes ``projected_revenue / total_days``; the
    bucket's contribution is the sum over the overlapping days.
    """
    if (
        budget.start_date is None
        or budget.duration_months <= 0
        or budget.projected_revenue <= 0
    ):
        return Decimal("0")

    total_days = float(budget.duration_months) * DAYS_PER_MONTH
    if total_days <= 0:
        return Decimal("0")

    project_end = budget.start_date + timedelta(days=total_days)
    overlap_start = max(budget.start_date, bucket.start)
    overlap_end = min(project_end, bucket.end)
    if overlap_end <= overlap_start:
        return Decimal("0")

    overlap_days = (overlap_end - overlap_start).total_seconds() / 86400.0
    ratio = Decimal(str(overlap_days / total_days))
    return budget.projected_revenue * ratio


def compute_wd_plan_vs_actual(
    date_filter: DateFilter,
    attendance_db: Session,
    projects_db: Session,
    today: Optional[date] = None,
) -> BarChartResponse:
    """Compute the Plan vs Actual chart payload for ``date_filter``.

    ``today`` is overridable purely so tests can pin a deterministic
    clock.
    """
    buckets = resolve_buckets(date_filter, today=today)
    start, end = overall_range(buckets)

    budgets = fetch_active_budget_windows(projects_db)
    actual_by_month = fetch_wd_actual_by_month(attendance_db, start, end)

    categories: List[str] = []
    plan_data: List[float] = []
    actual_data: List[float] = []
    for bucket in buckets:
        categories.append(bucket.label)
        plan_total = safe_sum(
            _bucket_plan_contribution(b, bucket) for b in budgets
        )
        actual_total = actual_by_month.get(
            (bucket.year, bucket.month), Decimal("0")
        )
        plan_data.append(to_chart_amount(plan_total))
        actual_data.append(to_chart_amount(actual_total))

    return build_bar_chart(
        categories=categories,
        series=[(_PLAN_SERIES, plan_data), (_ACTUAL_SERIES, actual_data)],
    )
