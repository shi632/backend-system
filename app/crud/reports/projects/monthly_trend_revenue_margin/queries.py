"""Database queries for the Monthly Trend (Revenue & Margin %) chart.

Three physical DBs participate (never ORM-joined):

* **projects DB** -- :class:`ProjectBudget` for the planned monthly
  slices (per-project ``projected_revenue`` and
  ``projected_total_cost`` spread over ``duration_months``).
* **attendance DB** -- :class:`WorkDoneSubmission` for actual revenue
  bucketed by ``decided_at`` month, joined to :class:`WorkSite` for
  project scoping.
* **reimbursement DB** -- :class:`VendorBillAssignment` /
  :class:`VendorBill` for actual cost; bucketed by
  ``vendor_bills.bill_date`` month and stitched cross-DB to
  ``work_sites.project_id`` for project scoping.

All actuals are scoped to the projects that have at least one active
budget so the trend lines up apples-to-apples with the planned bars.
Months are bucketed in Python rather than via ``date_trunc`` to keep
the queries dialect-agnostic and consistent with the rest of the
reports module.
"""

from datetime import date
from typing import Iterable

from sqlalchemy.orm import Session

from app.crud.work_done.constants import WorkDoneStatus
from app.models.budget import ProjectBudget
from app.models.model import (
    Project,
    VendorBill,
    VendorBillAssignment,
    VendorWorkAssignment,
    WorkDoneSubmission,
    WorkSite,
)


# ---------------------------------------------------------------------------
# projects DB
# ---------------------------------------------------------------------------


def get_active_budget_plan_slices(
    projects_db: Session,
) -> list[tuple[int, float, float, float, "date | None"]]:
    """Return ``[(project_id, projected_revenue, projected_total_cost,
    duration_months, effective_start_date), ...]`` -- one row per
    project, drawn from the latest active budget (highest ``version``,
    tie-broken by ``id``).

    ``effective_start_date`` is the budget's ``start_date`` when set,
    otherwise the date portion of ``created_at`` -- used as the
    timeline anchor so budgets without an explicit start still land on
    a real month. Returns ``None`` only when both columns are NULL
    (in practice never, since ``created_at`` is non-nullable).

    Projects without an active budget, or whose parent project row is
    inactive, are omitted. The caller spreads each row's ``revenue``
    and ``cost`` across the budget window in Python.
    """
    rows = (
        projects_db.query(
            ProjectBudget.project_id,
            ProjectBudget.projected_revenue,
            ProjectBudget.projected_total_cost,
            ProjectBudget.duration_months,
            ProjectBudget.start_date,
            ProjectBudget.created_at,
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

    out: list[tuple[int, float, float, float, "date | None"]] = []
    seen: set[int] = set()
    for (
        pid,
        revenue,
        total_cost,
        duration,
        start_date,
        created_at,
        _version,
        _id,
    ) in rows:
        pid_int = int(pid)
        if pid_int in seen:
            continue
        seen.add(pid_int)
        effective_start = start_date or (
            created_at.date() if created_at is not None else None
        )
        out.append(
            (
                pid_int,
                float(revenue or 0.0),
                float(total_cost or 0.0),
                float(duration or 0.0),
                effective_start,
            )
        )
    return out


# ---------------------------------------------------------------------------
# attendance DB
# ---------------------------------------------------------------------------


def get_actual_revenue_rows(
    attendance_db: Session,
    project_ids: Iterable[int],
    from_date: date,
    to_date: date,
) -> list[tuple[date, float]]:
    """Return ``[(decided_at, amount), ...]`` for approved work-done
    submissions in the window, scoped to ``project_ids``.

    The caller buckets each row into its month. ``decided_at`` is
    selected (not the submission's created date) so the row counts in
    the month when revenue was *recognised*.
    """
    ids = list(project_ids)
    if not ids:
        return []

    rows = (
        attendance_db.query(
            WorkDoneSubmission.decided_at,
            WorkDoneSubmission.amount,
        )
        .join(WorkSite, WorkSite.id == WorkDoneSubmission.work_site_id)
        .filter(
            WorkSite.project_id.in_(ids),
            WorkDoneSubmission.status == WorkDoneStatus.SUBMITTED,
            WorkDoneSubmission.decided_at >= from_date,
            WorkDoneSubmission.decided_at <= to_date,
        )
        .all()
    )
    return [(decided_at, float(amount or 0.0)) for decided_at, amount in rows]


def get_project_id_for_assignments(
    attendance_db: Session,
    assignment_ids: Iterable[int],
) -> dict[int, int]:
    """Return ``{vendor_work_assignment_id: project_id}``.

    Resolves the project linkage via
    ``vendor_work_assignments.work_site_id -> work_sites.project_id``.
    Duplicates the helper in ``pnl_by_project.queries`` -- kept local
    so this module's import surface stays self-contained.
    """
    ids = list(assignment_ids)
    if not ids:
        return {}

    rows = (
        attendance_db.query(
            VendorWorkAssignment.id,
            WorkSite.project_id,
        )
        .join(WorkSite, WorkSite.id == VendorWorkAssignment.work_site_id)
        .filter(VendorWorkAssignment.id.in_(ids))
        .all()
    )
    return {int(aid): int(pid) for aid, pid in rows}


# ---------------------------------------------------------------------------
# reimbursement DB
# ---------------------------------------------------------------------------


def get_billed_assignment_rows(
    reimbursement_db: Session,
    from_date: date,
    to_date: date,
) -> list[tuple[int, date, float]]:
    """Return ``[(vendor_work_assignment_id, bill_date, expected_amount), ...]``.

    One row per active ``vendor_bill_assignments`` line whose parent
    bill's ``bill_date`` falls inside the window. The caller links
    each ``vendor_work_assignment_id`` back to a project via the
    attendance DB before bucketing by month.
    """
    rows = (
        reimbursement_db.query(
            VendorBillAssignment.vendor_work_assignment_id,
            VendorBill.bill_date,
            VendorBillAssignment.expected_amount,
        )
        .join(VendorBill, VendorBill.id == VendorBillAssignment.vendor_bill_id)
        .filter(
            VendorBill.is_active == 1,
            VendorBill.bill_date >= from_date,
            VendorBill.bill_date <= to_date,
        )
        .all()
    )
    return [
        (int(aid), bill_date, float(amount or 0.0))
        for aid, bill_date, amount in rows
    ]
