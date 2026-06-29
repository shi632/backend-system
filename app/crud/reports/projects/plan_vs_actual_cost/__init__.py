"""Plan vs Actual Cost by Project (dual-bar chart).

Public entry point: :func:`compute_plan_vs_actual_cost`.
"""

from app.crud.reports.projects.plan_vs_actual_cost.service import (
    compute_plan_vs_actual_cost,
)

__all__ = ["compute_plan_vs_actual_cost"]
