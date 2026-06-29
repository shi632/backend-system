"""Database queries for the Attendance Trend KPI.

Two stages, against two databases (no cross-DB SQL join \u2014 see
``docs/cross_db_manual_join_pattern.md``):

1. :func:`fetch_active_employee_count` returns the snapshot count of
   currently-active employees from the employees DB. This is the
   denominator used to turn raw daily counts into percentages.

2. :func:`fetch_daily_attendance_counts` runs inside the attendance DB
   and returns ``{day: (submitted, approved)}`` for every day of the
   requested month that already has at least one attendance record.

Status semantics (from :class:`app.schemas.attendance.AttendanceStatus`):
    * ``SUBMITTED = 0`` \u2014 employee checked in, awaiting HR approval.
    * ``P = 1`` and the rest of the finalized codes (2\u20139) \u2014 HR has
      acted on the record.

\u2192 An attendance row counts as "submitted" whenever the employee has
  actually checked in (``checkin_time`` is not NULL). It additionally
  counts as "approved" once its status has moved past ``SUBMITTED``.

Why ``checkin_time`` (not ``created_at``) anchors the day:
    Cron jobs auto-create rows for ABSENT_NA employees with NULL
    ``checkin_time``. Those rows are not employee-submitted attendance
    and would distort both numerator and denominator if included.
"""

from __future__ import annotations

from datetime import date
from typing import Dict, Tuple

from sqlalchemy import cast, func
from sqlalchemy.orm import Session
from sqlalchemy.types import Date

from app.models.model import Attendance, Employee
from app.schemas.attendance import AttendanceStatus


def fetch_active_employee_count(employees_db: Session) -> int:
    """Snapshot count of currently-active employees.

    Used as the denominator for both ``submitted_pct`` and
    ``approved_pct``. We deliberately use a single snapshot rather
    than a per-day historical headcount because:
        * the headcount changes slowly relative to the chart's time
          horizon (a single month), and
        * there is no ``effective_from`` / ``effective_to`` on
          :class:`Employee` to reconstruct history accurately.
    """
    return (
        employees_db.query(func.count(Employee.employee_id))
        .filter(Employee.is_active == 1)
        .scalar()
        or 0
    )


def fetch_daily_attendance_counts(
    attendance_db: Session,
    year: int,
    month: int,
) -> Dict[date, Tuple[int, int]]:
    """Return ``{day: (submitted_count, approved_count)}`` for ``month``.

    * ``submitted_count`` = number of employee-submitted attendance
      rows for that day (``checkin_time IS NOT NULL`` and falls on the
      day).
    * ``approved_count``  = same scope, additionally filtered to
      ``status != SUBMITTED`` (i.e. HR has finalized the record).

    Days with no attendance activity are simply absent from the map;
    the orchestrator fills them with ``(0, 0)``.
    """
    day_col = cast(Attendance.checkin_time, Date)

    # 1. Submitted = every row where the employee actually checked in
    #    on the day. ABSENT_NA cron rows have NULL checkin_time and are
    #    excluded automatically.
    submitted_rows = (
        attendance_db.query(
            day_col.label("day"),
            func.count(Attendance.id).label("submitted"),
        )
        .filter(
            Attendance.checkin_time.isnot(None),
            func.extract("year", Attendance.checkin_time) == year,
            func.extract("month", Attendance.checkin_time) == month,
        )
        .group_by(day_col)
        .all()
    )

    # 2. Approved = same scope, additionally filtered to rows whose
    #    status has moved past SUBMITTED. Done as a separate query for
    #    clarity \u2014 both queries hit the same index on checkin_time so
    #    the cost is negligible.
    approved_rows = (
        attendance_db.query(
            day_col.label("day"),
            func.count(Attendance.id).label("approved"),
        )
        .filter(
            Attendance.checkin_time.isnot(None),
            Attendance.status != AttendanceStatus.SUBMITTED,
            func.extract("year", Attendance.checkin_time) == year,
            func.extract("month", Attendance.checkin_time) == month,
        )
        .group_by(day_col)
        .all()
    )
    approved_by_day: Dict[date, int] = {r.day: r.approved for r in approved_rows}

    return {
        r.day: (r.submitted, approved_by_day.get(r.day, 0))
        for r in submitted_rows
    }
