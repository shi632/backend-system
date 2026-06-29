"""Read queries powering the Expense Reports by Employee report."""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import ClaimExpense, Claims, Employee, EmployeeJobDetail


def list_claim_totals(
    reimbursement_db: Session,
    from_date: Optional[date],
    to_date: Optional[date],
) -> list[tuple[int, int, str, float]]:
    """Return ``[(claim_id, employee_id, status, total_amount), ...]``.

    ``total_amount`` is the sum of ``claim_expense.amount_of_expense``
    rows attached to the claim. ``from_date`` / ``to_date`` are
    inclusive bounds on ``claims.claim_date``.
    """
    q = (
        reimbursement_db.query(
            Claims.id.label("claim_id"),
            Claims.employee_id.label("employee_id"),
            Claims.status.label("status"),
            func.coalesce(func.sum(ClaimExpense.amount_of_expense), 0.0).label("total"),
        )
        .outerjoin(ClaimExpense, ClaimExpense.claim_id == Claims.id)
    )
    if from_date is not None:
        q = q.filter(Claims.claim_date >= from_date)
    if to_date is not None:
        q = q.filter(Claims.claim_date <= to_date)
    q = q.group_by(Claims.id, Claims.employee_id, Claims.status)

    return [
        (int(r.claim_id), int(r.employee_id), r.status or "", float(r.total or 0.0))
        for r in q.all()
    ]


def get_employee_meta(
    employees_db: Session,
    employee_ids: Iterable[int],
    department: Optional[str] = None,
) -> dict[int, tuple[str, str, str]]:
    """Return ``{employee_id: (name, designation, department)}``.

    Joins ``employees`` → active ``job_details``. Optional
    ``department`` substring filters the result set; employees with no
    active job-detail row are returned with empty designation /
    department strings so they still appear on the dashboard.
    """
    ids = list(employee_ids)
    if not ids:
        return {}

    rows = (
        employees_db.query(
            Employee.employee_id,
            Employee.first_name,
            Employee.middle_name,
            Employee.last_name,
            EmployeeJobDetail.designation,
            EmployeeJobDetail.department,
        )
        .outerjoin(
            EmployeeJobDetail,
            (EmployeeJobDetail.employee_id == Employee.employee_id)
            & (EmployeeJobDetail.is_active == 1),
        )
        .filter(
            Employee.is_active == 1,
            Employee.employee_id.in_(ids),
        )
        .all()
    )

    out: dict[int, tuple[str, str, str]] = {}
    needle = (department or "").strip().lower()
    for r in rows:
        dept = (r.department or "")
        if needle and needle not in dept.lower():
            continue
        full_name = " ".join(
            part for part in (r.first_name, r.middle_name, r.last_name) if part
        ).strip()
        out[int(r.employee_id)] = (
            full_name,
            r.designation or "",
            dept,
        )
    return out
