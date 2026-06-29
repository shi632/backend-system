"""Portfolio Health KPI orchestrator.

Implements the dual-index health model described in the design doc:

  * ``CPI_rev = actual_revenue / (plan_revenue * elapsed_ratio)``
  * ``SPI_site = actual_sites   / (plan_sites   * elapsed_ratio)``

Each project is bucketed into one of four statuses by comparing both
indices against the configured tolerance bands and combining them:

  * On Track  — both indices healthy
  * At Risk   — exactly one index off-track
  * Critical  — both indices off-track (or any in critical band)
  * On Hold   — project hasn't started yet within the filter window
                (no plan attributable, or planned start is in the future)

The whole computation is pure once the raw rows are in hand — easy to
unit-test by feeding fixture rows into :func:`_score_project`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.dashboard.income_vs_expense.period import (
    overall_range,
    resolve_buckets,
)
from app.crud.dashboard.portfolio_health.constants import (
    DAYS_PER_MONTH,
    GRACE_ELAPSED_RATIO,
    HEALTHY_INDEX_MIN,
    WARNING_INDEX_MIN,
)
from app.crud.dashboard.portfolio_health.queries import (
    ActiveBudgetRow,
    fetch_active_budgets,
    fetch_actual_revenue_by_project,
    fetch_completed_sites_by_project,
)
from app.schemas.dashboard import (
    PortfolioHealthProject,
    PortfolioHealthResponse,
)

# Status labels surfaced in the response — kept as plain strings so the
# frontend can render them directly without a translation table.
STATUS_ON_TRACK = "On Track"
STATUS_AT_RISK = "At Risk"
STATUS_CRITICAL = "Critical"
STATUS_ON_HOLD = "On Hold"

_HEALTHY = "healthy"
_WARNING = "warning"
_CRITICAL = "critical"


@dataclass(frozen=True)
class _Window:
    """A concrete date window with both ends as tz-aware UTC datetimes."""

    start: datetime
    end: datetime          # exclusive

    @property
    def days(self) -> float:
        return max((self.end - self.start).total_seconds() / 86400.0, 0.0)


def compute_portfolio_health(
    date_filter,
    today: Optional[datetime],
    attendance_db: Session,
    projects_db: Session,
) -> PortfolioHealthResponse:
    """Aggregate per-project health into a pie payload + project list.

    ``today`` defaults to ``datetime.now(UTC)`` and is parametrised
    purely so tests can pin a deterministic clock.
    """
    if today is None:
        today = datetime.now(timezone.utc)

    # Resolve the filter into a concrete UTC window. We piggy-back on
    # the bucket helpers used by income-vs-expense so date semantics
    # stay identical across the dashboard.
    buckets = resolve_buckets(date_filter, today)
    filter_start, filter_end = overall_range(buckets)
    filter_window = _Window(start=filter_start, end=filter_end)

    budgets = fetch_active_budgets(projects_db)
    project_ids = [b.project_id for b in budgets]

    # Pull both actual sources in one round-trip each — bounded by the
    # filter window so we never aggregate data outside the period.
    actual_revenue = fetch_actual_revenue_by_project(
        attendance_db, project_ids, filter_window.start, filter_window.end
    )
    actual_sites = fetch_completed_sites_by_project(
        attendance_db, project_ids, filter_window.start, filter_window.end
    )

    projects: List[PortfolioHealthProject] = []
    counts = {
        STATUS_ON_TRACK: 0,
        STATUS_AT_RISK: 0,
        STATUS_CRITICAL: 0,
        STATUS_ON_HOLD: 0,
    }
    for b in budgets:
        proj = _score_project(
            budget=b,
            filter_window=filter_window,
            today=today,
            actual_revenue=actual_revenue.get(b.project_id, Decimal(0)),
            actual_sites=actual_sites.get(b.project_id, 0),
        )
        if proj is None:
            # Project window doesn't overlap the filter at all and it
            # hasn't started in the future either — exclude from this
            # filter's portfolio total.
            continue
        counts[proj.status] = counts.get(proj.status, 0) + 1
        projects.append(proj)

    total = len(projects)
    return PortfolioHealthResponse(
        labels=[STATUS_ON_TRACK, STATUS_AT_RISK, STATUS_CRITICAL, STATUS_ON_HOLD],
        series=[
            float(counts[STATUS_ON_TRACK]),
            float(counts[STATUS_AT_RISK]),
            float(counts[STATUS_CRITICAL]),
            float(counts[STATUS_ON_HOLD]),
        ],
        total=float(total),
        projects=projects,
    )


def compute_project_status_map(
    date_filter,
    today: Optional[datetime],
    attendance_db: Session,
    projects_db: Session,
) -> dict[int, str]:
    """Return ``{project_id: status}`` using the Portfolio Health formula.

    Thin wrapper around :func:`compute_portfolio_health` for callers
    that only need the per-project status label (e.g. the P&L by
    Project report). Projects without an active budget are absent
    from the map — callers should default them to
    :data:`STATUS_ON_HOLD`.
    """
    response = compute_portfolio_health(
        date_filter, today, attendance_db, projects_db
    )
    return {p.project_id: p.status for p in response.projects}


# ---------------------------------------------------------------------------
# Pure scoring helpers
# ---------------------------------------------------------------------------


def _score_project(
    budget: ActiveBudgetRow,
    filter_window: _Window,
    today: datetime,
    actual_revenue: Decimal,
    actual_sites: int,
) -> Optional[PortfolioHealthProject]:
    """Score one project against the filter window.

    Returns ``None`` if the project has no business being in this
    filter's portfolio (started + ended before the window, or no
    plan at all).
    """
    if budget.start_date is None or budget.duration_months <= 0:
        return None

    project_start = budget.start_date
    project_end = project_start + timedelta(
        days=float(budget.duration_months) * DAYS_PER_MONTH
    )

    # On Hold: planned start is after the filter window's last day.
    if project_start >= filter_window.end:
        return PortfolioHealthProject(
            project_id=budget.project_id,
            project_name=budget.project_name,
            status=STATUS_ON_HOLD,
            planned_revenue=0.0,
            actual_revenue=float(actual_revenue),
            revenue_index=None,
            planned_sites=0,
            actual_sites=actual_sites,
            site_index=None,
            elapsed_ratio=0.0,
        )

    # Compute the *overlap* of the project window with the filter — this
    # is the slice of the project's plan attributable to the filter.
    overlap_start = max(project_start, filter_window.start)
    overlap_end = min(project_end, filter_window.end)
    if overlap_end <= overlap_start:
        # Project window completely outside the filter (ended before
        # the filter started). Not a portfolio entry for this period.
        return None
    overlap = _Window(start=overlap_start, end=overlap_end)

    project_days = max(
        (project_end - project_start).total_seconds() / 86400.0, 1.0
    )

    # Plan attributable to the overlap window — linear allocation.
    # Revenue prorates against the project's total duration; site
    # target prorates the per-month cadence onto the overlap days.
    plan_revenue = (
        float(budget.projected_revenue) * (overlap.days / project_days)
    )
    plan_sites = (
        budget.total_sites_per_month * (overlap.days / DAYS_PER_MONTH)
    )

    # Elapsed ratio within the overlap: 0 if today < overlap_start
    # (plan exists but nothing should have happened yet), 1.0 if the
    # overlap window has fully passed.
    if today <= overlap.start:
        elapsed_ratio = 0.0
    elif today >= overlap.end:
        elapsed_ratio = 1.0
    else:
        elapsed_ratio = (today - overlap.start).total_seconds() / (
            overlap.end - overlap.start
        ).total_seconds()
    elapsed_ratio = max(0.0, min(1.0, elapsed_ratio))

    # Project plan exists but execution hasn't started in the window
    # yet → On Hold for this filter (matches the "not started yet" rule).
    if elapsed_ratio == 0.0:
        return PortfolioHealthProject(
            project_id=budget.project_id,
            project_name=budget.project_name,
            status=STATUS_ON_HOLD,
            planned_revenue=plan_revenue,
            actual_revenue=float(actual_revenue),
            revenue_index=None,
            planned_sites=plan_sites,
            actual_sites=actual_sites,
            site_index=None,
            elapsed_ratio=0.0,
        )

    expected_revenue = plan_revenue * elapsed_ratio
    expected_sites = plan_sites * elapsed_ratio

    revenue_index = (
        float(actual_revenue) / expected_revenue
        if expected_revenue > 0
        else None
    )
    site_index = (
        actual_sites / expected_sites if expected_sites > 0 else None
    )

    in_grace = elapsed_ratio < GRACE_ELAPSED_RATIO
    rev_band = _band(revenue_index, in_grace)
    site_band = _band(site_index, in_grace)
    status = _combine(rev_band, site_band)

    return PortfolioHealthProject(
        project_id=budget.project_id,
        project_name=budget.project_name,
        status=status,
        planned_revenue=plan_revenue,
        actual_revenue=float(actual_revenue),
        revenue_index=revenue_index,
        planned_sites=plan_sites,
        actual_sites=actual_sites,
        site_index=site_index,
        elapsed_ratio=elapsed_ratio,
    )


def _band(index: Optional[float], in_grace: bool) -> str:
    """Map an SPI/CPI index to a band, respecting the grace floor.

    ``None`` (no plan to measure against) is treated as healthy — the
    project simply has no expectation on that axis for this window.
    """
    if index is None:
        return _HEALTHY
    if index >= HEALTHY_INDEX_MIN:
        return _HEALTHY
    if index >= WARNING_INDEX_MIN:
        return _WARNING
    # Below 80% — would be critical, but grace window keeps us at warning
    # to avoid day-1 false alarms when the denominator is tiny.
    return _WARNING if in_grace else _CRITICAL


def _combine(rev_band: str, site_band: str) -> str:
    """Combine the two per-axis bands into a single project status."""
    if rev_band == _CRITICAL and site_band == _CRITICAL:
        return STATUS_CRITICAL
    if rev_band == _CRITICAL or site_band == _CRITICAL:
        # One axis is critical — pull the project into Critical even
        # if the other axis is fine. A blown number on either side
        # warrants the strongest signal.
        return STATUS_CRITICAL
    failed = int(rev_band != _HEALTHY) + int(site_band != _HEALTHY)
    if failed == 0:
        return STATUS_ON_TRACK
    if failed == 1:
        return STATUS_AT_RISK
    return STATUS_AT_RISK  # both warning, neither critical
