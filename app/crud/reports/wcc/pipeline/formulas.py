"""Pure helpers for the WCC / Sign-off Pipeline report."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional


def dwell_days(now: datetime, last_updated: Optional[datetime]) -> Optional[float]:
    """Return the fractional days between ``last_updated`` and ``now``.

    Returns ``None`` when ``last_updated`` is missing, which lets the
    caller skip it from the average. Negative deltas (clock skew)
    collapse to ``0.0``.
    """
    if last_updated is None:
        return None
    # Normalise to UTC-aware so naïve DB timestamps don't blow up.
    if last_updated.tzinfo is None:
        last_updated = last_updated.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    delta = (now - last_updated).total_seconds() / 86400.0
    return max(delta, 0.0)


def average(values: list[float]) -> float:
    """Return the arithmetic mean, or 0.0 for an empty list."""
    if not values:
        return 0.0
    return sum(values) / len(values)


def round_money(value: float) -> float:
    """Round a monetary value to 2 dp."""
    return round(float(value or 0.0), 2)
