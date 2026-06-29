"""Pure formulas for the Project Comparison snapshot.

Sign convention for ``plan_vs_actual``:
    ``plan_vs_actual = planned - actual``  (positive = under-plan / shortfall).
"""

from __future__ import annotations


def round_money(value: float) -> float:
    """Round a monetary value to 2 dp."""
    return round(float(value or 0.0), 2)


def plan_minus_actual(planned: float, actual: float) -> float:
    """Variance helper -- ``planned - actual`` rounded to 2 dp."""
    return round_money(float(planned or 0.0) - float(actual or 0.0))


def margin_pct(revenue: float, cost: float) -> float:
    """Margin % -- ``(revenue - cost) / revenue x 100``.

    Returns ``0.0`` when ``revenue`` is zero. Negative margin (cost
    exceeds revenue) is preserved.
    """
    rev = float(revenue or 0.0)
    if not rev:
        return 0.0
    return round(((rev - float(cost or 0.0)) / rev) * 100.0, 2)


def format_percentage(value: float) -> str:
    """Format a numeric percentage as ``'NN%'`` (rounded to a whole number)."""
    return f"{int(round(float(value or 0.0)))}%"
