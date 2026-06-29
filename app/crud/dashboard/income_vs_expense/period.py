"""Period \u2192 month-bucket resolution for the Income vs Expense KPI.

Pure functions, no DB access. A ``Bucket`` is a single month-granularity
slice with a display label and a half-open ``[start, end)`` datetime
range in UTC. Slicing by month keeps the chart payload identical to
the existing dashboard contract (``Dec-2025``, ``Jan-2026``, ...).
"""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from app.schemas.dashboard import DateFilter


_MONTH_LABELS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


@dataclass(frozen=True)
class Bucket:
    """A single month-granularity bucket on the chart x-axis."""

    label: str          # e.g. "May-2026"
    start: datetime     # tz-aware UTC, inclusive
    end: datetime       # tz-aware UTC, exclusive (= first instant of next month)
    year: int
    month: int          # 1-12


# ---------------------------------------------------------------------------
# Bucket construction primitives
# ---------------------------------------------------------------------------


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    """Return ``(start, end)`` tz-aware UTC datetimes for the given month.

    ``end`` is exclusive (first instant of the next month).
    """
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    _, last_day = monthrange(year, month)
    next_day = date(year, month, last_day) + timedelta(days=1)
    end = datetime(next_day.year, next_day.month, next_day.day, tzinfo=timezone.utc)
    return start, end


def _make_bucket(year: int, month: int) -> Bucket:
    start, end = _month_bounds(year, month)
    label = f"{_MONTH_LABELS[month - 1]}-{year}"
    return Bucket(label=label, start=start, end=end, year=year, month=month)


def _walk_months_backwards(year: int, month: int, count: int) -> List[Bucket]:
    """Return ``count`` buckets ending at ``(year, month)`` inclusive, oldest first."""
    out: List[Bucket] = []
    y, m = year, month
    for _ in range(count):
        out.append(_make_bucket(y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    out.reverse()
    return out


def _previous_month(year: int, month: int) -> tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


def _previous_quarter_months(year: int, month: int) -> List[tuple[int, int]]:
    """Return the three (year, month) pairs of the calendar quarter before ``(year, month)``."""
    # Anchor: first month of the quarter containing (year, month).
    current_q_first_month = ((month - 1) // 3) * 3 + 1
    # Last month of previous quarter.
    end_y, end_m = _previous_month(year, current_q_first_month)
    # Three months ending at (end_y, end_m), inclusive.
    months: List[tuple[int, int]] = []
    y, m = end_y, end_m
    for _ in range(3):
        months.append((y, m))
        y, m = _previous_month(y, m)
    months.reverse()
    return months


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def resolve_buckets(
    date_filter: DateFilter,
    today: Optional[date] = None,
) -> List[Bucket]:
    """Resolve a :class:`DateFilter` into an ordered list of month buckets.

    The list is always non-empty and ordered oldest \u2192 newest. ``today`` is
    overridable for deterministic testing.
    """
    if today is None:
        today = datetime.utcnow().date()

    y, m = today.year, today.month

    if date_filter == DateFilter.THIS_MONTH:
        return [_make_bucket(y, m)]

    if date_filter == DateFilter.PREVIOUS_MONTH:
        py, pm = _previous_month(y, m)
        return [_make_bucket(py, pm)]

    if date_filter == DateFilter.PREVIOUS_QUARTER:
        return [_make_bucket(qy, qm) for qy, qm in _previous_quarter_months(y, m)]

    if date_filter == DateFilter.THIS_YEAR:
        return [_make_bucket(y, mm) for mm in range(1, m + 1)]

    # Default: LAST_6_MONTHS \u2014 6 buckets ending at the current month.
    return _walk_months_backwards(y, m, 6)


def overall_range(buckets: List[Bucket]) -> tuple[datetime, datetime]:
    """Return ``(start, end)`` covering the full bucket range \u2014 a single query window."""
    return buckets[0].start, buckets[-1].end


def bucket_for_datetime(buckets: List[Bucket], dt: datetime) -> Optional[Bucket]:
    """Return the bucket containing ``dt`` (linear scan; bucket counts are tiny)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    for b in buckets:
        if b.start <= dt < b.end:
            return b
    return None
