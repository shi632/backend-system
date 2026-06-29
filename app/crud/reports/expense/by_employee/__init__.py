"""Expense Reports by Employee package.

Aggregates per-employee claim totals over a date window, bucketed by
claim status (``approved`` / ``pending`` / ``rejected``).
"""

from app.crud.reports.expense.by_employee.service import (
    compute_expense_reports_by_employee,
)

__all__ = ["compute_expense_reports_by_employee"]
