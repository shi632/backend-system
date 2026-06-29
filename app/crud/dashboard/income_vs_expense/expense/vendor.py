"""Actual vendor cost per work-site (service work only).

Chain:
    work_assignments (attendance) ── work_site_id known
        └── vendor_work_assignments.work_site_id  (attendance DB)
                └── vendor_bill_assignments.vendor_work_assignment_id   (reimbursement DB)
                        ── expected_amount  ← per-assignment billed amount

We use ``expected_amount`` on ``vendor_bill_assignments`` because it
is the line-level snapshot of what the vendor was actually billed for
a specific work-site assignment. Summing ``vendor_bills.billed_amount``
would over-count because one bill can cover many assignments.

Transport-trip cost is intentionally NOT included here: trips link to
sites only via per-leg ``from_site_id``/``to_site_id`` and have no
clean single-site attribution. They can be added later as a separate
contributor without touching this function.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, Iterable, List

from sqlalchemy.orm import Session

from app.crud.dashboard.income_vs_expense.queries import CompletedWorkSiteRow
from app.models.model import VendorBillAssignment, VendorWorkAssignment


def _vendor_assignments_by_work_site(
    attendance_db: Session,
    work_site_ids: Iterable[int],
) -> Dict[int, List[int]]:
    """Return ``{work_site_id: [vendor_work_assignment_id, ...]}``."""
    ids = list(work_site_ids)
    if not ids:
        return {}
    rows = (
        attendance_db.query(
            VendorWorkAssignment.id,
            VendorWorkAssignment.work_site_id,
        )
        .filter(VendorWorkAssignment.work_site_id.in_(ids))
        .all()
    )
    grouped: Dict[int, List[int]] = {}
    for r in rows:
        grouped.setdefault(r.work_site_id, []).append(r.id)
    return grouped


def _billed_amount_by_assignment(
    reimbursement_db: Session,
    vendor_work_assignment_ids: Iterable[int],
) -> Dict[int, Decimal]:
    """Return ``{vendor_work_assignment_id: SUM(expected_amount)}``.

    The unique index on ``vendor_work_assignment_id`` makes the SUM
    degenerate to a single row in normal operation; we still aggregate
    defensively in case duplicate rows exist.
    """
    ids = list(vendor_work_assignment_ids)
    if not ids:
        return {}
    rows = (
        reimbursement_db.query(
            VendorBillAssignment.vendor_work_assignment_id,
            VendorBillAssignment.expected_amount,
        )
        .filter(VendorBillAssignment.vendor_work_assignment_id.in_(ids))
        .all()
    )
    totals: Dict[int, Decimal] = {}
    for r in rows:
        amt = Decimal(str(r.expected_amount or 0))
        totals[r.vendor_work_assignment_id] = (
            totals.get(r.vendor_work_assignment_id, Decimal("0")) + amt
        )
    return totals


def compute_vendor_cost_by_work_site(
    sites: List[CompletedWorkSiteRow],
    attendance_db: Session,
    reimbursement_db: Session,
) -> Dict[int, Decimal]:
    """Return ``{work_site_id: vendor_cost}`` for ``sites``."""
    if not sites:
        return {}
    work_site_ids = [s.id for s in sites]
    assignments_by_ws = _vendor_assignments_by_work_site(attendance_db, work_site_ids)
    all_assignment_ids = [a for ids in assignments_by_ws.values() for a in ids]
    amount_by_assignment = _billed_amount_by_assignment(
        reimbursement_db, all_assignment_ids
    )

    cost_by_ws: Dict[int, Decimal] = {ws_id: Decimal("0") for ws_id in work_site_ids}
    for ws_id, assignment_ids in assignments_by_ws.items():
        cost_by_ws[ws_id] = sum(
            (amount_by_assignment.get(a, Decimal("0")) for a in assignment_ids),
            Decimal("0"),
        )
    return cost_by_ws
