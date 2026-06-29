"""Workforce Cost by Project — public surface."""

from app.crud.reports.attendance.workforce_cost.service import (
    compute_workforce_cost,
)

__all__ = ["compute_workforce_cost"]
