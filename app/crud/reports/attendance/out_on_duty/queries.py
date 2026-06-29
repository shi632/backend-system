"""Read queries powering the Out-on-Duty report."""

from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.model import Employee, EmployeeJobDetail, OutStationAttendanceLogs


def list_ood_logs(
    attendance_db: Session,
    from_date: date,
    to_date: date,
    *,
    purpose: Optional[str] = None,
    location: Optional[str] = None,
) -> list[tuple[int, date, date, Optional[str], Optional[str]]]:
    """Return ``[(employee_id, from_date, to_date, location, remarks), ...]``.

    Returns every log whose ``[from_date, to_date]`` overlaps the report
    window. ``purpose`` is a substring filter on ``remarks``;
    ``location`` is a substring filter on ``location``.
    """
    q = attendance_db.query(
        OutStationAttendanceLogs.employee_id,
        OutStationAttendanceLogs.from_date,
        OutStationAttendanceLogs.to_date,
        OutStationAttendanceLogs.location,
        OutStationAttendanceLogs.remarks,
    ).filter(
        OutStationAttendanceLogs.from_date <= to_date,
        OutStationAttendanceLogs.to_date >= from_date,
    )

    if purpose:
        q = q.filter(
            OutStationAttendanceLogs.remarks.ilike(f"%{purpose.strip()}%")
        )
    if location:
        q = q.filter(
            OutStationAttendanceLogs.location.ilike(f"%{location.strip()}%")
        )

    return [
        (
            int(r.employee_id),
            r.from_date,
            r.to_date,
            r.location,
            r.remarks,
        )
        for r in q.all()
    ]


def get_employee_meta(
    employees_db: Session,
    employee_ids: list[int],
) -> dict[int, tuple[str, str]]:
    """Return ``{employee_id: (full_name, designation)}`` for active rows."""
    from sqlalchemy import func

    if not employee_ids:
        return {}

    full_name = func.trim(
        func.concat(
            Employee.first_name,
            " ",
            func.coalesce(Employee.last_name, ""),
        )
    )

    rows = (
        employees_db.query(
            Employee.employee_id,
            full_name.label("full_name"),
            EmployeeJobDetail.designation,
        )
        .outerjoin(
            EmployeeJobDetail,
            (EmployeeJobDetail.employee_id == Employee.employee_id)
            & (EmployeeJobDetail.is_active == 1),
        )
        .filter(
            Employee.is_active == 1,
            Employee.employee_id.in_(employee_ids),
        )
        .all()
    )

    return {
        int(r.employee_id): (r.full_name or "", r.designation or "")
        for r in rows
    }
