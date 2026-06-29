"""Database queries for the Project Comparison snapshot.

Two physical DBs participate (never ORM-joined):

* **projects DB** -- :class:`ProjectBudget` for the planned figures and
  the project-status breakdown (DRAFT / SUBMITTED / APPROVED).
* **attendance DB** -- :class:`WorkSite` for site counts (planned scope
  is on the budget, but executed scope lives here).

Revenue and cost aggregates are pulled from helpers in the
``pnl_by_project`` sibling module so both reports stay consistent.
"""

from typing import Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.budget.constants import BudgetStatus
from app.models.budget import ProjectBudget
from app.models.model import Project, WorkSite


# ---------------------------------------------------------------------------
# projects DB
# ---------------------------------------------------------------------------


def get_latest_budget_status_by_project(
    projects_db: Session,
) -> dict[int, int]:
    """Return ``{project_id: latest_budget_status_code}``.

    Considers active budgets only (``project_budgets.is_active = 1``)
    and the parent project must also be active (``projects.is_active = 1``).
    The "latest" version per project is the highest ``version`` (ties
    broken by ``id``).
    """
    rows = (
        projects_db.query(
            ProjectBudget.project_id,
            ProjectBudget.status,
            ProjectBudget.version,
            ProjectBudget.id,
        )
        .join(Project, Project.id == ProjectBudget.project_id)
        .filter(
            ProjectBudget.is_active == 1,
            Project.is_active == 1,
        )
        .order_by(
            ProjectBudget.project_id.asc(),
            ProjectBudget.version.desc(),
            ProjectBudget.id.desc(),
        )
        .all()
    )

    latest: dict[int, int] = {}
    for project_id, status, _version, _id in rows:
        if project_id in latest:
            continue
        latest[int(project_id)] = int(status)
    return latest


def get_latest_budget_totals_by_project(
    projects_db: Session,
) -> dict[int, tuple[float, float, int]]:
    """Return ``{project_id: (planned_revenue, planned_cost, planned_sites)}``.

    Reads the latest active budget per project. The budget snapshot
    columns (``projected_revenue`` / ``projected_total_cost`` /
    ``total_project_sites``) are pre-aggregated by
    ``recompute_budget_snapshot``, so no child-table fan-out is needed.
    """
    rows = (
        projects_db.query(
            ProjectBudget.project_id,
            ProjectBudget.projected_revenue,
            ProjectBudget.projected_total_cost,
            ProjectBudget.total_project_sites,
            ProjectBudget.version,
            ProjectBudget.id,
        )
        .join(Project, Project.id == ProjectBudget.project_id)
        .filter(
            ProjectBudget.is_active == 1,
            Project.is_active == 1,
        )
        .order_by(
            ProjectBudget.project_id.asc(),
            ProjectBudget.version.desc(),
            ProjectBudget.id.desc(),
        )
        .all()
    )

    latest: dict[int, tuple[float, float, int]] = {}
    for project_id, revenue, cost, sites, _version, _id in rows:
        pid = int(project_id)
        if pid in latest:
            continue
        latest[pid] = (
            float(revenue or 0.0),
            float(cost or 0.0),
            int(sites or 0),
        )
    return latest


# ---------------------------------------------------------------------------
# attendance DB
# ---------------------------------------------------------------------------


def get_site_counts_by_project(
    attendance_db: Session,
    project_ids: Iterable[int],
) -> dict[int, tuple[int, int]]:
    """Return ``{project_id: (actual_sites, completed_sites)}``.

    ``actual_sites`` is the total ``work_sites`` rows created for the
    project. ``completed_sites`` counts those with ``completed_at`` set.
    Projects without any ``work_sites`` row are not included in the
    result -- the caller should default missing keys to ``(0, 0)``.
    """
    ids = list(project_ids)
    if not ids:
        return {}

    rows = (
        attendance_db.query(
            WorkSite.project_id,
            func.count(WorkSite.id),
            func.count(WorkSite.completed_at),
        )
        .filter(WorkSite.project_id.in_(ids))
        .group_by(WorkSite.project_id)
        .all()
    )

    return {int(pid): (int(total or 0), int(done or 0)) for pid, total, done in rows}


# ---------------------------------------------------------------------------
# Status grouping helpers
# ---------------------------------------------------------------------------


# APPROVED rolls L1_APPROVED in with APPROVED so the snapshot card matches
# how the budget UI lumps both as "approved" tiles.
APPROVED_STATUSES: frozenset[int] = frozenset(
    {BudgetStatus.APPROVED, BudgetStatus.L1_APPROVED}
)
SUBMITTED_STATUSES: frozenset[int] = frozenset({BudgetStatus.SUBMITTED})
DRAFT_STATUSES: frozenset[int] = frozenset({BudgetStatus.DRAFT})
