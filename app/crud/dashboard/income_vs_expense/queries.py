"""Income + completion queries for the Income vs Expense KPI.

Each function does one focused read and returns a plain ``dict`` /
``list`` of primitives so the orchestrator in :mod:`.service` can stay
DB-agnostic and easy to unit-test.

Only the **attendance** DB is touched here:

* Derived-completed work-sites (rolled up from ``work_assignments``).
* Billable income amounts from ``work_done_submissions``.

Actual expense reads (material / vendor / misc / manpower) live in
the :mod:`.expense` subpackage so each cost category has its own
single-responsibility module.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Iterable, List, NamedTuple

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.crud.work.helpers import STATUSES as WORK_SITE_STATUSES
from app.models.model import AssignWork, WorkDoneSubmission, WorkSite


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Completion is derived from work_assignments because WorkSite.status /
# .started_at / .completed_at are not maintained by the write paths.
# A site is considered "completed" when every assignment under it is in a
# terminal status AND at least one is COMPLETED — mirrors the python-side
# rule in app.crud.work.helpers.calculate_site_status_from_assignments.
_COMPLETED_ASSIGN_STATUS = WORK_SITE_STATUSES["COMPLETED"]      # 5
_TERMINAL_ASSIGN_STATUSES = (
    WORK_SITE_STATUSES["COMPLETED"],                            # 5
    WORK_SITE_STATUSES["REASSIGNED"],                           # 8
    WORK_SITE_STATUSES["CANCELLED"],                            # 9
)

# WorkDoneSubmission.status codes that count as billable income.
# Per the model: 0=DRAFT, 1=SUBMITTED, 2=APPROVED, 3=REJECTED, 4=CANCELLED.
# Both SUBMITTED and APPROVED carry a real claimed amount; REJECTED /
# CANCELLED do not. Drafts are excluded so unsubmitted figures don't
# inflate income.
_INCOME_SUBMISSION_STATUSES = (1, 2)


class CompletedWorkSiteRow(NamedTuple):
    """Lightweight projection of a derived-completed work-site.

    ``anchor_at`` is the moment the site is considered complete
    (MAX of its assignments' ``completed_at``) and is the bucketing key.
    ``site_id`` carries the projects.sites.id, required by the
    material-cost calculator to join into ``inventory_item_movements``.
    """

    id: int
    project_id: int
    site_id: int
    anchor_at: datetime


# ---------------------------------------------------------------------------
# Attendance DB queries
# ---------------------------------------------------------------------------


def _completed_site_rollup_subquery(attendance_db: Session):
    """Per-work-site rollup over ``work_assignments`` exposing completion.

    Yields rows with columns ``work_site_id`` and ``anchor_at`` for every
    site whose assignments satisfy the "all terminal AND at least one
    completed" rule. ``anchor_at`` = ``MAX(completed_at)`` among the
    COMPLETED assignments.
    """
    completed_at_when_completed = case(
        (AssignWork.status == _COMPLETED_ASSIGN_STATUS, AssignWork.completed_at),
        else_=None,
    )
    return (
        attendance_db.query(
            AssignWork.work_site_id.label("work_site_id"),
            func.max(completed_at_when_completed).label("anchor_at"),
        )
        .group_by(AssignWork.work_site_id)
        .having(func.bool_or(AssignWork.status == _COMPLETED_ASSIGN_STATUS))
        .having(func.bool_and(AssignWork.status.in_(_TERMINAL_ASSIGN_STATUSES)))
        .subquery()
    )


def fetch_completed_work_sites(
    attendance_db: Session,
    start: datetime,
    end: datetime,
) -> List[CompletedWorkSiteRow]:
    """Return derived-completed work-sites with anchor in ``[start, end)``."""
    rollup = _completed_site_rollup_subquery(attendance_db)
    rows = (
        attendance_db.query(
            WorkSite.id,
            WorkSite.project_id,
            WorkSite.site_id,
            rollup.c.anchor_at,
        )
        .join(rollup, rollup.c.work_site_id == WorkSite.id)
        .filter(
            rollup.c.anchor_at.isnot(None),
            rollup.c.anchor_at >= start,
            rollup.c.anchor_at < end,
        )
        .all()
    )
    return [
        CompletedWorkSiteRow(
            id=r.id,
            project_id=r.project_id,
            site_id=r.site_id,
            anchor_at=r.anchor_at,
        )
        for r in rows
    ]


def fetch_income_by_work_site(
    attendance_db: Session,
    work_site_ids: Iterable[int],
) -> dict[int, Decimal]:
    """Return ``{work_site_id: sum(amount)}`` for billable submissions."""
    ids = list(work_site_ids)
    if not ids:
        return {}
    rows = (
        attendance_db.query(
            WorkDoneSubmission.work_site_id,
            func.coalesce(func.sum(WorkDoneSubmission.amount), 0).label("total"),
        )
        .filter(
            WorkDoneSubmission.work_site_id.in_(ids),
            WorkDoneSubmission.status.in_(_INCOME_SUBMISSION_STATUSES),
            WorkDoneSubmission.amount.isnot(None),
        )
        .group_by(WorkDoneSubmission.work_site_id)
        .all()
    )
    return {r.work_site_id: Decimal(str(r.total or 0)) for r in rows}
