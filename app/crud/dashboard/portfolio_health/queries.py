"""Raw read queries powering the Portfolio Health KPI.

Each helper does one focused read and returns plain primitives, keeping
the orchestrator in :mod:`.service` DB-agnostic and testable.

Cross-DB layout
---------------
* Budgets / projects live in **projects** DB.
* Work-done amounts + work-sites live in **attendance** DB.

We never JOIN across DBs — IDs come from one DB and are batched as
``.in_(...)`` into the other (see :doc:`cross_db_manual_join_pattern`).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Dict, Iterable, List, NamedTuple, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.dashboard.income_vs_expense.queries import (
    _completed_site_rollup_subquery,
)
from app.crud.dashboard.portfolio_health.constants import (
    BUDGET_STATUS_ACTIVE,
    INCOME_SUBMISSION_STATUSES,
)
from app.models.budget import ProjectBudget
from app.models.model import Project, WorkDoneSubmission, WorkSite


class ActiveBudgetRow(NamedTuple):
    """Per-project baseline pulled from the latest ACTIVE budget."""

    project_id: int
    project_name: Optional[str]
    projected_revenue: Decimal
    start_date: Optional[datetime]          # midnight UTC of the budget start
    duration_months: Decimal
    total_sites_per_month: int
    total_project_sites: int


def fetch_active_budgets(projects_db: Session) -> List[ActiveBudgetRow]:
    """Return one baseline row per project that has an ACTIVE budget.

    If a project somehow has multiple ACTIVE budgets (shouldn't, but
    schema doesn't enforce it), the newest by ``id`` wins — same rule
    the UI uses elsewhere.
    """
    # Window-style: pull all ACTIVE budgets ordered desc by id, then
    # take the first row per project_id in Python (cheaper than a
    # correlated subquery for the small ACTIVE set).
    rows = (
        projects_db.query(
            ProjectBudget.project_id,
            ProjectBudget.projected_revenue,
            ProjectBudget.start_date,
            ProjectBudget.duration_months,
            ProjectBudget.total_sites_per_month,
            ProjectBudget.total_project_sites,
            ProjectBudget.id,
        )
        .filter(ProjectBudget.status == BUDGET_STATUS_ACTIVE)
        .order_by(ProjectBudget.project_id, ProjectBudget.id.desc())
        .all()
    )
    name_map = _fetch_project_names(
        projects_db, {r.project_id for r in rows}
    )

    seen: set[int] = set()
    out: List[ActiveBudgetRow] = []
    for r in rows:
        if r.project_id in seen:
            continue
        seen.add(r.project_id)
        out.append(
            ActiveBudgetRow(
                project_id=r.project_id,
                project_name=name_map.get(r.project_id),
                projected_revenue=Decimal(str(r.projected_revenue or 0)),
                start_date=_to_utc_midnight(r.start_date),
                duration_months=Decimal(str(r.duration_months or 0)),
                total_sites_per_month=int(r.total_sites_per_month or 0),
                total_project_sites=int(r.total_project_sites or 0),
            )
        )
    return out


def _fetch_project_names(
    projects_db: Session, project_ids: Iterable[int]
) -> Dict[int, str]:
    """Batch-fetch ``project_id -> name`` for the projects we care about."""
    ids = list({pid for pid in project_ids if pid is not None})
    if not ids:
        return {}
    rows = (
        projects_db.query(Project.id, Project.name)
        .filter(Project.id.in_(ids))
        .all()
    )
    return {r.id: r.name for r in rows}


def fetch_actual_revenue_by_project(
    attendance_db: Session,
    project_ids: Iterable[int],
    start: datetime,
    end: datetime,
) -> Dict[int, Decimal]:
    """Return ``{project_id: SUM(amount)}`` for billable submissions in window.

    Window is ``[start, end)`` against ``WorkDoneSubmission.submitted_at``
    (the moment the income was claimed). Joins through ``WorkSite`` to
    resolve project ownership — both tables live in attendance DB so
    the join is single-DB.
    """
    ids = list({pid for pid in project_ids if pid is not None})
    if not ids:
        return {}
    rows = (
        attendance_db.query(
            WorkSite.project_id,
            func.coalesce(func.sum(WorkDoneSubmission.amount), 0).label("total"),
        )
        .join(WorkSite, WorkSite.id == WorkDoneSubmission.work_site_id)
        .filter(
            WorkSite.project_id.in_(ids),
            WorkDoneSubmission.status.in_(INCOME_SUBMISSION_STATUSES),
            WorkDoneSubmission.amount.isnot(None),
            WorkDoneSubmission.submitted_at.isnot(None),
            WorkDoneSubmission.submitted_at >= start,
            WorkDoneSubmission.submitted_at < end,
        )
        .group_by(WorkSite.project_id)
        .all()
    )
    return {r.project_id: Decimal(str(r.total or 0)) for r in rows}


def fetch_completed_sites_by_project(
    attendance_db: Session,
    project_ids: Iterable[int],
    start: datetime,
    end: datetime,
) -> Dict[int, int]:
    """Return ``{project_id: count}`` of derived-completed work-sites.

    Reuses the same "all assignments terminal AND >=1 COMPLETED" rollup
    as the Income-vs-Expense KPI so completion semantics stay
    consistent across the dashboard.
    """
    ids = list({pid for pid in project_ids if pid is not None})
    if not ids:
        return {}
    rollup = _completed_site_rollup_subquery(attendance_db)
    rows = (
        attendance_db.query(
            WorkSite.project_id,
            func.count(WorkSite.id).label("n"),
        )
        .join(rollup, rollup.c.work_site_id == WorkSite.id)
        .filter(
            WorkSite.project_id.in_(ids),
            rollup.c.anchor_at.isnot(None),
            rollup.c.anchor_at >= start,
            rollup.c.anchor_at < end,
        )
        .group_by(WorkSite.project_id)
        .all()
    )
    return {r.project_id: int(r.n or 0) for r in rows}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _to_utc_midnight(d):
    """Normalise a ``date`` / ``datetime`` to a tz-aware UTC midnight."""
    if d is None:
        return None
    if isinstance(d, datetime):
        if d.tzinfo is None:
            from datetime import timezone

            return d.replace(tzinfo=timezone.utc)
        return d
    # date
    from datetime import time, timezone

    return datetime.combine(d, time.min, tzinfo=timezone.utc)
