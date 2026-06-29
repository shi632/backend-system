"""Period resolution helpers shared across attendance reports.

All resolvers return ``(from_date, to_date)`` as ``date`` objects.
Precedence (highest first): explicit ``from_date`` / ``to_date`` >
``date_filter`` preset > ``month`` / ``year`` fallback > today.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Optional


PRESET_LAST_7_DAYS = "last_7_days"
PRESET_THIS_MONTH = "this_month"
PRESET_PREVIOUS_MONTH = "previous_month"
PRESET_PREVIOUS_QUARTER = "previous_quarter"
PRESET_PREVIOUS_YEAR = "previous_year"
PRESET_TODAY = "today"


def _parse_iso(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    if isinstance(raw, date):
        return raw
    try:
        return datetime.strptime(str(raw), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _preset_window(preset: str, today: date) -> Optional[tuple[date, date]]:
    p = preset.strip().lower()
    if p == PRESET_TODAY:
        return today, today
    if p == PRESET_LAST_7_DAYS:
        return today - timedelta(days=6), today
    if p == PRESET_THIS_MONTH:
        last = monthrange(today.year, today.month)[1]
        return today.replace(day=1), today.replace(day=last)
    if p == PRESET_PREVIOUS_MONTH:
        first_this = today.replace(day=1)
        end = first_this - timedelta(days=1)
        return end.replace(day=1), end
    if p == PRESET_PREVIOUS_QUARTER:
        q = (today.month - 1) // 3  # current quarter index 0..3
        # previous quarter ends at the start of the current quarter.
        start_current_q_month = q * 3 + 1
        start_current_q = date(today.year, start_current_q_month, 1)
        end_prev = start_current_q - timedelta(days=1)
        start_prev = date(end_prev.year, ((end_prev.month - 1) // 3) * 3 + 1, 1)
        return start_prev, end_prev
    if p == PRESET_PREVIOUS_YEAR:
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    return None


def resolve_period(
    date_filter: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    *,
    month: Optional[int] = None,
    year: Optional[int] = None,
    today: Optional[date] = None,
) -> tuple[date, date]:
    """Return ``(from_date, to_date)`` with defaults applied.

    Falls back to ``month``/``year`` (whole month) when no explicit
    range or preset is given, then finally to the current month.
    """
    today = today or date.today()

    start = _parse_iso(from_date)
    end = _parse_iso(to_date)
    if start and end:
        return start, end
    if start and not end:
        return start, today
    if end and not start:
        return end.replace(day=1), end

    if date_filter:
        window = _preset_window(date_filter, today)
        if window is not None:
            return window

    if month is not None and year is not None:
        last = monthrange(year, month)[1]
        return date(year, month, 1), date(year, month, last)

    last = monthrange(today.year, today.month)[1]
    return today.replace(day=1), today.replace(day=last)


def snapshot_date(
    date_filter: Optional[str] = None,
    to_date: Optional[str] = None,
    today: Optional[date] = None,
) -> date:
    """Return the single snapshot date for "as-of" reports."""
    today = today or date.today()
    parsed = _parse_iso(to_date)
    if parsed is not None:
        return parsed
    if date_filter:
        window = _preset_window(date_filter, today)
        if window is not None:
            return window[1]
    return today
