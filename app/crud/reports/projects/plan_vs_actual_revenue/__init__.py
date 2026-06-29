"""Plan vs Actual Revenue by Project (dual-bar chart).

Public entry point: :func:`compute_plan_vs_actual_revenue`.
"""

from app.crud.reports.projects.plan_vs_actual_revenue.service import (
    compute_plan_vs_actual_revenue,
)

__all__ = ["compute_plan_vs_actual_revenue"]
