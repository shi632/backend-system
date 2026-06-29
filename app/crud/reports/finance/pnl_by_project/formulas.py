"""Pure formulas for the Plan vs Actual by Project report.

All helpers here are I/O-free so the math can be unit-tested in
isolation. Sign convention:

* ``variance_revenue = actual - plan`` -- positive = over-achievement.
* ``variance_cost    = actual - plan`` -- positive = over-spend.
"""

from __future__ import annotations


def round_money(value: float) -> float:
    """Round a monetary value to 2 dp."""
    return round(float(value or 0.0), 2)


def variance(actual: float, plan: float) -> float:
    """Signed variance -- ``actual - plan``."""
    return round_money(float(actual or 0.0) - float(plan or 0.0))


def achievement_pct(actual: float, plan: float) -> float:
    """Achievement % -- ``actual / plan x 100``.

    Returns ``0.0`` when ``plan`` is zero (no plan -> no meaningful
    ratio). Negative actuals are preserved.
    """
    plan_f = float(plan or 0.0)
    if not plan_f:
        return 0.0
    return round((float(actual or 0.0) / plan_f) * 100.0, 2)


def margin_pct(actual_revenue: float, actual_cost: float) -> float:
    """Margin % -- ``(revenue - cost) / revenue x 100``.

    Returns ``0.0`` when ``actual_revenue`` is zero. Negative margin
    (cost exceeds revenue) is preserved.
    """
    rev = float(actual_revenue or 0.0)
    if not rev:
        return 0.0
    return round(((rev - float(actual_cost or 0.0)) / rev) * 100.0, 2)
