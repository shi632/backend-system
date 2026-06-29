"""Orchestrator for the OT & Out-on-Duty (OOD) KPI.

Two trend stats sit in the dashboard widget:
    * ``OT Hours``  \u2014 hours worked beyond the standard 8-hour day,
      summed across all employees for the current ISO week.
    * ``OOD Hours`` \u2014 out-on-duty days for the current ISO week,
      expressed in hours (1 OOD day = 8 hours).

Each stat carries a week-over-week ``change_pct`` plus a direction
arrow so the frontend can render the familiar "+12% \u2191 / -8% \u2193 / 0% \u2014"
chip.

ISO week semantics:
    The current week runs Monday \u2192 Sunday containing today. The
    comparison week is the previous full Monday \u2192 Sunday. Partial
    current weeks (e.g. running this on a Tuesday) compare against
    the full previous week as-is \u2014 we don't pro-rate, so the chip
    accurately reflects "what we have so far".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.crud.dashboard.ot_ood.queries import (
    fetch_ood_hours,
    fetch_ot_hours,
)
from app.schemas.dashboard import (
    OtOodResponse,
    TrendDirection,
    TrendStat,
)


@dataclass(frozen=True)
class _Week:
    """A Monday \u2192 Sunday range, inclusive on both ends."""

    start: date
    end: date


def _iso_week_bounds(reference: date) -> _Week:
    """Return the Mon\u2013Sun week that contains ``reference``."""
    # ``weekday()`` is 0 for Monday \u2026 6 for Sunday, so subtracting it
    # from the reference date always lands on Monday of that week.
    start = reference - timedelta(days=reference.weekday())
    end = start + timedelta(days=6)
    return _Week(start=start, end=end)


def _previous_week(week: _Week) -> _Week:
    """Return the Mon\u2013Sun week immediately before ``week``."""
    start = week.start - timedelta(days=7)
    end = start + timedelta(days=6)
    return _Week(start=start, end=end)


def _change(current: float, previous: float) -> Tuple[float, TrendDirection]:
    """Compute (``change_pct``, ``direction``) for a week-over-week pair.

    Rules:
        * ``previous == 0`` and ``current == 0``  \u2192 0% FLAT.
        * ``previous == 0`` and ``current  > 0``  \u2192 100% UP (we can't
          divide, but signalling "new activity" as +100 is the least
          surprising answer the frontend can render).
        * Otherwise \u2192 standard ``(curr - prev) / prev * 100``.
    """
    if previous == 0:
        if current == 0:
            return 0.0, TrendDirection.FLAT
        return 100.0, TrendDirection.UP

    pct = round((current - previous) / previous * 100, 2)
    if pct > 0:
        direction = TrendDirection.UP
    elif pct < 0:
        direction = TrendDirection.DOWN
    else:
        direction = TrendDirection.FLAT
    return pct, direction


def compute_ot_ood(
    attendance_db: Session,
    today: Optional[date] = None,
) -> OtOodResponse:
    """Compute the OT & Out-on-Duty widget payload.

    Args:
        attendance_db: Session against the attendance DB.
        today: Override for the reference date. Defaults to
            ``date.today()``; only intended for deterministic tests.
    """
    if today is None:
        today = date.today()

    current = _iso_week_bounds(today)
    previous = _previous_week(current)

    # Pull the four aggregates. Each call is a single COUNT/SUM query
    # so the total round-trip cost is four cheap reads.
    ot_current = fetch_ot_hours(attendance_db, current.start, current.end)
    ot_previous = fetch_ot_hours(attendance_db, previous.start, previous.end)
    ood_current = fetch_ood_hours(attendance_db, current.start, current.end)
    ood_previous = fetch_ood_hours(attendance_db, previous.start, previous.end)

    ot_pct, ot_dir = _change(ot_current, ot_previous)
    ood_pct, ood_dir = _change(ood_current, ood_previous)

    return OtOodResponse(
        ot=TrendStat(
            label="OT Hours",
            # Round to 2 decimals \u2014 the chip displays a single value
            # so trailing precision noise is just visual clutter.
            value=round(ot_current, 2),
            change_pct=ot_pct,
            trend=ot_dir,
        ),
        ood=TrendStat(
            label="OOD Hours",
            value=round(ood_current, 2),
            change_pct=ood_pct,
            trend=ood_dir,
        ),
    )
