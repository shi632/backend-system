"""Pure helpers for the Expenses by Category report."""

from __future__ import annotations

from typing import Iterable


def share_percentage(amount: float, grand_total: float) -> float:
    """Return ``(amount / grand_total) * 100`` rounded to two decimals.

    Returns ``0.0`` when ``grand_total`` is zero so callers never need
    to guard against div-by-zero.
    """
    if grand_total <= 0:
        return 0.0
    return round((float(amount) / float(grand_total)) * 100.0, 2)


def grand_total(amounts: Iterable[float]) -> float:
    """Sum the per-category totals to two decimals."""
    return round(sum(float(a) for a in amounts), 2)
