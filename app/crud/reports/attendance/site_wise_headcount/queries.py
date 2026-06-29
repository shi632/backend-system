"""Read queries powering the Site-wise Headcount report."""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import Date, cast, func, or_
from sqlalchemy.orm import Session

from app.crud.reports.attendance.formulas import PRESENT_STATUSES
from app.models.model import (
    AssignWork,
    Attendance,
    Circle,
    Site,
    WorkSite,
)

_IST_TZ = "Asia/Kolkata"


def list_sites(
    projects_db: Session,
    site: Optional[str] = None,
    circle: Optional[str] = None,
) -> list[tuple[int, str, str, Optional[int], Optional[str], Optional[str]]]:
    """Return ``[(site.id, site_id, name, circle_id, circle_code, circle_name), ...]``.

    Filters:
      * ``site``   — substring on ``site_id`` or ``name``
      * ``circle`` — substring on circle ``code`` or ``name``
    """
    q = (
        projects_db.query(
            Site.id,
            Site.site_id,
            Site.name,
            Site.circle_id,
            Circle.code,
            Circle.name.label("circle_name"),
        )
        .outerjoin(Circle, Circle.id == Site.circle_id)
        .filter(Site.is_active == 1)
    )

    if site:
        pattern = f"%{site.strip()}%"
        q = q.filter(or_(Site.site_id.ilike(pattern), Site.name.ilike(pattern)))
    if circle:
        pattern = f"%{circle.strip()}%"
        q = q.filter(or_(Circle.code.ilike(pattern), Circle.name.ilike(pattern)))

    return [
        (
            int(r.id),
            r.site_id,
            r.name,
            int(r.circle_id) if r.circle_id is not None else None,
            r.code,
            r.circle_name,
        )
        for r in q.order_by(Site.name.asc()).all()
    ]


def get_present_employees_per_site(
    attendance_db: Session,
    site_ids: Iterable[int],
    snapshot: date,
) -> dict[int, set[int]]:
    """``{site_id: {employee_id, ...}}`` for employees PRESENT on ``snapshot``.

    Linkage path (attendance DB only): ``Attendance`` (by employee +
    IST date) → ``AssignWork`` (employee assignments active on that
    date) → ``WorkSite`` (gives ``site_id``). An employee with two
    active assignments at two sites counts once per site, matching
    the "headcount at site" semantics expected on the dashboard.
    """
    ids = list(site_ids)
    if not ids:
        return {}

    row_ts = func.coalesce(Attendance.checkin_time, Attendance.created_at)
    ist_date = cast(func.timezone(_IST_TZ, row_ts), Date)

    rows = (
        attendance_db.query(
            WorkSite.site_id.label("site_id"),
            Attendance.employee_id.label("employee_id"),
        )
        .select_from(Attendance)
        .join(AssignWork, AssignWork.employee_id == Attendance.employee_id)
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .filter(
            WorkSite.site_id.in_(ids),
            Attendance.status.in_(PRESENT_STATUSES),
            ist_date == snapshot,
        )
        .distinct()
        .all()
    )

    out: dict[int, set[int]] = {sid: set() for sid in ids}
    for r in rows:
        out.setdefault(int(r.site_id), set()).add(int(r.employee_id))
    return out


def get_designations(
    employees_db: Session,
    employee_ids: Iterable[int],
) -> dict[int, str]:
    """Return ``{employee_id: designation}`` for active job-detail rows."""
    from app.models.model import Employee, EmployeeJobDetail

    ids = list(employee_ids)
    if not ids:
        return {}

    rows = (
        employees_db.query(
            Employee.employee_id,
            EmployeeJobDetail.designation,
        )
        .join(
            EmployeeJobDetail,
            EmployeeJobDetail.employee_id == Employee.employee_id,
        )
        .filter(
            Employee.is_active == 1,
            EmployeeJobDetail.is_active == 1,
            Employee.employee_id.in_(ids),
        )
        .all()
    )

    return {int(r.employee_id): (r.designation or "") for r in rows}
