"""Pure helpers for the Vendor Balance Summary report."""

from __future__ import annotations


def round_money(value: float) -> float:
    """Round a monetary value to 2 dp."""
    return round(float(value or 0.0), 2)


def open_amount(total: float, billed: float, wip: float) -> float:
    """Return ``total - billed - wip``, never less than zero."""
    return max(0.0, float(total or 0.0) - float(billed or 0.0) - float(wip or 0.0))
