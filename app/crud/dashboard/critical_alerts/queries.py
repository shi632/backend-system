"""Per-metric count queries for the Critical Alerts tile.

Each function returns a single integer. They are intentionally
independent so a slow/failing query in one bucket does not block the
others — the orchestrator in :mod:`service` runs them sequentially and
falls back to ``0`` on per-bucket failure.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.crud.dashboard.critical_alerts.constants import (
    ATTENDANCE_STATUS_ABSENT_NA,
    BUDGET_STATUS_LIVE,
    CLAIM_FINAL_STEP,
)
from app.crud.dashboard.income_vs_expense.expense.aggregator import (
    compute_expense_by_work_site,
)
from app.crud.dashboard.income_vs_expense.queries import (
    fetch_completed_work_sites,
)
from app.crud.dashboard.pending_wcc_ageing.queries import (
    fetch_pending_assignments,
)
from app.models.budget import ProjectBudget
from app.models.model import Attendance, ClaimApproval, Claims


# Lifetime window for the cost overrun calculation — matches
# `_OVERALL_START` / `_OVERALL_END` in `fetchers.py`.
_LIFETIME_START = datetime(1970, 1, 1, tzinfo=timezone.utc)
_LIFETIME_END = datetime(9999, 1, 1, tzinfo=timezone.utc)


def count_attendance_na_today(attendance_db: Session, today: datetime) -> int:
    """Count ABSENT_NA rows for the previous day (UTC day window).

    The mark-absent-na cron runs each morning and finalises the prior
    day's no-shows (records' ``created_at`` is stamped to the
    processed ``target_day`` at 00:00 UTC). Querying ``today`` would
    therefore always be 0 until the next cron run, so we look back one
    day to surface the latest finalised tally.
    """
    today_start = today.replace(hour=0, minute=0, second=0, microsecond=0)
    day_start = today_start - timedelta(days=1)
    day_end = today_start
    return int(
        attendance_db.query(func.count(Attendance.id))
        .filter(
            Attendance.status == ATTENDANCE_STATUS_ABSENT_NA,
            Attendance.created_at >= day_start,
            Attendance.created_at < day_end,
        )
        .scalar()
        or 0
    )


def count_wcc_aged(attendance_db: Session, now: datetime, threshold_days: int) -> int:
    """Count pending WCCs whose age is >= ``threshold_days``.

    Reuses :func:`fetch_pending_assignments` so this matches the WCC
    Aging tile exactly.
    """
    rows = fetch_pending_assignments(attendance_db)
    aged = 0
    for row in rows:
        pending_at = row.pending_at
        if pending_at.tzinfo is None:
            pending_at = pending_at.replace(tzinfo=timezone.utc)
        if (now - pending_at).days >= threshold_days:
            aged += 1
    return aged


def count_claims_aged(
    reimbursement_db: Session, now: datetime, threshold_days: int
) -> int:
    """Count claims created >= ``threshold_days`` ago that have not yet
    reached the final approval step (``CLAIM_FINAL_STEP``).

    The "still pending" check mirrors the ADMIN branch of
    ``_pending_reimbursement_query`` — any claim whose latest approval
    step is not the final one is considered open.
    """
    cutoff = now - timedelta(days=threshold_days)

    latest_at_subq = (
        reimbursement_db.query(
            ClaimApproval.claim_id.label("claim_id"),
            func.max(ClaimApproval.approved_at).label("max_at"),
        )
        .group_by(ClaimApproval.claim_id)
        .subquery()
    )
    latest_step_subq = (
        reimbursement_db.query(
            ClaimApproval.claim_id.label("claim_id"),
            ClaimApproval.step.label("latest_step"),
        )
        .join(
            latest_at_subq,
            and_(
                ClaimApproval.claim_id == latest_at_subq.c.claim_id,
                ClaimApproval.approved_at == latest_at_subq.c.max_at,
            ),
        )
        .subquery()
    )

    return int(
        reimbursement_db.query(func.count(Claims.id))
        .outerjoin(latest_step_subq, latest_step_subq.c.claim_id == Claims.id)
        .filter(
            Claims.created_at <= cutoff,
            func.coalesce(latest_step_subq.c.latest_step, "") != CLAIM_FINAL_STEP,
        )
        .scalar()
        or 0
    )


def _active_budget_planned_cost_by_project(
    projects_db: Session,
) -> Dict[int, Decimal]:
    """Return ``{project_id: projected_total_cost}`` for live (L1_APPROVED)
    budgets.

    When a project somehow has multiple live budget rows (shouldn't
    happen, but is allowed by the schema) the highest id wins — newest
    baseline.
    """
    rows = (
        projects_db.query(
            ProjectBudget.project_id,
            ProjectBudget.projected_total_cost,
        )
        .filter(ProjectBudget.status == BUDGET_STATUS_LIVE)
        .order_by(ProjectBudget.project_id, ProjectBudget.id.desc())
        .all()
    )

    planned: Dict[int, Decimal] = {}
    for r in rows:
        if r.project_id in planned:
            continue
        if r.projected_total_cost is None:
            continue
        planned[r.project_id] = Decimal(str(r.projected_total_cost))
    return planned


def count_project_cost_overruns(
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
) -> int:
    """Count live-baseline projects whose lifetime actual cost exceeds
    their ``projected_total_cost``.

    Lifetime actuals are sourced from the canonical income-vs-expense
    expense aggregator (material + vendor + misc + manpower), summed
    over every completed work-site that rolls up to the project.
    """
    planned = _active_budget_planned_cost_by_project(projects_db)
    if not planned:
        return 0

    sites = fetch_completed_work_sites(
        attendance_db, _LIFETIME_START, _LIFETIME_END
    )
    if not sites:
        return 0

    site_meta = {s.id: (s.project_id, s.site_id) for s in sites}
    expense_by_ws = compute_expense_by_work_site(
        sites=sites,
        site_meta=site_meta,
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
    )

    actual_by_project: Dict[int, Decimal] = {}
    for ws in sites:
        actual_by_project[ws.project_id] = (
            actual_by_project.get(ws.project_id, Decimal("0"))
            + expense_by_ws.get(ws.id, Decimal("0"))
        )

    return sum(
        1
        for pid, planned_cost in planned.items()
        if actual_by_project.get(pid, Decimal("0")) > planned_cost
    )
