"""Monthly Attendance Summary report.

Aggregates per-employee attendance buckets (present / absent / leave /
out-on-duty / late) for a single calendar month.
"""

from app.crud.reports.attendance.monthly_summary.service import (
    compute_monthly_attendance_summary,
)

__all__ = ["compute_monthly_attendance_summary"]
