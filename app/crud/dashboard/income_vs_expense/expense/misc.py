"""Actual miscellaneous cost per work-site, from approved claims.

Source of truth for "actual cost" = the latest approved amount per
claim expense in ``claim_approvals``. The approval workflow is
hierarchical (PM → OPS → FINANCE/ADMIN) and each step writes its own
row per expense, so the most recent ``approved_at`` row with
``status = APPROVED`` is the amount the latest approver signed off
on. We attribute a claim's approved total to a work-site using the
``claim_sites.amount_site`` share within that claim — i.e.::

    site_share = approved_total * (amount_site_for_this_ws
                                   / total_amount_site_for_the_claim)

This means a claim that lists several sites apportions the approved
amount across them by the per-site amount the claimant originally
entered, which is the cleanest unbiased split available without
re-modelling the approval workflow.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, Iterable, List

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.crud.dashboard.income_vs_expense.queries import CompletedWorkSiteRow
from app.models.model import ClaimApproval, ClaimSite
from app.schemas.claims import ClaimApprovalStatus


def _claim_sites_for_work_sites(
    reimbursement_db: Session,
    work_site_ids: Iterable[int],
) -> List[ClaimSite]:
    ids = list(work_site_ids)
    if not ids:
        return []
    return (
        reimbursement_db.query(
            ClaimSite.id,
            ClaimSite.claim_id,
            ClaimSite.work_site_id,
            ClaimSite.amount_site,
        )
        .filter(ClaimSite.work_site_id.in_(ids))
        .all()
    )


def _total_site_amount_by_claim(
    reimbursement_db: Session,
    claim_ids: Iterable[int],
) -> Dict[int, Decimal]:
    """Sum of ``amount_site`` for every claim_site row of each claim.

    Includes sites that are NOT in our target set, because the denominator
    must be the claim's full per-site total for a faithful proportional split.
    """
    ids = list(claim_ids)
    if not ids:
        return {}
    rows = (
        reimbursement_db.query(
            ClaimSite.claim_id,
            func.coalesce(func.sum(ClaimSite.amount_site), 0).label("total"),
        )
        .filter(ClaimSite.claim_id.in_(ids))
        .group_by(ClaimSite.claim_id)
        .all()
    )
    return {r.claim_id: Decimal(str(r.total or 0)) for r in rows}


def _latest_approved_amount_by_claim(
    reimbursement_db: Session,
    claim_ids: Iterable[int],
) -> Dict[int, Decimal]:
    """Sum of latest approved amount across each expense, per claim.

    For every (claim_id, expense_id) pair we pick the row with the
    greatest ``approved_at`` whose ``status = APPROVED``. Because
    approvals progress through the hierarchy in chronological order
    (PM first, then OPS, then FINANCE/ADMIN), this is equivalent to
    "amount signed off by the most senior approver so far" without
    hard-coding the step ladder here.

    Expenses that have not yet been approved by anyone simply do not
    contribute to the total — same behaviour as the old disbursement
    based logic for unpaid claims.
    """
    ids = list(claim_ids)
    if not ids:
        return {}

    latest_at_subq = (
        reimbursement_db.query(
            ClaimApproval.claim_id.label("claim_id"),
            ClaimApproval.expense_id.label("expense_id"),
            func.max(ClaimApproval.approved_at).label("max_at"),
        )
        .filter(
            ClaimApproval.claim_id.in_(ids),
            ClaimApproval.status == ClaimApprovalStatus.APPROVED.value,
            ClaimApproval.expense_id.isnot(None),
        )
        .group_by(ClaimApproval.claim_id, ClaimApproval.expense_id)
        .subquery()
    )
    rows = (
        reimbursement_db.query(
            ClaimApproval.claim_id,
            ClaimApproval.amount,
        )
        .join(
            latest_at_subq,
            and_(
                ClaimApproval.claim_id == latest_at_subq.c.claim_id,
                ClaimApproval.expense_id == latest_at_subq.c.expense_id,
                ClaimApproval.approved_at == latest_at_subq.c.max_at,
            ),
        )
        .filter(ClaimApproval.status == ClaimApprovalStatus.APPROVED.value)
        .all()
    )

    totals: Dict[int, Decimal] = {}
    for r in rows:
        try:
            amt = Decimal(str(r.amount)) if r.amount is not None else Decimal("0")
        except Exception:
            amt = Decimal("0")
        totals[r.claim_id] = totals.get(r.claim_id, Decimal("0")) + amt
    return totals


def compute_misc_cost_by_work_site(
    sites: List[CompletedWorkSiteRow],
    reimbursement_db: Session,
) -> Dict[int, Decimal]:
    """Return ``{work_site_id: misc_cost}`` for ``sites``."""
    if not sites:
        return {}
    work_site_ids = [s.id for s in sites]
    claim_site_rows = _claim_sites_for_work_sites(reimbursement_db, work_site_ids)
    if not claim_site_rows:
        return {ws_id: Decimal("0") for ws_id in work_site_ids}

    claim_ids = {r.claim_id for r in claim_site_rows}
    totals_by_claim = _total_site_amount_by_claim(reimbursement_db, claim_ids)
    approved_by_claim = _latest_approved_amount_by_claim(reimbursement_db, claim_ids)

    cost_by_ws: Dict[int, Decimal] = {ws_id: Decimal("0") for ws_id in work_site_ids}
    for r in claim_site_rows:
        denom = totals_by_claim.get(r.claim_id, Decimal("0"))
        approved = approved_by_claim.get(r.claim_id, Decimal("0"))
        if denom <= 0 or approved <= 0:
            # No usable apportionment basis, or nothing approved yet.
            continue
        share = Decimal(str(r.amount_site or 0)) / denom
        cost_by_ws[r.work_site_id] = (
            cost_by_ws.get(r.work_site_id, Decimal("0")) + approved * share
        )
    return cost_by_ws
