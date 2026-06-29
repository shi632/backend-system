"""Work Done (Plan vs Actual) dashboard KPI.

Public entry-point: :func:`compute_wd_plan_vs_actual` from
:mod:`.service`. The orchestrator builds a dual-bar chart of planned
revenue (prorated from ACTIVE project budgets) versus actual
work-done revenue (billable ``WorkDoneSubmission`` rows) bucketed by
month.
"""

from app.crud.dashboard.wd_plan_vs_actual.service import (
    compute_wd_plan_vs_actual,
)

__all__ = ["compute_wd_plan_vs_actual"]
