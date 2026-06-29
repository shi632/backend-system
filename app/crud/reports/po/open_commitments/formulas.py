"""Pure helpers for the Open Commitments by Project report."""

from __future__ import annotations


def po_commitment(quantity: int | None, activity_amount_sum: float | None) -> float:
    """Return ``quantity × Σ(po_type_activity.amount)`` rounded to 2 dp.

    Both ``NULL`` quantity and ``NULL`` amount sum collapse to ``0.0``
    so POs with incomplete configuration surface as zero commitment
    instead of breaking the rollup.
    """
    qty = int(quantity or 0)
    amt = float(activity_amount_sum or 0.0)
    return round(qty * amt, 2)


def round_money(value: float) -> float:
    """Round a monetary value to 2 dp."""
    return round(float(value or 0.0), 2)
