"""Pure helpers for the Earned Value report."""

from __future__ import annotations


def safe_index(numerator: float, denominator: float) -> float:
    """Return ``numerator / denominator`` rounded to 4 dp, or ``0.0``.

    Used for SPI (EV / PV) and CPI (EV / AC); divide-by-zero
    collapses to ``0.0`` so the dashboard renders a stable value.
    """
    if denominator == 0:
        return 0.0
    return round(numerator / denominator, 4)


def schedule_variance(ev: float, pv: float) -> float:
    """SV = EV − PV (positive = ahead of schedule)."""
    return round(ev - pv, 2)


def cost_variance(ev: float, ac: float) -> float:
    """CV = EV − AC (positive = under budget)."""
    return round(ev - ac, 2)
