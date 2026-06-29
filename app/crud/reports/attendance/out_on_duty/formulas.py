"""Pure helpers for the Out-on-Duty report.

OOD logs ``from_date``/``to_date`` form an inclusive range. The report
counts each log as one OOD entry and prorates total hours using the
shared standard-working-day constant.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable

from app.crud.reports.attendance.formulas import STANDARD_HOURS_PER_DAY


def overlap_days(
    log_from: date,
    log_to: date,
    window_from: date,
    window_to: date,
) -> int:
    """Inclusive overlap between two date ranges, clamped at ``0``."""
    start = max(log_from, window_from)
    end = min(log_to, window_to)
    if end < start:
        return 0
    return (end - start).days + 1


def total_hours_from_days(days: int) -> float:
    """``days * STANDARD_HOURS_PER_DAY`` — kept as a function so the
    rate can later vary per role / shift without touching callers."""
    return round(days * STANDARD_HOURS_PER_DAY, 2)


def average_hours(total_hours: float, ood_count: int) -> float:
    """Mean OOD duration; safely returns ``0.0`` for zero count."""
    if ood_count <= 0:
        return 0.0
    return round(total_hours / ood_count, 2)


def dedupe_purposes(remarks: Iterable[str | None]) -> list[str]:
    """Trim, drop empties, dedupe (case-insensitive), preserve order."""
    seen: set[str] = set()
    out: list[str] = []
    for r in remarks:
        if not r:
            continue
        cleaned = r.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return out
