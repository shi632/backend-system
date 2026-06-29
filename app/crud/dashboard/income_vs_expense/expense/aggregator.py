"""Combine the four cost categories into a single per-work-site total.

Each category module is a single-responsibility function:
    * material  — `material.compute_material_cost_by_work_site`
    * vendor    — `vendor.compute_vendor_cost_by_work_site`
    * misc      — `misc.compute_misc_cost_by_work_site`
    * manpower  — `manpower.compute_manpower_cost_by_work_site`

This aggregator does no business logic — it only sums. Tuning a
category's rule (status filters, date windows, etc.) happens in that
category's own module.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, List, Tuple

from sqlalchemy.orm import Session

from app.crud.dashboard.income_vs_expense.expense.manpower import (
    compute_manpower_cost_by_work_site,
)
from app.crud.dashboard.income_vs_expense.expense.material import (
    compute_material_cost_by_work_site,
)
from app.crud.dashboard.income_vs_expense.expense.misc import (
    compute_misc_cost_by_work_site,
)
from app.crud.dashboard.income_vs_expense.expense.vendor import (
    compute_vendor_cost_by_work_site,
)
from app.crud.dashboard.income_vs_expense.queries import CompletedWorkSiteRow


def compute_expense_by_work_site(
    sites: List[CompletedWorkSiteRow],
    site_meta: Dict[int, Tuple[int, int]],
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
) -> Dict[int, Decimal]:
    """Return ``{work_site_id: total_actual_expense}`` for ``sites``.

    ``site_meta`` maps ``work_site_id -> (project_id, site_id)`` and is
    used only by the material module — the other three categories key
    directly off ``work_site_id``.
    """
    if not sites:
        return {}

    material = compute_material_cost_by_work_site(sites, site_meta, projects_db)
    vendor = compute_vendor_cost_by_work_site(sites, attendance_db, reimbursement_db)
    misc = compute_misc_cost_by_work_site(sites, reimbursement_db)
    manpower = compute_manpower_cost_by_work_site(sites, attendance_db, salary_db)

    totals: Dict[int, Decimal] = {}
    for ws in sites:
        totals[ws.id] = (
            material.get(ws.id, Decimal("0"))
            + vendor.get(ws.id, Decimal("0"))
            + misc.get(ws.id, Decimal("0"))
            + manpower.get(ws.id, Decimal("0"))
        )
    return totals
