"""Late Arrival / Early Departure report — public surface."""

from app.crud.reports.attendance.late_early_departure.service import (
    compute_late_early_departure,
)

__all__ = ["compute_late_early_departure"]
