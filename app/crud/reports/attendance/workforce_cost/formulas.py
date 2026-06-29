"""Pure helpers for the Workforce Cost by Project report."""

from __future__ import annotations

from decimal import Decimal
from datetime import datetime

from app.crud.reports.attendance.formulas import (
    STANDARD_HOURS_PER_DAY,
    STANDARD_WORKING_DAYS_PER_MONTH,
)


def shift_hours(checkin: datetime | None, checkout: datetime | None) -> float:
    """Return the worked hours for one attendance row.

    Falls back to ``STANDARD_HOURS_PER_DAY`` when only check-in is
    recorded (matches the rule used by the Income vs Expense chart).
    Returns ``0.0`` for rows without any punch-in.
    """
    if checkin is None:
        return 0.0
    if checkout is None or checkout <= checkin:
        return STANDARD_HOURS_PER_DAY
    delta = checkout - checkin
    return round(delta.total_seconds() / 3600.0, 2)


def hourly_rate_from_monthly_ctc(monthly_ctc: Decimal) -> float:
    """Convert a monthly CTC into an hourly rate.

    Uses the project-wide constants for working days/month and
    hours/day so every cost report agrees on the divisor.
    """
    if monthly_ctc is None or monthly_ctc <= 0:
        return 0.0
    divisor = Decimal(STANDARD_WORKING_DAYS_PER_MONTH) * Decimal(
        str(STANDARD_HOURS_PER_DAY)
    )
    if divisor == 0:
        return 0.0
    return float(monthly_ctc / divisor)


def labor_cost(allocated_hours: float, hourly_rate: float) -> float:
    """Total labour cost rounded to 2 decimals."""
    return round(allocated_hours * hourly_rate, 2)


def project_code_for(project_id: int) -> str:
    """Display code for a project — kept here so it can evolve once the
    projects table grows an explicit ``code`` column."""
    return f"PRJ-{project_id}"
