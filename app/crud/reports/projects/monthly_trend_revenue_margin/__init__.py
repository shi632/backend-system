"""Monthly Trend -- Plan vs Actual Revenue & Margin %.

Public entry point: :func:`compute_monthly_trend_revenue_margin`.
"""

from app.crud.reports.projects.monthly_trend_revenue_margin.service import (
    compute_monthly_trend_revenue_margin,
)

__all__ = ["compute_monthly_trend_revenue_margin"]
