"""Pure helpers for the Late / Early Departure report."""

from __future__ import annotations

from calendar import month_name
from datetime import date


def format_period_label(from_date: date, to_date: date) -> str:
    """Return a human-friendly label for the report period.

    * Whole calendar month → "May 2026"
    * Otherwise            → "2026-05-01 → 2026-05-28"
    """
    same_month = (
        from_date.year == to_date.year
        and from_date.month == to_date.month
        and from_date.day == 1
    )
    if same_month:
        from calendar import monthrange

        last_day = monthrange(to_date.year, to_date.month)[1]
        if to_date.day == last_day:
            return f"{month_name[from_date.month]} {from_date.year}"
    return f"{from_date.isoformat()} → {to_date.isoformat()}"
