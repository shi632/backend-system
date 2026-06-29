"""Income vs Expense KPI implementation.

Public surface is intentionally narrow: callers only need
:func:`compute_income_vs_expense` from :mod:`.service`. The orchestrator
delegates to small, single-responsibility helpers in :mod:`.period`,
:mod:`.queries` and :mod:`.calculations` so any piece (bucket strategy,
SQL query, cost-apportionment formula) can be swapped without touching
the others.
"""

from app.crud.dashboard.income_vs_expense.service import (
    compute_income_vs_expense,
)

__all__ = ["compute_income_vs_expense"]
