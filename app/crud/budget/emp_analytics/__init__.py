"""GET /budget/emp/analytics -- per-employee monthly performance roll-up.

Lists every employee that is part of any budget active in the requested
calendar month (either as a site-target owner or as a team member). One
record per employee; when the employee is in multiple projects in the same
month, revenue/sites/efficiency are aggregated and the touched projects /
circles are returned as arrays.

This package preserves the public API of the original
`emp_analytics.py` module: ``from app.crud.budget.emp_analytics import
get_employees_budget_analytics`` continues to work unchanged.
"""

from .daily import get_employee_daily_analytics
from .service import get_employees_budget_analytics

__all__ = [
    "get_employees_budget_analytics",
    "get_employee_daily_analytics",
]
