"""Actual manpower cost per work-site (decrypted salary × attended days).

We can't aggregate salary in SQL — every monetary column on
``employee_salaries`` is column-level encrypted (LargeBinary). The
KPI therefore falls back to a small in-app computation:

    1. From ``work_progress`` (attendance DB), count distinct work-days
       per (employee_id, work_site_id) — one progress row per shift,
       so distinct ``date(started_at)`` gives the number of days that
       employee actually worked on that site.
    2. For each employee, fetch the latest active row from
       ``employee_salaries`` (salary DB) and decrypt ``ctc_monthly_enc``
       using the existing envelope-encryption helpers.
    3. Daily rate = monthly_ctc / ``DAYS_PER_MONTH`` (30, the canonical
       working-month our payroll uses elsewhere).
    4. Manpower cost per site = Σ (days × daily_rate) over employees
       who touched that site.

The set of employees touched is always tiny relative to the company,
because we only decrypt for those who actually worked on one of the
completed sites in the current bucket.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, Iterable, List, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.dashboard.income_vs_expense.queries import CompletedWorkSiteRow
from app.models.model import EmployeeSalary, WorkProgress
from app.utils.encryption import get_encryption_service


# Standardised working-month length for daily-rate proration.
# Matches the convention used by the rest of the payroll surface.
_DAYS_PER_MONTH = Decimal("30")


def _days_by_employee_site(
    attendance_db: Session,
    work_site_ids: Iterable[int],
) -> Dict[Tuple[int, int], int]:
    """Return ``{(employee_id, work_site_id): distinct_workday_count}``.

    A "workday" is any distinct calendar date on which a WorkProgress
    row was started for that (employee, work_site) pair. We use
    ``started_at`` because every active progress row has it set, and
    DATE truncation deduplicates multi-shift days into one billable day.
    """
    ids = list(work_site_ids)
    if not ids:
        return {}
    day_expr = func.date(WorkProgress.started_at)
    rows = (
        attendance_db.query(
            WorkProgress.employee_id,
            WorkProgress.work_site_id,
            func.count(func.distinct(day_expr)).label("days"),
        )
        .filter(
            WorkProgress.work_site_id.in_(ids),
            WorkProgress.employee_id.isnot(None),
            WorkProgress.started_at.isnot(None),
        )
        .group_by(WorkProgress.employee_id, WorkProgress.work_site_id)
        .all()
    )
    return {(r.employee_id, r.work_site_id): int(r.days or 0) for r in rows}


def _latest_active_salary_rows(
    salary_db: Session,
    employee_ids: Iterable[int],
) -> Dict[int, EmployeeSalary]:
    """Return ``{employee_id: latest_active_salary_row}`` for the requested ids.

    "Latest" = max ``effective_from`` among ``is_active=1`` rows. Falls
    back to skipping the employee if no active row exists.
    """
    ids = list({e for e in employee_ids if e is not None})
    if not ids:
        return {}
    rows = (
        salary_db.query(EmployeeSalary)
        .filter(
            EmployeeSalary.employee_id.in_(ids),
            EmployeeSalary.is_active == 1,
        )
        .all()
    )
    latest: Dict[int, EmployeeSalary] = {}
    for r in rows:
        existing = latest.get(r.employee_id)
        if existing is None or r.effective_from > existing.effective_from:
            latest[r.employee_id] = r
    return latest


def _monthly_ctc_for(record: EmployeeSalary, enc) -> Decimal:
    """Decrypt and return the employee's monthly CTC; ``0`` on failure.

    Failures are swallowed (and counted as zero cost) on purpose: a
    single corrupt row should never blank the whole chart.
    """
    try:
        dek = enc.unwrap_dek(record.dek_wrapped)
        plaintext = enc.decrypt_field(record.ctc_monthly_enc, dek)
        return Decimal(str(plaintext))
    except Exception:
        return Decimal("0")


def compute_manpower_cost_by_work_site(
    sites: List[CompletedWorkSiteRow],
    attendance_db: Session,
    salary_db: Session,
) -> Dict[int, Decimal]:
    """Return ``{work_site_id: manpower_cost}`` for ``sites``."""
    if not sites:
        return {}
    work_site_ids = [s.id for s in sites]

    days_map = _days_by_employee_site(attendance_db, work_site_ids)
    if not days_map:
        return {ws_id: Decimal("0") for ws_id in work_site_ids}

    employee_ids = {emp_id for (emp_id, _) in days_map.keys()}
    salary_by_emp = _latest_active_salary_rows(salary_db, employee_ids)

    enc = get_encryption_service()
    monthly_ctc_by_emp: Dict[int, Decimal] = {
        emp_id: _monthly_ctc_for(rec, enc) for emp_id, rec in salary_by_emp.items()
    }

    cost_by_ws: Dict[int, Decimal] = {ws_id: Decimal("0") for ws_id in work_site_ids}
    for (emp_id, ws_id), days in days_map.items():
        monthly_ctc = monthly_ctc_by_emp.get(emp_id, Decimal("0"))
        if monthly_ctc <= 0 or days <= 0:
            continue
        daily_rate = monthly_ctc / _DAYS_PER_MONTH
        cost_by_ws[ws_id] = (
            cost_by_ws.get(ws_id, Decimal("0")) + Decimal(days) * daily_rate
        )
    return cost_by_ws
