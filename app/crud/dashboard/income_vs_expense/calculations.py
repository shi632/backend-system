"""Pure calculation helpers for the Income vs Expense KPI.

No DB, no framework imports. Rounding + chart casting live here so the
service layer reads as a straight pipeline.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable


_ZERO = Decimal("0")
_TWO_PLACES = Decimal("0.01")


def safe_sum(values: Iterable[Decimal]) -> Decimal:
    """Sum a possibly-empty iterable of ``Decimal`` without type coercion."""
    total = _ZERO
    for v in values:
        if v is None:
            continue
        total += v
    return total


def round_money(value: Decimal) -> Decimal:
    """Round to 2 decimal places using banker-safe half-up rounding."""
    if value == _ZERO:
        return _ZERO
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def to_chart_amount(value: Decimal) -> float:
    """Convert a ``Decimal`` to ``float`` for the chart payload.

    The chart contract uses ``float`` (react-apexcharts consumes JSON
    numbers); we round first to avoid scientific-notation artefacts in
    the serialized payload.
    """
    return float(round_money(value))
