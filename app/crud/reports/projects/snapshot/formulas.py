"""Pure helpers for the per-project EVM snapshot."""

from __future__ import annotations

from datetime import date


def elapsed_fraction(
    start_date: date | None,
    duration_months: float | None,
    as_of: date,
) -> float:
    """Return the schedule-elapsed fraction in ``[0, 1]``.

    Returns ``0.0`` when the budget has no usable start date or zero
    duration, and ``1.0`` once the planned end date is reached or
    passed.
    """
    if start_date is None or not duration_months or duration_months <= 0:
        return 0.0
    total_days = float(duration_months) * 30.0
    elapsed_days = (as_of - start_date).days
    if elapsed_days <= 0:
        return 0.0
    frac = elapsed_days / total_days
    if frac >= 1.0:
        return 1.0
    return frac


def physical_progress(completed_worksites: int, total_worksites: int) -> float:
    """Return ``completed / total`` clamped to ``[0, 1]``.

    Projects with no work-sites yet return ``0.0`` so they read as
    "not started" rather than "complete".
    """
    if total_worksites <= 0:
        return 0.0
    frac = completed_worksites / total_worksites
    if frac <= 0:
        return 0.0
    if frac >= 1.0:
        return 1.0
    return frac


def planned_value(bac: float, schedule_fraction: float) -> float:
    """PV = BAC × schedule_fraction."""
    return round(bac * schedule_fraction, 2)


def earned_value(bac: float, progress_fraction: float) -> float:
    """EV = BAC × progress_fraction."""
    return round(bac * progress_fraction, 2)
