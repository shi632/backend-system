"""Read queries powering the Workforce Cost by Project report."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import Date, cast, func, or_
from sqlalchemy.orm import Session

from app.models.model import (
    AssignWork,
    Attendance,
    Employee,
    EmployeeJobDetail,
    EmployeeSalary,
    Project,
    WorkSite,
)
from app.utils.encryption import get_encryption_service

_IST_TZ = "Asia/Kolkata"


def list_projects(
    projects_db: Session,
    project: Optional[str] = None,
) -> list[tuple[int, str]]:
    """Return ``[(project.id, project.name), ...]``.

    ``project`` is a case-insensitive substring on the project name
    or on the synthetic project code (``f"PRJ-{id}"``).
    """
    q = projects_db.query(Project.id, Project.name).filter(Project.is_active == 1)
    if project:
        needle = project.strip()
        # Allow matches against the synthetic "PRJ-<id>" code by
        # pulling the numeric tail and OR-ing it with the name match.
        digits = "".join(c for c in needle if c.isdigit())
        clauses = [Project.name.ilike(f"%{needle}%")]
        if digits:
            try:
                clauses.append(Project.id == int(digits))
            except ValueError:
                pass
        q = q.filter(or_(*clauses))
    return [(int(r.id), r.name) for r in q.order_by(Project.name.asc()).all()]


def list_attendance_for_projects(
    attendance_db: Session,
    project_ids: Iterable[int],
    from_date: date,
    to_date: date,
) -> list[tuple[int, int, Optional[datetime], Optional[datetime]]]:
    """Return ``[(project_id, employee_id, checkin, checkout), ...]``.

    Joins ``Attendance`` to ``WorkSite`` via ``AssignWork`` (all in the
    attendance DB) so we can attribute each shift to a project. Rows
    without a check-in are excluded — they don't contribute hours.
    """
    ids = list(project_ids)
    if not ids:
        return []

    row_ts = func.coalesce(Attendance.checkin_time, Attendance.created_at)
    ist_date = cast(func.timezone(_IST_TZ, row_ts), Date)

    rows = (
        attendance_db.query(
            WorkSite.project_id.label("project_id"),
            Attendance.id.label("attendance_id"),
            Attendance.employee_id.label("employee_id"),
            Attendance.checkin_time,
            Attendance.checkout_time,
        )
        .join(AssignWork, AssignWork.employee_id == Attendance.employee_id)
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .filter(
            WorkSite.project_id.in_(ids),
            Attendance.checkin_time.isnot(None),
            ist_date >= from_date,
            ist_date <= to_date,
        )
        .distinct()
        .all()
    )

    return [
        (int(r.project_id), int(r.employee_id), r.checkin_time, r.checkout_time)
        for r in rows
    ]


def get_employee_meta(
    employees_db: Session,
    employee_ids: Iterable[int],
    department: Optional[str] = None,
) -> dict[int, tuple[str, str, str]]:
    """Return ``{employee_id: (full_name, designation, department)}``.

    Applies ``department`` substring filter (when supplied) at the SQL
    layer so the caller can narrow the page slice before doing the
    expensive salary decryption.
    """
    ids = list(employee_ids)
    if not ids:
        return {}

    full_name = func.trim(
        func.concat(
            Employee.first_name,
            " ",
            func.coalesce(Employee.last_name, ""),
        )
    )

    q = (
        employees_db.query(
            Employee.employee_id,
            full_name.label("full_name"),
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
    )

    if department:
        q = q.filter(
            EmployeeJobDetail.department.ilike(f"%{department.strip()}%")
        )

    return {
        int(r.employee_id): (
            r.full_name or "",
            r.designation or "",
            r.department or "",
        )
        for r in q.all()
    }


def get_monthly_ctc_map(
    salary_db: Session,
    employee_ids: Iterable[int],
) -> dict[int, Decimal]:
    """Decrypt the latest active ``ctc_monthly_enc`` per employee.

    Failures (missing record / decrypt errors) are silently treated as
    zero — one bad row never blanks the rest of the report.
    """
    ids = list({e for e in employee_ids if e is not None})
    if not ids:
        return {}

    rows = (
        salary_db.query(EmployeeSalary)
        .filter(
            EmployeeSalary.employee_id.in_(ids),
            EmployeeSalary.is_active == 1,
        )
        .all()
    )

    latest: dict[int, EmployeeSalary] = {}
    for r in rows:
        existing = latest.get(int(r.employee_id))
        if existing is None or r.effective_from > existing.effective_from:
            latest[int(r.employee_id)] = r

    if not latest:
        return {}

    enc = get_encryption_service()
    out: dict[int, Decimal] = {}
    for emp_id, rec in latest.items():
        try:
            dek = enc.unwrap_dek(rec.dek_wrapped)
            plaintext = enc.decrypt_field(rec.ctc_monthly_enc, dek)
            out[emp_id] = Decimal(str(plaintext))
        except Exception:
            out[emp_id] = Decimal("0")
    return out
