"""Read queries powering the Expenses by Category report.

Three DBs are involved and never ORM-joined:

* Reimbursement DB → ``claims`` + ``claim_expense`` (date window,
  ``expense_type`` aggregation) and ``claim_sites`` (claim ↔ project
  link for the project filter).
* Employees DB    → ``job_details`` (department filter).
* Projects DB     → ``projects`` (project name / code substring match).
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.model import (
    ClaimExpense,
    ClaimSite,
    Claims,
    EmployeeJobDetail,
    Project,
)


def list_expense_lines(
    reimbursement_db: Session,
    from_date: Optional[date],
    to_date: Optional[date],
    allowed_employee_ids: Optional[Iterable[int]] = None,
    allowed_claim_ids: Optional[Iterable[int]] = None,
) -> list[tuple[int, int, str, float]]:
    """Return ``[(claim_id, employee_id, expense_type, amount), ...]``.

    Joins ``claim_expense`` → ``claims`` so the date filter on
    ``claims.claim_date`` applies. The optional ``allowed_*`` sets are
    applied as additional ``IN`` filters (used for the cross-DB
    department / project narrowing).
    """
    q = (
        reimbursement_db.query(
            ClaimExpense.claim_id,
            Claims.employee_id,
            ClaimExpense.expense_type,
            ClaimExpense.amount_of_expense,
        )
        .join(Claims, Claims.id == ClaimExpense.claim_id)
    )
    if from_date is not None:
        q = q.filter(Claims.claim_date >= from_date)
    if to_date is not None:
        q = q.filter(Claims.claim_date <= to_date)
    if allowed_employee_ids is not None:
        ids = list(allowed_employee_ids)
        if not ids:
            return []
        q = q.filter(Claims.employee_id.in_(ids))
    if allowed_claim_ids is not None:
        ids = list(allowed_claim_ids)
        if not ids:
            return []
        q = q.filter(ClaimExpense.claim_id.in_(ids))

    return [
        (int(r.claim_id), int(r.employee_id), r.expense_type or "Uncategorised",
         float(r.amount_of_expense or 0.0))
        for r in q.all()
    ]


def employee_ids_in_department(
    employees_db: Session, department: str
) -> list[int]:
    """Active employees whose job-detail department matches the substring."""
    needle = (department or "").strip()
    if not needle:
        return []
    pattern = f"%{needle}%"
    rows = (
        employees_db.query(EmployeeJobDetail.employee_id)
        .filter(
            EmployeeJobDetail.is_active == 1,
            EmployeeJobDetail.department.ilike(pattern),
        )
        .distinct()
        .all()
    )
    return [int(r.employee_id) for r in rows]


def project_ids_matching(projects_db: Session, project: str) -> list[int]:
    """Project IDs whose name matches the substring (digit-prefix shortcut)."""
    needle = (project or "").strip()
    if not needle:
        return []
    pattern = f"%{needle}%"
    rows = (
        projects_db.query(Project.id)
        .filter(or_(Project.project_name.ilike(pattern)))
        .all()
    )
    return [int(r.id) for r in rows]


def claim_ids_for_projects(
    reimbursement_db: Session, project_ids: Iterable[int]
) -> list[int]:
    """Distinct ``claim_id``s linked to the given projects via ``claim_sites``."""
    ids = list(project_ids)
    if not ids:
        return []
    rows = (
        reimbursement_db.query(ClaimSite.claim_id)
        .filter(ClaimSite.project_id.in_(ids))
        .distinct()
        .all()
    )
    return [int(r.claim_id) for r in rows]
