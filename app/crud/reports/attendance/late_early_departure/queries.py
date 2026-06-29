"""Read queries powering the Late / Early Departure report."""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import Date, String, Time, case, cast, func, or_
from sqlalchemy.orm import Session

from app.crud.reports.attendance.formulas import (
    EARLY_DEPARTURE_CUTOFF_IST,
    LATE_CUTOFF_IST,
    PRESENT_STATUSES,
)
from app.models.model import (
    AssignWork,
    Attendance,
    Employee,
    EmployeeJobDetail,
    Site,
    WorkSite,
)

_IST_TZ = "Asia/Kolkata"


def get_employee_directory(
    employees_db: Session,
    employee: Optional[str] = None,
) -> list[tuple[int, str, str]]:
    """Return ``[(employee_id, full_name, designation), ...]``.

    ``employee`` is matched against the employee id (exact prefix) or
    against the full name (case-insensitive substring).
    """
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
        )
        .outerjoin(
            EmployeeJobDetail,
            (EmployeeJobDetail.employee_id == Employee.employee_id)
            & (EmployeeJobDetail.is_active == 1),
        )
        .filter(Employee.is_active == 1)
    )

    if employee:
        needle = employee.strip()
        emp_id_str = cast(Employee.employee_id, String)
        q = q.filter(
            or_(
                full_name.ilike(f"%{needle}%"),
                emp_id_str.ilike(f"{needle}%"),
            )
        )

    return [
        (int(r.employee_id), r.full_name or "", r.designation or "")
        for r in q.all()
    ]


def aggregate_late_early_counts(
    attendance_db: Session,
    employee_ids: Iterable[int],
    from_date: date,
    to_date: date,
) -> dict[int, dict[str, int]]:
    """Return ``{employee_id: {present, late_days, early_departures}}``."""
    ids = list(employee_ids)
    if not ids:
        return {}

    row_ts = func.coalesce(Attendance.checkin_time, Attendance.created_at)
    ist_date = cast(func.timezone(_IST_TZ, row_ts), Date)
    ist_checkin_time = cast(
        func.timezone(_IST_TZ, Attendance.checkin_time), Time
    )
    ist_checkout_time = cast(
        func.timezone(_IST_TZ, Attendance.checkout_time), Time
    )

    is_present = Attendance.status.in_(PRESENT_STATUSES)
    present_case = case((is_present, 1), else_=0)
    late_case = case(
        (is_present & (ist_checkin_time > LATE_CUTOFF_IST), 1),
        else_=0,
    )
    early_case = case(
        (
            is_present
            & Attendance.checkout_time.isnot(None)
            & (ist_checkout_time < EARLY_DEPARTURE_CUTOFF_IST),
            1,
        ),
        else_=0,
    )

    rows = (
        attendance_db.query(
            Attendance.employee_id,
            func.sum(present_case).label("present"),
            func.sum(late_case).label("late_days"),
            func.sum(early_case).label("early_departures"),
        )
        .filter(
            Attendance.employee_id.in_(ids),
            ist_date >= from_date,
            ist_date <= to_date,
        )
        .group_by(Attendance.employee_id)
        .all()
    )

    return {
        int(r.employee_id): {
            "present": int(r.present or 0),
            "late_days": int(r.late_days or 0),
            "early_departures": int(r.early_departures or 0),
        }
        for r in rows
    }


def get_primary_site_name(
    attendance_db: Session,
    projects_db: Session,
    employee_ids: Iterable[int],
) -> dict[int, str]:
    """Return ``{employee_id: site_name}`` for the most recent assignment.

    Cross-DB walk: pull (employee_id → site_id) from attendance DB, then
    look up the names in projects DB. Returns ``""`` when the employee
    has no active assignment.
    """
    ids = list(employee_ids)
    if not ids:
        return {}

    # Take the most recent assignment per employee (max(updated_at)).
    sub = (
        attendance_db.query(
            AssignWork.employee_id,
            func.max(AssignWork.updated_at).label("latest"),
        )
        .filter(AssignWork.employee_id.in_(ids))
        .group_by(AssignWork.employee_id)
        .subquery()
    )

    rows = (
        attendance_db.query(
            AssignWork.employee_id,
            WorkSite.site_id,
        )
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .join(
            sub,
            (sub.c.employee_id == AssignWork.employee_id)
            & (sub.c.latest == AssignWork.updated_at),
        )
        .all()
    )

    # Deduplicate by employee — multiple rows per "latest" timestamp
    # are unlikely but we keep the first deterministically.
    emp_to_site_id: dict[int, int] = {}
    for r in rows:
        emp_to_site_id.setdefault(int(r.employee_id), int(r.site_id))

    site_ids = list(set(emp_to_site_id.values()))
    if not site_ids:
        return {eid: "" for eid in ids}

    site_rows = (
        projects_db.query(Site.id, Site.name)
        .filter(Site.id.in_(site_ids))
        .all()
    )
    id_to_name = {int(r.id): (r.name or "") for r in site_rows}

    return {
        eid: id_to_name.get(emp_to_site_id.get(eid, -1), "")
        for eid in ids
    }


def filter_employee_ids_by_site(
    attendance_db: Session,
    projects_db: Session,
    employee_ids: Iterable[int],
    site_needle: str,
) -> set[int]:
    """Restrict ``employee_ids`` to those assigned to a matching site."""
    ids = list(employee_ids)
    if not ids:
        return set()
    pattern = f"%{site_needle.strip()}%"
    site_id_rows = (
        projects_db.query(Site.id)
        .filter(
            Site.is_active == 1,
            or_(Site.site_id.ilike(pattern), Site.name.ilike(pattern)),
        )
        .all()
    )
    site_pks = [int(r.id) for r in site_id_rows]
    if not site_pks:
        return set()

    rows = (
        attendance_db.query(AssignWork.employee_id)
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .filter(
            AssignWork.employee_id.in_(ids),
            WorkSite.site_id.in_(site_pks),
        )
        .distinct()
        .all()
    )
    return {int(r.employee_id) for r in rows}
