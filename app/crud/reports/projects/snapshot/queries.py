"""Database queries for the per-project EVM snapshot.

Three physical databases participate (and are never ORM-joined; see
``docs/cross_db_manual_join_pattern.md``):

* **projects DB** — :class:`Project`, :class:`Client`,
  :class:`ProjectBudget` (BAC + plan window).
* **attendance DB** — :class:`WorkSite` for physical progress
  (completed / total worksites) per project.
* **reimbursement DB** — :class:`VendorBill` +
  :class:`VendorBillAssignment` for actual cost (AC). Composed with
  the attendance-DB ``vendor_work_assignments → work_sites`` linkage
  to allocate each bill to its project.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import Integer, func, or_
from sqlalchemy.orm import Query, Session

from app.models.budget import ProjectBudget
from app.models.model import (
    Client,
    Project,
    VendorBill,
    VendorBillAssignment,
    VendorWorkAssignment,
    WorkSite,
)


def build_project_query(
    projects_db: Session,
    project: Optional[str] = None,
) -> Query:
    """Active projects joined to :class:`Client`.

    ``project`` matches either ``projects.name`` or the synthetic
    ``PRJ-{id}`` code (case-insensitive substring).
    """
    q = (
        projects_db.query(Project, Client)
        .outerjoin(Client, Client.id == Project.client_id)
        .filter(Project.is_active == 1)
    )
    if project:
        needle = project.strip()
        # Synthetic project code is ``PRJ-{id}``; if the needle looks
        # like that, extract the id and OR it into the filter.
        id_filter = None
        if needle.lower().startswith("prj-"):
            tail = needle[4:]
            if tail.isdigit():
                id_filter = Project.id == int(tail)
        elif needle.isdigit():
            id_filter = Project.id == int(needle)

        pattern = f"%{needle}%"
        clauses = [Project.name.ilike(pattern)]
        if id_filter is not None:
            clauses.append(id_filter)
        q = q.filter(or_(*clauses))
    return q


def get_bac_map(
    projects_db: Session,
    project_ids: Iterable[int],
) -> dict[int, tuple[float, Optional[date], float]]:
    """Return ``{project_id: (bac, start_date, duration_months)}``.

    For each project the latest active budget revision (highest
    ``version``) is selected; ``BAC`` is its ``projected_total_cost``
    snapshot. Projects with no active budget row are omitted from the
    map — the caller treats them as ``BAC = 0`` and surfaces them with
    zeroed indices.
    """
    ids = list(project_ids)
    if not ids:
        return {}

    # Latest version per project.
    latest_version_subq = (
        projects_db.query(
            ProjectBudget.project_id,
            func.max(ProjectBudget.version).label("max_version"),
        )
        .filter(
            ProjectBudget.is_active == 1,
            ProjectBudget.project_id.in_(ids),
        )
        .group_by(ProjectBudget.project_id)
        .subquery()
    )

    rows = (
        projects_db.query(
            ProjectBudget.project_id,
            ProjectBudget.projected_total_cost,
            ProjectBudget.start_date,
            ProjectBudget.duration_months,
        )
        .join(
            latest_version_subq,
            (latest_version_subq.c.project_id == ProjectBudget.project_id)
            & (latest_version_subq.c.max_version == ProjectBudget.version),
        )
        .filter(ProjectBudget.is_active == 1)
        .all()
    )

    out: dict[int, tuple[float, Optional[date], float]] = {}
    for project_id, total_cost, start_date, duration_months in rows:
        out[int(project_id)] = (
            float(total_cost or 0.0),
            start_date,
            float(duration_months or 0.0),
        )
    return out


def get_worksite_progress_map(
    attendance_db: Session,
    project_ids: Iterable[int],
    as_of: date,
) -> dict[int, tuple[int, int]]:
    """Return ``{project_id: (completed_count, total_count)}`` as of ``as_of``.

    A worksite counts as ``completed`` when ``completed_at`` is not
    NULL and falls on or before ``as_of``. ``total_count`` is every
    worksite whose ``created_at`` is on or before ``as_of`` (i.e. it
    existed in the plan as of the snapshot date).
    """
    ids = list(project_ids)
    if not ids:
        return {}

    rows = (
        attendance_db.query(
            WorkSite.project_id,
            func.count(WorkSite.id),
            func.sum(
                func.cast(
                    (WorkSite.completed_at.isnot(None))
                    & (func.date(WorkSite.completed_at) <= as_of),
                    type_=Integer,
                )
            ),
        )
        .filter(
            WorkSite.project_id.in_(ids),
            func.date(WorkSite.created_at) <= as_of,
        )
        .group_by(WorkSite.project_id)
        .all()
    )

    out: dict[int, tuple[int, int]] = {}
    for project_id, total, completed in rows:
        out[int(project_id)] = (int(completed or 0), int(total or 0))
    return out


def get_actual_cost_map(
    reimbursement_db: Session,
    attendance_db: Session,
    project_ids: Iterable[int],
    as_of: date,
) -> dict[int, float]:
    """Return ``{project_id: ac}`` summed up to ``as_of``.

    AC is sourced from service-type vendor bills allocated to a
    project via ``vendor_bill_assignments → vendor_work_assignments
    → work_sites.project_id``. Bills with ``bill_date > as_of`` are
    excluded so the figure is a true as-of snapshot.
    """
    ids_set = {int(pid) for pid in project_ids}
    if not ids_set:
        return {}

    # 1. Pull assignment-level amounts from reimbursement DB.
    bill_rows = (
        reimbursement_db.query(
            VendorBillAssignment.vendor_work_assignment_id,
            VendorBillAssignment.expected_amount,
        )
        .join(VendorBill, VendorBill.id == VendorBillAssignment.vendor_bill_id)
        .filter(
            VendorBill.is_active == 1,
            VendorBill.bill_date <= as_of,
        )
        .all()
    )
    if not bill_rows:
        return {}

    assignment_amounts: dict[int, float] = {}
    for assignment_id, amount in bill_rows:
        assignment_amounts[int(assignment_id)] = (
            assignment_amounts.get(int(assignment_id), 0.0)
            + float(amount or 0.0)
        )

    # 2. Resolve assignment → project via attendance DB.
    assignment_ids = list(assignment_amounts.keys())
    proj_rows = (
        attendance_db.query(
            VendorWorkAssignment.id,
            WorkSite.project_id,
        )
        .join(WorkSite, WorkSite.id == VendorWorkAssignment.work_site_id)
        .filter(VendorWorkAssignment.id.in_(assignment_ids))
        .all()
    )

    out: dict[int, float] = {}
    for assignment_id, project_id in proj_rows:
        pid = int(project_id)
        if pid not in ids_set:
            continue
        out[pid] = out.get(pid, 0.0) + assignment_amounts.get(
            int(assignment_id), 0.0
        )
    return out
