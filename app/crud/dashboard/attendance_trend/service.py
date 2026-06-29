"""Orchestrator for the Attendance Trend KPI.

Produces a per-day Submitted % and Approved % trend for the requested
month, plus a headline summary that reflects the month-to-date average.

Percentage definitions:
    * ``submitted_pct[d]`` = submitted_count[d] / active_employees * 100
    * ``approved_pct[d]``  = approved_count[d]  / active_employees * 100

Why the same denominator for both:
    The chart is read as "of all the people who *should* mark
    attendance, what fraction submitted, and what fraction made it
    all the way to an HR-finalized state". Approved is a strict subset
    of submitted, so the lines naturally converge as the day's records
    are processed.

Headline summary:
    Computed as a weighted month-to-date average so the headline is
    not skewed by future days that contain no data:
        submitted_pct = sum(submitted) / (active * days_with_data) * 100
        approved_pct  = sum(approved)  / (active * days_with_data) * 100
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from typing import List

from sqlalchemy.orm import Session

from app.crud.dashboard.attendance_trend.queries import (
    fetch_active_employee_count,
    fetch_daily_attendance_counts,
)
from app.schemas.dashboard import (
    AttendanceTrendResponse,
    AttendanceTrendSummary,
    ChartSeries,
)


def _pct(numerator: int, denominator: int) -> float:
    """Safe percentage rounded to 2 decimals; 0 when the denominator is 0."""
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100, 2)


def compute_attendance_trend(
    attendance_db: Session,
    employees_db: Session,
    month: int,
    year: int,
) -> AttendanceTrendResponse:
    """Compute the Attendance Trend chart payload."""
    days_in_month = monthrange(year, month)[1]

    # Denominator: snapshot of active employees today. Same value used
    # for every day in the chart (see module docstring for rationale).
    active = fetch_active_employee_count(employees_db)

    # Numerators: per-day submitted/approved counts pulled in a single
    # round-trip to the attendance DB.
    counts_by_day = fetch_daily_attendance_counts(attendance_db, year, month)

    categories: List[str] = [f"{d:02d}" for d in range(1, days_in_month + 1)]
    submitted_series: List[float] = []
    approved_series: List[float] = []

    # Track totals only over days that actually had any submitted rows
    # so future / off-payroll days don't drag the headline average down.
    total_submitted = 0
    total_approved = 0
    days_with_data = 0

    for day_num in range(1, days_in_month + 1):
        day = date(year, month, day_num)
        submitted, approved = counts_by_day.get(day, (0, 0))

        submitted_series.append(_pct(submitted, active))
        approved_series.append(_pct(approved, active))

        if submitted > 0:
            total_submitted += submitted
            total_approved += approved
            days_with_data += 1

    summary_denominator = active * days_with_data
    summary = AttendanceTrendSummary(
        submitted_pct=_pct(total_submitted, summary_denominator),
        approved_pct=_pct(total_approved, summary_denominator),
    )

    return AttendanceTrendResponse(
        categories=categories,
        series=[
            ChartSeries(name="Submitted", data=submitted_series),
            ChartSeries(name="Approved", data=approved_series),
        ],
        summary=summary,
    )
