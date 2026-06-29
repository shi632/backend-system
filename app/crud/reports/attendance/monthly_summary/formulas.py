"""Formulas specific to the Monthly Attendance Summary report.

The shared classifier / cut-off rules live in
:mod:`app.crud.reports.attendance.formulas`. Helpers here are about
turning a ``(month, year)`` pair into an inclusive date window.
"""

from __future__ import annotations

import calendar
from datetime import date


def month_window(year: int, month: int) -> tuple[date, date]:
    """Return ``(first_day, last_day)`` for the given month."""
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)
