"""Expenses by Category package."""

from app.crud.reports.expense.by_category.service import (
    compute_expenses_by_category,
)

__all__ = ["compute_expenses_by_category"]
