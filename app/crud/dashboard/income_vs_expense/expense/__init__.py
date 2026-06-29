"""Real-data actual-expense computation per derived-completed work-site.

Public surface:

    compute_expense_by_work_site(
        sites,               # iterable of CompletedWorkSiteRow
        attendance_db,
        projects_db,
        reimbursement_db,
        salary_db,
    ) -> dict[int, Decimal]
        # {work_site_id: total_actual_expense}

Internally splits into four independent category modules so the
business rule for each cost line lives in one place and can be tuned
without touching the others.
"""

from app.crud.dashboard.income_vs_expense.expense.aggregator import (
    compute_expense_by_work_site,
)

__all__ = ["compute_expense_by_work_site"]
