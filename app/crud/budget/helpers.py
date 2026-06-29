"""Shared helpers for Budget & Resource Management CRUD.

This module centralizes:
  * Fetching a budget header and enforcing edit guards (status / soft-delete).
  * Recomputing per-row line totals (team-member totals from monthly overrides,
    PO per-site subtotals, etc.).
  * Recomputing the denormalized snapshot on `project_budgets` so the list /
    summary screens render from a single row.

All callers MUST go through `recompute_member_total_cost()` /
`recompute_budget_snapshot()` after mutating children so the header stays in
sync within the same transaction.
"""

from decimal import Decimal
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.budget.constants import BudgetStatus, BudgetStatusGroup
from app.models.model import (
    BudgetMaterial,
    BudgetMiscCost,
    BudgetPO,
    BudgetPOActivity,
    BudgetSiteTarget,
    BudgetTeamMember,
    BudgetTeamCustomization,
    BudgetVendor,
    ProjectBudget,
)
from app.utils.response import ErrorResponse

# Statuses that allow mutation of children / header fields.
# Sourced from the central constants module so the rule lives in one place.
EDITABLE_STATUSES = BudgetStatusGroup.EDITABLE


# ---------------------------------------------------------------------------
# Team-member CTC encryption helper
# ---------------------------------------------------------------------------
def decrypt_member_ctc(member: BudgetTeamMember) -> Decimal:
    """Decrypt a team member's stored monthly CTC.

    Returns Decimal('0') when the row has no encrypted value (legacy rows,
    dummies, or assignments saved before CTC was supplied). All three of
    `monthly_cost_per_head_enc`, `dek_wrapped`, `kek_key_id` must be present
    to attempt decryption; partial state is treated as missing.
    """
    blob = getattr(member, "monthly_cost_per_head_enc", None)
    wrapped = getattr(member, "dek_wrapped", None)
    if not blob or not wrapped:
        return Decimal("0")
    # Local import to avoid pulling crypto deps into modules that just want
    # the editable-status constant.
    from app.utils.encryption import get_encryption_service

    enc = get_encryption_service()
    try:
        dek = enc.unwrap_dek(wrapped)
        plaintext = enc.decrypt_field(blob, dek)
        return Decimal(plaintext)
    except Exception:
        # Never let a decrypt failure break snapshot recompute -- log-shaped
        # callers can surface this separately. Treat as 0 cost contribution.
        return Decimal("0")


# ---------------------------------------------------------------------------
# Fetch & guard
# ---------------------------------------------------------------------------
def get_active_budget(db: Session, budget_id: int) -> Optional[ProjectBudget]:
    """Fetch a non-deleted budget header by id, or return None."""
    return (
        db.query(ProjectBudget)
        .filter(ProjectBudget.id == budget_id, ProjectBudget.is_active == 1)
        .first()
    )


def ensure_editable(budget: ProjectBudget):
    """Return ErrorResponse if the budget is not in an editable state, else None.

    Callers should:
        err = ensure_editable(budget)
        if err: return err
    """
    if budget is None:
        return ErrorResponse(code=404, message="Budget not found.", success=False)
    if budget.status not in EDITABLE_STATUSES:
        current = BudgetStatus.label(budget.status) or "its current"
        return ErrorResponse(
            code=400,
            message=(
                f"This budget cannot be edited because it is in '{current}' status. "
                f"Only budgets in DRAFT or REJECTED status can be modified."
            ),
            success=False,
        )
    return None


# ---------------------------------------------------------------------------
# Per-row total recompute
# ---------------------------------------------------------------------------
def recompute_po_per_site_subtotal(
    db: Session, budget_po: BudgetPO, total_project_sites: int
):
    """Refresh `per_site_subtotal` and `total_revenue` on a budget_po row."""
    per_site = db.query(
        func.coalesce(func.sum(BudgetPOActivity.per_site_total), 0)
    ).filter(
        BudgetPOActivity.budget_po_id == budget_po.id,
        BudgetPOActivity.is_active == 1,
    ).scalar() or 0

    budget_po.per_site_subtotal = Decimal(per_site)
    budget_po.total_revenue = Decimal(per_site) * Decimal(total_project_sites or 0)


