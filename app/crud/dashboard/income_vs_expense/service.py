"""Orchestrator for the Income vs Expense KPI.

Pipeline:
    1. ``date_filter`` resolves to a list of month buckets via
       :mod:`.period`.
    2. ``fetch_completed_work_sites`` returns the derived-completed
       sites whose completion anchor falls in the overall range.
    3. Income per site comes from ``fetch_income_by_work_site``
       (work-done submissions in statuses 1/2).
    4. Expense per site comes from
       :func:`compute_expense_by_work_site` — a real-data sum of
       material + vendor + misc + manpower (no budget snapshot).
    5. Sites are grouped by their completion-anchor month; both series
       are aggregated per bucket and shaped via :func:`build_bar_chart`.

The endpoint contract (``BarChartResponse``) is unchanged.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.crud.dashboard.builders import build_bar_chart
from app.crud.dashboard.income_vs_expense.calculations import (
    safe_sum,
    to_chart_amount,
)
from app.crud.dashboard.income_vs_expense.expense import compute_expense_by_work_site
from app.crud.dashboard.income_vs_expense.period import (
    Bucket,
    bucket_for_datetime,
    overall_range,
    resolve_buckets,
)
from app.crud.dashboard.income_vs_expense.queries import (
    CompletedWorkSiteRow,
    fetch_completed_work_sites,
    fetch_income_by_work_site,
)
from app.schemas.dashboard import BarChartResponse, DateFilter


_INCOME_SERIES = "Income (WD)"
_EXPENSE_SERIES = "Expense"


def _group_sites_by_bucket(
    sites: List[CompletedWorkSiteRow],
    buckets: List[Bucket],
) -> Dict[str, List[CompletedWorkSiteRow]]:
    """Bucket sites by completion-anchor month label."""
    grouped: Dict[str, List[CompletedWorkSiteRow]] = {b.label: [] for b in buckets}
    for site in sites:
        bucket = bucket_for_datetime(buckets, site.anchor_at)
        if bucket is not None:
            grouped[bucket.label].append(site)
    return grouped


def _sum_by_bucket(
    bucket_sites: List[CompletedWorkSiteRow],
    amount_by_ws: Dict[int, Decimal],
) -> Decimal:
    """Sum a per-work-site amount map over the sites in one bucket."""
    return safe_sum(amount_by_ws.get(s.id, Decimal("0")) for s in bucket_sites)


def compute_income_vs_expense(
    date_filter: DateFilter,
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
    today: Optional[date] = None,
) -> BarChartResponse:
    """Compute the Income vs Expense chart payload for ``date_filter``.

    ``today`` is overridable for deterministic testing; in production
    callers can omit it.
    """
    buckets = resolve_buckets(date_filter, today=today)
    start, end = overall_range(buckets)

    sites = fetch_completed_work_sites(attendance_db, start, end)

    if not sites:
        # Empty path: keep the chart well-formed (zeroed series) so
        # the frontend doesn't have to special-case it.
        zeros = [0.0] * len(buckets)
        return build_bar_chart(
            categories=[b.label for b in buckets],
            series=[(_INCOME_SERIES, zeros), (_EXPENSE_SERIES, zeros)],
        )

    work_site_ids = [s.id for s in sites]
    # Material cost needs (project_id, site_id) tuples, not work_site_id.
    site_meta: Dict[int, Tuple[int, int]] = {
        s.id: (s.project_id, s.site_id) for s in sites
    }

    income_by_ws = fetch_income_by_work_site(attendance_db, work_site_ids)
    expense_by_ws = compute_expense_by_work_site(
        sites=sites,
        site_meta=site_meta,
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
    )

    sites_by_bucket = _group_sites_by_bucket(sites, buckets)

    categories: List[str] = []
    income_data: List[float] = []
    expense_data: List[float] = []
    for bucket in buckets:
        bucket_sites = sites_by_bucket[bucket.label]
        categories.append(bucket.label)
        income_data.append(to_chart_amount(_sum_by_bucket(bucket_sites, income_by_ws)))
        expense_data.append(
            to_chart_amount(_sum_by_bucket(bucket_sites, expense_by_ws))
        )

    return build_bar_chart(
        categories=categories,
        series=[(_INCOME_SERIES, income_data), (_EXPENSE_SERIES, expense_data)],
    )
