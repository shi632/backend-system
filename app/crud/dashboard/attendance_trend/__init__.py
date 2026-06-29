"""Attendance Trend dashboard KPI.

Public entry point: :func:`compute_attendance_trend` from
:mod:`.service`. Returns per-day Submitted % and Approved % series
for the requested month plus a headline summary.
"""

from app.crud.dashboard.attendance_trend.service import (
    compute_attendance_trend,
)

__all__ = ["compute_attendance_trend"]
