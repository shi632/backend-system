"""Raw reads powering the Work Done (Plan vs Actual) KPI.

Cross-DB layout:

* ACTIVE project budgets (plan source) live in **projects** DB.
* ``work_done_submissions`` (actual source) live in **attendance** DB.

We never JOIN across DBs — each side is queried independently and the
service layer stitches them together by month bucket.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Dict, List, NamedTuple, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.dashboard.portfolio_health.constants import (
    BUDGET_STATUS_ACTIVE,
    INCOME_SUBMISSION_STATUSES,
)
from app.models.budget import ProjectBudget
from app.models.model import WorkDoneSubmission


class ActiveBudgetWindow(NamedTuple):
    """Per-project plan window pulled from the latest ACTIVE budget."""

    project_id: int
    projected_revenue: Decimal
    start_date: Optional[datetime]      # tz-aware UTC midnight
    duration_months: Decimal


def fetch_active_budget_windows(
    projects_db: Session,
) -> List[ActiveBudgetWindow]:
    """Return one plan window per project with an ACTIVE budget.

    When a project has multiple ACTIVE budgets (schema doesn't forbid
    it) the newest by ``id`` wins — same rule the rest of the
    dashboard uses.
    """
    from datetime import time, timezone

    rows = (
        projects_db.query(
            ProjectBudget.project_id,
            ProjectBudget.projected_revenue,
            ProjectBudget.start_date,
            ProjectBudget.duration_months,
            ProjectBudget.id,
        )
        .filter(ProjectBudget.status == BUDGET_STATUS_ACTIVE)
        .order_by(ProjectBudget.project_id, ProjectBudget.id.desc())
        .all()
    )

    seen: set[int] = set()
    out: List[ActiveBudgetWindow] = []
    for r in rows:
        if r.project_id in seen:
            continue
        seen.add(r.project_id)

        start = r.start_date
        if start is not None and not isinstance(start, datetime):
            start = datetime.combine(start, time.min, tzinfo=timezone.utc)
        elif isinstance(start, datetime) and start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)

        out.append(
            ActiveBudgetWindow(
                project_id=r.project_id,
                projected_revenue=Decimal(str(r.projected_revenue or 0)),
                start_date=start,
                duration_months=Decimal(str(r.duration_months or 0)),
            )
        )
    return out


def fetch_wd_actual_by_month(
    attendance_db: Session,
    start: datetime,
    end: datetime,
) -> Dict[Tuple[int, int], Decimal]:
    """Return ``{(year, month): SUM(amount)}`` for billable submissions.

    Window is ``[start, end)`` against
    ``WorkDoneSubmission.submitted_at`` — the moment the income was
    actually claimed. Submissions in DRAFT / REJECTED / CANCELLED
    states are excluded; see
    :data:`app.crud.dashboard.portfolio_health.constants.INCOME_SUBMISSION_STATUSES`.
    """
    month_expr = func.date_trunc("month", WorkDoneSubmission.submitted_at)
    rows = (
        attendance_db.query(
            month_expr.label("bucket"),
            func.coalesce(func.sum(WorkDoneSubmission.amount), 0).label("total"),
        )
        .filter(
            WorkDoneSubmission.status.in_(INCOME_SUBMISSION_STATUSES),
            WorkDoneSubmission.amount.isnot(None),
            WorkDoneSubmission.submitted_at.isnot(None),
            WorkDoneSubmission.submitted_at >= start,
            WorkDoneSubmission.submitted_at < end,
        )
        .group_by(month_expr)
        .all()
    )

    out: Dict[Tuple[int, int], Decimal] = {}
    for r in rows:
        ts = r.bucket
        if ts is None:
            continue
        out[(ts.year, ts.month)] = Decimal(str(r.total or 0))
    return out
