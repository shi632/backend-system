"""Calendar-month parsing and budget overlap helpers."""

from calendar import monthrange
from datetime import date, datetime
from typing import Optional

from app.models.model import ProjectBudget


def _parse_month(month_str: Optional[str]) -> tuple[date, date]:
    """Parse `YYYY-MM` (or default to current month) -> inclusive [start, end]."""
    if month_str:
        try:
            anchor = datetime.strptime(month_str, "%Y-%m").date()
        except ValueError as exc:
            raise ValueError("month must be in YYYY-MM format.") from exc
    else:
        anchor = date.today().replace(day=1)
    start = anchor.replace(day=1)
    last_day = monthrange(start.year, start.month)[1]
    end = start.replace(day=last_day)
    return start, end


def _budget_overlaps_month(
    budget: ProjectBudget, month_start: date, month_end: date
) -> bool:
    """A budget is "active in month" if its date window overlaps it.

    Falls back to `created_at` when `start_date` is null so freshly drafted
    budgets still surface in the month they were created.
    """
    start = budget.start_date
    if start is None and budget.created_at is not None:
        start = budget.created_at.date()
    if start is None:
        return False
    if start > month_end:
        return False
    duration = float(budget.duration_months or 0)
    if duration <= 0:
        return True
    months = int(duration)
    year = start.year + (start.month - 1 + months) // 12
    month = (start.month - 1 + months) % 12 + 1
    day = min(start.day, monthrange(year, month)[1])
    end = date(year, month, day)
    return end >= month_start