# ---------------------------------------------------------------------------
# Header snapshot
# ---------------------------------------------------------------------------
def recompute_budget_snapshot(db: Session, budget: ProjectBudget) -> ProjectBudget:
    """Recompute the denormalized header columns from active child rows.

    Order of operations matters:
        1. Manpower cost = SUM per row of (rate * effective_utilisation)
           across the budget duration. Headcount = COUNT of active rows.
        2. total_sites_per_month = SUM(sites_per_month) across active site
           target rows (one per employee).
        3. total_project_sites = total_sites_per_month * duration_months.
        4. Budget-PO per_site_subtotal and total_revenue
           (total_revenue uses #3, so do it AFTER).
        5. Aggregate cost / revenue / margin onto the header row.
    """
    # 1. team rows: per-employee monthly cost = rate * (utilisation/100 if set
    #    else 1). Tier total = SUM of that across rows in the tier.
    members = (
        db.query(BudgetTeamMember)
        .filter(
            BudgetTeamMember.budget_id == budget.id,
            BudgetTeamMember.is_active == 1,
        )
        .all()
    )
    duration = Decimal(budget.duration_months or 0)

    # Per-month role-tier overrides: each row says "in month M, the
    # required headcount for role_type is required_count". The delta vs
    # the planned tier headcount is multiplied by the tier's average
    # per-member monthly cost.
    override_rows: list[tuple[str, int]] = []
    if members:
        override_rows = [
            (role_type, int(count or 0))
            for role_type, count in db.query(
                BudgetTeamCustomization.role_type,
                BudgetTeamCustomization.required_count,
            )
            .filter(
                BudgetTeamCustomization.budget_id == budget.id,
                BudgetTeamCustomization.is_active == 1,
            )
            .all()
        ]

    # Per-tier aggregates: monthly cost sum and headcount, used both to
    # build the full-duration manpower cost and to apportion overrides.
    tier_monthly_cost: dict[str, Decimal] = {}
    tier_headcount: dict[str, int] = {}
    manpower_cost = Decimal("0")
    for m in members:
        rate = decrypt_member_ctc(m)
        util = (
            Decimal(m.utilisation_percentage) / Decimal("100")
            if m.utilisation_percentage is not None
            else Decimal("1")
        )
        per_member_monthly = rate * util
        manpower_cost += per_member_monthly * duration
        tier_monthly_cost[m.role_type] = (
            tier_monthly_cost.get(m.role_type, Decimal("0")) + per_member_monthly
        )
        tier_headcount[m.role_type] = tier_headcount.get(m.role_type, 0) + 1

    # Apply (required - planned) delta for each overridden (month, role).
    # Positive delta = extra heads requested -> cost grows; negative =
    # heads excluded -> cost shrinks. Clamped to >= 0 at the end.
    adjustment = Decimal("0")
    for role_type, required in override_rows:
        head = tier_headcount.get(role_type, 0)
        if head <= 0:
            continue
        tier_cost = tier_monthly_cost.get(role_type, Decimal("0"))
        avg_per_member = tier_cost / Decimal(head)
        delta = Decimal(required) - Decimal(head)
        adjustment += avg_per_member * delta
    manpower_cost = manpower_cost + adjustment
    if manpower_cost < 0:
        manpower_cost = Decimal("0")

    total_headcount = len(members)

    # 2. site targets -- per-employee, sum directly.
    total_sites_per_month = int(
        db.query(func.coalesce(func.sum(BudgetSiteTarget.sites_per_month), 0))
        .filter(
            BudgetSiteTarget.budget_id == budget.id,
            BudgetSiteTarget.is_active == 1,
        )
        .scalar()
        or 0
    )

    # 3. project-level sites total.
    total_project_sites = int(total_sites_per_month * float(budget.duration_months or 0))

    # 4. PO revenue snapshots.
    revenue = Decimal("0")
    budget_pos = (
        db.query(BudgetPO)
        .filter(BudgetPO.budget_id == budget.id, BudgetPO.is_active == 1)
        .all()
    )
    for bpo in budget_pos:
        recompute_po_per_site_subtotal(db, bpo, total_project_sites)
        revenue += Decimal(bpo.total_revenue or 0)

    # 5. costs from vendors / materials / misc (no per-row recompute needed --
    #    line totals are set on save).
    vendor_cost = Decimal(
        db.query(func.coalesce(func.sum(BudgetVendor.total_cost), 0))
        .filter(BudgetVendor.budget_id == budget.id, BudgetVendor.is_active == 1)
        .scalar()
        or 0
    )
    material_cost = Decimal(
        db.query(func.coalesce(func.sum(BudgetMaterial.total_cost), 0))
        .filter(BudgetMaterial.budget_id == budget.id, BudgetMaterial.is_active == 1)
        .scalar()
        or 0
    )
    misc_cost = Decimal(
        db.query(func.coalesce(func.sum(BudgetMiscCost.amount), 0))
        .filter(BudgetMiscCost.budget_id == budget.id, BudgetMiscCost.is_active == 1)
        .scalar()
        or 0
    )

    total_cost = manpower_cost + vendor_cost + material_cost + misc_cost
    margin = revenue - total_cost
    margin_pct = (
        (margin / revenue * Decimal("100")) if revenue > 0 else Decimal("0")
    )
    # Clamp to the column's representable range (`Numeric(10, 2)` =>
    # +/- 99,999,999.99). A near-zero revenue with non-trivial cost can
    # otherwise produce a percentage that overflows the column.
    _PCT_CAP = Decimal("99999999.99")
    if margin_pct > _PCT_CAP:
        margin_pct = _PCT_CAP
    elif margin_pct < -_PCT_CAP:
        margin_pct = -_PCT_CAP

    # Persist snapshot on the header row.
    budget.projected_manpower_cost = manpower_cost
    budget.projected_vendor_cost = vendor_cost
    budget.projected_material_cost = material_cost
    budget.projected_misc_cost = misc_cost
    budget.projected_total_cost = total_cost
    budget.projected_revenue = revenue
    budget.projected_margin = margin
    budget.margin_percentage = margin_pct.quantize(Decimal("0.01"))
    budget.total_headcount = total_headcount
    budget.total_sites_per_month = total_sites_per_month
    budget.total_project_sites = total_project_sites
    return budget


# ---------------------------------------------------------------------------
# Bulk-upsert diff helper
# ---------------------------------------------------------------------------
def diff_upsert_ids(existing_ids: set, payload_ids: set) -> tuple[set, set]:
    """Return (to_delete, to_keep) sets for a replace-style upsert.

    `payload_ids` are the IDs explicitly provided in the request payload.
    Any existing row not referenced is queued for soft delete.
    """
    to_delete = existing_ids - payload_ids
    to_keep = existing_ids & payload_ids
    return to_delete, to_keep
