"""Expenses by Category orchestrator."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_expense_by_category
from app.crud.reports.expense.by_category.formulas import (
    grand_total as compute_grand_total,
)
from app.crud.reports.expense.by_category.formulas import share_percentage
from app.crud.reports.expense.by_category.queries import (
    claim_ids_for_projects,
    employee_ids_in_department,
    list_expense_lines,
    project_ids_matching,
)
from app.schemas.reports.expense import (
    ExpenseByCategoryFilter,
    ExpenseByCategoryRecord,
    ExpenseByCategoryResponse,
)
from app.utils.utils import get_date_range_from_filter


def _resolve_window(
    filters: ExpenseByCategoryFilter,
) -> tuple[Optional[date], Optional[date]]:
    if filters.date_filter:
        return get_date_range_from_filter(filters.date_filter)

    def _parse(raw: Optional[str]) -> Optional[date]:
        if not raw:
            return None
        if isinstance(raw, date):
            return raw
        try:
            return datetime.strptime(str(raw), "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return None

    return _parse(filters.from_date), _parse(filters.to_date)


def compute_expenses_by_category(
    filters: ExpenseByCategoryFilter,
    employees_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
) -> ExpenseByCategoryResponse:
    """Aggregate expense-line amounts by category over the window."""
    from_date, to_date = _resolve_window(filters)

    # Cross-DB narrowing (department → employee_ids; project → claim_ids).
    allowed_employee_ids: Optional[list[int]] = None
    if filters.department:
        allowed_employee_ids = employee_ids_in_department(
            employees_db, filters.department
        )
        if not allowed_employee_ids:
            return build_expense_by_category(
                records=[],
                page=filters.page,
                page_size=filters.page_size,
                total_count=0,
                grand_total=0.0,
            )

    allowed_claim_ids: Optional[list[int]] = None
    if filters.project:
        project_ids = project_ids_matching(projects_db, filters.project)
        if not project_ids:
            return build_expense_by_category(
                records=[],
                page=filters.page,
                page_size=filters.page_size,
                total_count=0,
                grand_total=0.0,
            )
        allowed_claim_ids = claim_ids_for_projects(reimbursement_db, project_ids)
        if not allowed_claim_ids:
            return build_expense_by_category(
                records=[],
                page=filters.page,
                page_size=filters.page_size,
                total_count=0,
                grand_total=0.0,
            )

    # Pull the filtered expense lines and aggregate by category.
    lines = list_expense_lines(
        reimbursement_db,
        from_date,
        to_date,
        allowed_employee_ids=allowed_employee_ids,
        allowed_claim_ids=allowed_claim_ids,
    )

    by_cat: dict[str, dict] = {}
    for claim_id, _emp_id, expense_type, amount in lines:
        bucket = by_cat.setdefault(
            expense_type, {"total": 0.0, "claims": set()}
        )
        bucket["total"] += amount
        bucket["claims"].add(claim_id)

    grand = compute_grand_total(b["total"] for b in by_cat.values())

    records = [
        ExpenseByCategoryRecord(
            category=cat,
            claim_count=len(b["claims"]),
            total=round(b["total"], 2),
            share_percentage=share_percentage(b["total"], grand),
        )
        for cat, b in by_cat.items()
    ]
    records.sort(key=lambda r: (-r.total, r.category.lower()))

    total_count = len(records)
    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page_rows = records[start:end]

    return build_expense_by_category(
        records=page_rows,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
        grand_total=grand,
    )
