"""Expense Reports by Employee orchestrator."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_expense_by_employee
from app.crud.reports.expense.by_employee.formulas import (
    STATUS_APPROVED,
    STATUS_PENDING,
    STATUS_REJECTED,
    classify_claim_status,
    employee_passes_status_filter,
    total_claimed,
)
from app.crud.reports.expense.by_employee.queries import (
    get_employee_meta,
    list_claim_totals,
)
from app.schemas.reports._common import EmployeeRef
from app.schemas.reports.expense import (
    ExpenseByEmployeeFilter,
    ExpenseByEmployeeRecord,
    ExpenseByEmployeeResponse,
)
from app.utils.utils import get_date_range_from_filter


def _resolve_window(
    filters: ExpenseByEmployeeFilter,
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


def compute_expense_reports_by_employee(
    filters: ExpenseByEmployeeFilter,
    employees_db: Session,
    reimbursement_db: Session,
) -> ExpenseByEmployeeResponse:
    """Per-employee claim rollup over the window, bucketed by status."""
    from_date, to_date = _resolve_window(filters)

    # 1. Pull every claim (with its total) in the window.
    rows = list_claim_totals(reimbursement_db, from_date, to_date)
    if not rows:
        return build_expense_by_employee(
            records=[],
            page=filters.page,
            page_size=filters.page_size,
            total_count=0,
        )

    # 2. Roll up per employee with status bucketing.
    rollup: dict[int, dict] = {}
    for _claim_id, emp_id, status, amount in rows:
        bucket = classify_claim_status(status)
        agg = rollup.setdefault(
            emp_id,
            {"reports": 0, STATUS_APPROVED: 0.0, STATUS_PENDING: 0.0, STATUS_REJECTED: 0.0},
        )
        agg["reports"] += 1
        agg[bucket] += amount

    # 3. Decorate with employee meta (+ department filter).
    meta = get_employee_meta(
        employees_db, rollup.keys(), department=filters.department
    )

    # 4. Build records honouring status + min_amount filters.
    status_filter = (filters.status.value if filters.status else "all")
    min_amount = filters.min_amount or 0.0

    records: list[ExpenseByEmployeeRecord] = []
    for emp_id, agg in rollup.items():
        if emp_id not in meta:
            continue
        approved = round(agg[STATUS_APPROVED], 2)
        pending = round(agg[STATUS_PENDING], 2)
        rejected = round(agg[STATUS_REJECTED], 2)
        reports = agg["reports"]
        if not employee_passes_status_filter(
            status_filter, reports, approved, pending, rejected
        ):
            continue
        claimed = total_claimed(approved, pending, rejected)
        if claimed < min_amount:
            continue
        name, designation, dept = meta[emp_id]
        records.append(
            ExpenseByEmployeeRecord(
                employee=EmployeeRef(
                    employee_id=emp_id, name=name, designation=designation
                ),
                department=dept,
                reports=reports,
                total_claimed=claimed,
                approved=approved,
                pending=pending,
                rejected=rejected,
            )
        )

    # 5. Sort biggest claimers first.
    records.sort(key=lambda r: (-r.total_claimed, r.employee.name.lower()))

    # 6. Paginate.
    total_count = len(records)
    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page_rows = records[start:end]

    return build_expense_by_employee(
        records=page_rows,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )
