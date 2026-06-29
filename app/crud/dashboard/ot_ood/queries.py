"""Database queries for the OT & Out-on-Duty (OOD) KPI.

Both numbers are aggregated over an ISO week (Monday\u2013Sunday) of the
attendance DB. The orchestrator runs each query twice \u2014 once for the
current week and once for the previous week \u2014 to produce a
week-over-week comparison.

Definitions:
    * **OT hours**  \u2014 for any attendance row where the employee
      checked in and out, the hours worked beyond
      :data:`DailyAttendanceStatus.FULL_DAY_HOURS` (8h) count as
      overtime. Negative diffs are clamped to zero.
    * **OOD hours** \u2014 number of attendance rows whose status is
      :data:`AttendanceStatus.OUTSTATION` multiplied by the standard
      working-day length. OOD days don't have meaningful checkin /
      checkout timestamps, so we use the agreed full-day equivalent.
"""

from __future__ import annotations

from datetime import date
from typing import Tuple

from sqlalchemy import case, cast, func
from sqlalchemy.orm import Session
from sqlalchemy.types import Date, Float

from app.crud.budget.constants import DailyAttendanceStatus
from app.models.model import Attendance
from app.schemas.attendance import AttendanceStatus


# Convenience aliases so the query reads in business terms.
_FULL_DAY_HOURS = DailyAttendanceStatus.FULL_DAY_HOURS
_SECONDS_PER_HOUR = 3600.0


def fetch_ot_hours(
    attendance_db: Session,
    week_start: date,
    week_end: date,
) -> float:
    """Sum of overtime hours across all attendance rows in the period.

    Period is the inclusive date range ``[week_start, week_end]`` on
    ``date(checkin_time)``. Only rows with both ``checkin_time`` and
    ``checkout_time`` populated contribute \u2014 partial / pending rows
    can't be measured.
    """
    day_col = cast(Attendance.checkin_time, Date)

    # Hours worked per row = (checkout - checkin) seconds / 3600.
    # ``epoch`` is Postgres' way of extracting a duration as seconds.
    hours_worked = (
        func.extract(
            "epoch",
            Attendance.checkout_time - Attendance.checkin_time,
        )
        / _SECONDS_PER_HOUR
    )

    # OT per row = GREATEST(0, hours_worked - FULL_DAY_HOURS). We use
    # CASE WHEN ... rather than ``func.greatest`` so the expression
    # stays portable across DBs that lack a ``greatest`` function.
    ot_per_row = case(
        (hours_worked > _FULL_DAY_HOURS, hours_worked - _FULL_DAY_HOURS),
        else_=0.0,
    )

    total = (
        attendance_db.query(func.coalesce(func.sum(ot_per_row), 0.0))
        .filter(
            Attendance.checkin_time.isnot(None),
            Attendance.checkout_time.isnot(None),
            day_col >= week_start,
            day_col <= week_end,
        )
        .scalar()
    )
    # ``scalar()`` may return a Decimal depending on driver; coerce to
    # float so callers can round / compare without type juggling.
    return float(total or 0.0)


def fetch_ood_hours(
    attendance_db: Session,
    week_start: date,
    week_end: date,
) -> float:
    """Sum of Out-on-Duty hours across the period.

    Each attendance row finalized as ``OUTSTATION`` counts as one
    full working day. The date anchor is ``coalesce(checkin_time,
    created_at)`` because OOD rows are often auto-created by the
    On-Duty workflow with a NULL ``checkin_time``.
    """
    day_col = cast(
        func.coalesce(Attendance.checkin_time, Attendance.created_at),
        Date,
    )

    ood_days = (
        attendance_db.query(func.count(Attendance.id))
        .filter(
            Attendance.status == AttendanceStatus.OUTSTATION,
            day_col >= week_start,
            day_col <= week_end,
        )
        .scalar()
        or 0
    )
    return float(ood_days) * _FULL_DAY_HOURS
