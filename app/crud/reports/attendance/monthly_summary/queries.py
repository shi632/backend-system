"""Read queries powering the Monthly Attendance Summary report.

Three DBs are touched (employees / attendance / projects). Each helper
runs against exactly one DB and returns plain primitives — the
service layer merges them in Python, following the cross-DB pattern
documented in :doc:`cross_db_manual_join_pattern`.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import Date, Time, case, cast, func, or_
from sqlalchemy.orm import Session

from app.crud.reports.attendance.formulas import (
    ABSENT_STATUSES,
    LATE_CUTOFF_IST,
    LEAVE_STATUSES,
    OOD_STATUSES,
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

# Postgres timezone literal for IST conversion in SQL — kept here so
# every attendance query uses the same wall-clock semantics.
_IST_TZ = "Asia/Kolkata"


# ---------------------------------------------------------------------------
# employees DB — directory of active employees with job details
# ---------------------------------------------------------------------------


def get_employee_directory(
    employees_db: Session,
    designation: Optional[str] = None,
    department: Optional[str] = None,
) -> list[tuple[int, str, str, str]]:
    """Return ``[(employee_id, full_name, designation, department), ...]``.

    Only active job-detail rows are considered (one active record per
    employee). ``designation`` / ``department`` are case-insensitive
    substring filters.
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
            EmployeeJobDetail.department,
        )
        .join(
            EmployeeJobDetail,
            EmployeeJobDetail.employee_id == Employee.employee_id,
        )
        .filter(
            Employee.is_active == 1,
            EmployeeJobDetail.is_active == 1,
        )
    )

    if designation:
        q = q.filter(
            EmployeeJobDetail.designation.ilike(f"%{designation}%")
        )
    if department:
        q = q.filter(
            EmployeeJobDetail.department.ilike(f"%{department}%")
        )

    return [
        (int(row.employee_id), row.full_name, row.designation, row.department)
        for row in q.all()
    ]


# ---------------------------------------------------------------------------
# projects + attendance DBs — site → employee_ids
# ---------------------------------------------------------------------------


def get_site_ids_matching(projects_db: Session, needle: str) -> list[int]:
    """Return ``sites.id`` values whose code or name matches ``needle``."""
    pattern = f"%{needle.strip()}%"
    rows = (
        projects_db.query(Site.id)
        .filter(
            Site.is_active == 1,
            or_(Site.site_id.ilike(pattern), Site.name.ilike(pattern)),
        )
        .all()
    )
    return [int(r.id) for r in rows]


def get_employee_ids_for_sites(
    attendance_db: Session, site_ids: Iterable[int]
) -> set[int]:
    """Employees ever assigned to any ``work_site`` under the given sites."""
    ids = list(site_ids)
    if not ids:
        return set()
    rows = (
        attendance_db.query(AssignWork.employee_id)
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .filter(WorkSite.site_id.in_(ids))
        .distinct()
        .all()
    )
    return {int(r.employee_id) for r in rows}


# ---------------------------------------------------------------------------
# attendance DB — bucketed counts for the month
# ---------------------------------------------------------------------------


def aggregate_monthly_counts(
    attendance_db: Session,
    employee_ids: Iterable[int],
    from_date: date,
    to_date: date,
) -> dict[int, dict[str, int]]:
    """Return ``{employee_id: {present, absent, leave, out_on_duty, late}}``.

    Bucketing follows :func:`classify_attendance_row` and is done in
    SQL via ``CASE`` so we only round-trip aggregates. The date window
    is matched against ``checkin_time`` cast to the IST date (so a
    21:00 UTC punch on the 31st still belongs to "Aug" in IST).
    """
    ids = list(employee_ids)
    if not ids:
        return {}

    # IST wall-clock components used for both date bucketing and the
    # late cut-off comparison. Absent rows have no ``checkin_time``;
    # fall back to ``created_at`` so they're still attributed to the
    # day they were recorded (matches ``scripts/mark_absent_na.py``).
    row_ts = func.coalesce(Attendance.checkin_time, Attendance.created_at)
    ist_dt = func.timezone(_IST_TZ, row_ts)
    ist_date = cast(ist_dt, Date)
    # ``late`` uses the actual check-in time only — never created_at.
    ist_checkin_time = cast(
        func.timezone(_IST_TZ, Attendance.checkin_time), Time
    )

    # Precedence: OOD > LEAVE > PRESENT > ABSENT. Each bucket is
    # mutually exclusive so the SUM(CASE ...) totals across buckets
    # equal the count of classified rows.
    is_ood = Attendance.out_att_id.isnot(None) | Attendance.status.in_(OOD_STATUSES)
    is_leave = (
        ~is_ood
        & (Attendance.leave_id.isnot(None) | Attendance.status.in_(LEAVE_STATUSES))
    )
    is_present = (
        ~is_ood
        & ~is_leave
        & Attendance.status.in_(PRESENT_STATUSES)
    )
    is_absent = (
        ~is_ood
        & ~is_leave
        & Attendance.status.in_(ABSENT_STATUSES)
    )

    present_case = case((is_present, 1), else_=0)
    absent_case = case((is_absent, 1), else_=0)
    leave_case = case((is_leave, 1), else_=0)
    ood_case = case((is_ood, 1), else_=0)
    late_case = case(
        (
            is_present & (ist_checkin_time > LATE_CUTOFF_IST),
            1,
        ),
        else_=0,
    )

    rows = (
        attendance_db.query(
            Attendance.employee_id,
            func.sum(present_case).label("present"),
            func.sum(absent_case).label("absent"),
            func.sum(leave_case).label("leave"),
            func.sum(ood_case).label("out_on_duty"),
            func.sum(late_case).label("late"),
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
            "absent": int(r.absent or 0),
            "leave": int(r.leave or 0),
            "out_on_duty": int(r.out_on_duty or 0),
            "late": int(r.late or 0),
        }
        for r in rows
    }
