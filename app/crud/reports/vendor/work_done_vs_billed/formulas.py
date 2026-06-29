"""Pure helpers for the Work Done vs Billed report.

Numeric formulas live here so the queries / service layers stay
focused on data movement. All numbers are returned rounded to two
decimal places for display.
"""

from __future__ import annotations


def billing_gap(work_done: float, billed: float) -> float:
    """``work_done - billed``.

    Positive  → vendor has under-billed (work executed but not yet
    invoiced for the full amount).
    Negative  → vendor has over-billed (Zoho invoice exceeds the
    expected amount snapshotted at bill-generation time).
    """
    return round(float(work_done) - float(billed), 2)


def gap_percentage(work_done: float, billed: float) -> float:
    """``(gap / work_done) * 100`` as a signed percent, two decimals.

    Returns ``0.0`` when ``work_done`` is zero (no baseline to compare
    against) so callers never need to guard against div-by-zero.
    """
    base = float(work_done)
    if base == 0.0:
        return 0.0
    pct = (billing_gap(work_done, billed) / base) * 100.0
    return round(pct, 2)


def passes_gap_threshold(gap_pct: float, threshold: float) -> bool:
    """``True`` when ``abs(gap_pct) >= threshold``.

    A threshold of ``0`` is treated as "no filter" so every row passes.
    """
    if threshold <= 0:
        return True
    return abs(gap_pct) >= threshold
