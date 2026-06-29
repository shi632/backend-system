"""Step 3 builders -- site targets, POs, and combined typed response."""

import math
from typing import Optional

from app.crud.budget.constants import RoleType
from app.models.model import (
    Activity,
    BudgetPO,
    BudgetPOActivity,
    BudgetSiteTarget,
    BudgetTeamMember,
    BudgetTeamCustomization,
    Employee,
    POTypeActivity,
    ProjectBudget,
    PurchaseOrder,
)
from app.schemas.budget import (
    BudgetPOLegacyOut,
    MonthlyAvailability,
    MonthlyTeamMember,
    POActivityLegacyOut,
    POPurchaseOrderRef,
    POsLegacyOut,
    SiteTargetLegacyItemOut,
    SiteTargetOut,
    SiteTargetsData,
    SiteTargetsLegacyOut,
    SiteTargetsPOActivityOut,
    SiteTargetsPOOut,
    SiteTargetsPurchaseOrderRef,
)

from ._helpers import _employee_name, _ref, _to_float


# ---------------------------------------------------------------------------
# Step 3.1 -- Site targets (legacy slim shapes used by build_full_budget)
# ---------------------------------------------------------------------------
def build_site_target(
    target: BudgetSiteTarget,
    refs: dict | None = None,
) -> dict:
    refs = refs or {}
    emp: Optional[Employee] = (
        _ref(refs, "employees", target.employee_id)
        if target.employee_id
        else None
    )
    return SiteTargetLegacyItemOut(
        id=target.id,
        employee_id=target.employee_id,
        employee_name=_employee_name(emp),
        sites_per_month=target.sites_per_month or 0,
    )


def build_site_targets(
    budget: ProjectBudget,
    targets: list[BudgetSiteTarget],
    refs: dict | None = None,
) -> SiteTargetsLegacyOut:
    return SiteTargetsLegacyOut(
        budget_id=budget.id,
        total_sites_per_month=budget.total_sites_per_month or 0,
        total_project_sites=budget.total_project_sites or 0,
        site_targets=[build_site_target(t, refs) for t in targets],
    )


# ---------------------------------------------------------------------------
# Step 3.2 -- POs + activities (legacy slim shapes)
# ---------------------------------------------------------------------------
def _resolve_pta_activity_id(a: BudgetPOActivity, refs: dict) -> Optional[int]:
    """Resolve underlying `activity_id` via the `po_type_activities` map."""
    pta_map = refs.get("po_type_activities") or {}
    pta: Optional[POTypeActivity] = pta_map.get(a.po_activity_id)
    return pta.activity_id if pta is not None else None


def build_po_activity(a: BudgetPOActivity, refs: dict) -> POActivityLegacyOut:
    activity_id = _resolve_pta_activity_id(a, refs)
    activity: Optional[Activity] = (
        _ref(refs, "activities", activity_id) if activity_id else None
    )
    return POActivityLegacyOut(
        id=a.id,
        po_activity_id=a.po_activity_id,
        activity_id=activity_id,
        activity_name=activity.name if activity else None,
        quantity=a.quantity,
        rate_per_activity=_to_float(a.rate_per_activity),
        per_site_total=_to_float(a.per_site_total),
    )


def build_budget_po(
    bpo: BudgetPO,
    activities: list[BudgetPOActivity],
    refs: dict,
) -> BudgetPOLegacyOut:
    po: Optional[PurchaseOrder] = _ref(refs, "purchase_orders", bpo.purchase_order_id)
    return BudgetPOLegacyOut(
        id=bpo.id,
        purchase_order=POPurchaseOrderRef(
            id=bpo.purchase_order_id,
            po_number=po.po_number if po else None,
            po_date=po.po_date.isoformat() if (po and po.po_date) else None,
        ),
        per_site_subtotal=_to_float(bpo.per_site_subtotal),
        total_revenue=_to_float(bpo.total_revenue),
        activities=[build_po_activity(a, refs) for a in activities],
    )


def build_pos(
    budget: ProjectBudget,
    budget_pos: list[BudgetPO],
    activities_by_po: dict[int, list[BudgetPOActivity]],
    refs: dict,
) -> POsLegacyOut:
    return POsLegacyOut(
        budget_id=budget.id,
        projected_revenue=_to_float(budget.projected_revenue),
        total_project_sites=budget.total_project_sites or 0,
        pos=[
            build_budget_po(p, activities_by_po.get(p.id, []), refs)
            for p in budget_pos
        ],
    )


# ---------------------------------------------------------------------------
# Step 3 -- Combined site targets + POs response (typed -> SiteTargetsData)
# ---------------------------------------------------------------------------
# Role hierarchy used to sort the site-target grid top-down. Index = rank;
# unknown / missing role falls to the bottom.
_ROLE_ORDER: list[str] = list(RoleType.KEY_TO_ROLE.values())


def _role_block(role_type: str | None) -> dict | None:
    """Return the `{key, label}` block for a team-member role, or None."""
    if not role_type:
        return None
    return {
        "key": RoleType.ROLE_TO_KEY.get(role_type),
        "label": role_type,
    }


def _role_rank(role_type: str | None) -> int:
    """Sort key: hierarchy index, or large sentinel for unknown roles."""
    if not role_type:
        return len(_ROLE_ORDER)
    try:
        return _ROLE_ORDER.index(role_type)
    except ValueError:
        return len(_ROLE_ORDER)


def _sort_by_role(rows: list[SiteTargetOut]) -> list[SiteTargetOut]:
    """Stable sort by role hierarchy (head -> employee), then by employee_id.

    Dummy / placeholder rows (no `employee_id`) sort after real employees
    within the same role tier, ordered by their `row_id` for stability.
    """
    return sorted(
        rows,
        key=lambda r: (
            _role_rank((r.role or {}).get("label") if r.role else None),
            0 if r.employee_id is not None else 1,
            r.employee_id if r.employee_id is not None else (r.row_id or 0),
        ),
    )


def _build_site_target_out(
    target: BudgetSiteTarget,
    refs: dict,
    role_type: str | None = None,
    row_id: int | None = None,
    *,
    member: BudgetTeamMember | None = None,
) -> SiteTargetOut:
    """Build a SiteTargetOut for a saved target row.

    When `member` is provided, dummy / placeholder rows (employee_id is
    None) surface the team-member label / role; otherwise the row is
    treated as a real-employee target and the name is resolved from the
    employees DB.
    """
    if member is not None and member.employee_id is None:
        return SiteTargetOut(
            id=target.id,
            row_id=row_id if row_id is not None else member.id,
            employee_id=None,
            employee_name=member.name or None,
            is_dummy=True,
            role=_role_block(role_type or member.role_type),
            sites_per_month=target.sites_per_month or 0,
        )
    emp: Optional[Employee] = _ref(refs, "employees", target.employee_id)
    return SiteTargetOut(
        id=target.id,
        row_id=row_id,
        employee_id=target.employee_id,
        employee_name=_employee_name(emp),
        is_dummy=False,
        role=_role_block(role_type),
        sites_per_month=target.sites_per_month or 0,
    )


def _build_po_activity_out(
    a: BudgetPOActivity, refs: dict
) -> SiteTargetsPOActivityOut:
    activity_id = _resolve_pta_activity_id(a, refs)
    activity: Optional[Activity] = (
        _ref(refs, "activities", activity_id) if activity_id else None
    )
    return SiteTargetsPOActivityOut(
        id=a.id,
        po_activity_id=a.po_activity_id,
        activity_id=activity_id,
        activity_name=activity.name if activity else None,
        quantity=a.quantity or 0,
        rate_per_activity=_to_float(a.rate_per_activity),
        per_site_total=_to_float(a.per_site_total),
    )


def _build_po_out(
    bpo: BudgetPO,
    activities: list[BudgetPOActivity],
    refs: dict,
) -> SiteTargetsPOOut:
    po: Optional[PurchaseOrder] = _ref(refs, "purchase_orders", bpo.purchase_order_id)
    return SiteTargetsPOOut(
        id=bpo.id,
        purchase_order=SiteTargetsPurchaseOrderRef(
            id=bpo.purchase_order_id,
            po_number=po.po_number if po else None,
            po_date=po.po_date.isoformat() if (po and po.po_date) else None,
        ),
        per_site_subtotal=_to_float(bpo.per_site_subtotal),
        total_revenue=_to_float(bpo.total_revenue),
        activities=[_build_po_activity_out(a, refs) for a in activities],
    )


def build_site_targets_response(
    budget: ProjectBudget,
    site_targets: list[BudgetSiteTarget],
    budget_pos: list[BudgetPO],
    activities_by_po: dict[int, list[BudgetPOActivity]],
    refs: dict,
    members: list[BudgetTeamMember] | None = None,
    customizations: list[BudgetTeamCustomization] | None = None,
) -> SiteTargetsData:
    """Build the typed Step-3 response payload (site_targets + pos).

    When `members` is provided, every active team member is reflected in the
    `site_targets` list -- existing saved rows pass through unchanged, and
    members without a saved row get a placeholder entry (`id=None`,
    `sites_per_month=0`) so the frontend grid is fully populated on first
    load (Step 3 enforces one row per team member anyway).
    """
    targets_by_member = {
        t.budget_team_member_id: t for t in site_targets
    }
    role_by_emp: dict[int, str] = {}
    if members:
        for m in members:
            # Dummy / placeholder rows have no employee_id; their role is
            # carried per-member below (we still build a row for them).
            if m.employee_id is None:
                continue
            # First-seen role wins if a member somehow appears twice.
            role_by_emp.setdefault(m.employee_id, m.role_type)

    if members:
        ordered: list[SiteTargetOut] = []
        # Dedupe by (employee_id, role_type) so an employee assigned to
        # multiple role tiers (e.g. Circle Head + Team Lead) produces one
        # row per tier instead of being collapsed under a single role.
        # Dummy / placeholder members have no employee_id, so they are
        # keyed by their team-member `id` instead -- each dummy row gets
        # its own site-target entry.
        seen: set[tuple[str, object]] = set()
        seen_member_ids: set[int] = set()
        for m in members:
            if m.employee_id is None:
                key = ("dummy", m.id)
            else:
                key = ("emp", (m.employee_id, m.role_type))
            if key in seen:
                continue
            seen.add(key)
            seen_member_ids.add(m.id)

            existing = targets_by_member.get(m.id)
            if m.employee_id is None:
                # Dummy / placeholder team member -- now persistable.
                if existing is not None:
                    ordered.append(
                        _build_site_target_out(
                            existing, refs, m.role_type, row_id=m.id, member=m
                        )
                    )
                else:
                    ordered.append(
                        SiteTargetOut(
                            id=None,
                            row_id=m.id,
                            employee_id=None,
                            employee_name=m.name or None,
                            is_dummy=True,
                            role=_role_block(m.role_type),
                            sites_per_month=0,
                        )
                    )
                continue

            if existing is not None:
                ordered.append(
                    _build_site_target_out(
                        existing, refs, m.role_type, row_id=m.id, member=m
                    )
                )
            else:
                emp: Optional[Employee] = _ref(refs, "employees", m.employee_id)
                ordered.append(
                    SiteTargetOut(
                        id=None,
                        row_id=m.id,
                        employee_id=m.employee_id,
                        employee_name=_employee_name(emp),
                        is_dummy=False,
                        role=_role_block(m.role_type),
                        sites_per_month=0,
                    )
                )
        # Defensive: surface any orphan saved-target rows whose member was
        # removed (shouldn't happen given Step-3 validation, but don't hide it).
        for t in site_targets:
            if t.budget_team_member_id not in seen_member_ids:
                ordered.append(
                    _build_site_target_out(
                        t, refs, None, row_id=t.budget_team_member_id
                    )
                )
        site_targets_out = _sort_by_role(ordered)
    else:
        site_targets_out = [
            _build_site_target_out(
                t,
                refs,
                role_by_emp.get(t.employee_id) if t.employee_id else None,
                row_id=t.budget_team_member_id,
            )
            for t in site_targets
        ]
        site_targets_out = _sort_by_role(site_targets_out)

    return SiteTargetsData(
        budget_id=budget.id,
        duration=float(budget.duration_months or 0),
        total_sites_per_month=budget.total_sites_per_month or 0,
        total_project_sites=budget.total_project_sites or 0,
        projected_revenue=_to_float(budget.projected_revenue),
        site_targets=site_targets_out,
        monthly_availability=_build_monthly_availability(
            budget, members or [], customizations or [], refs
        ),
        pos=[
            _build_po_out(p, activities_by_po.get(p.id, []), refs)
            for p in budget_pos
        ],
    )


def _build_monthly_availability(
    budget: ProjectBudget,
    members: list[BudgetTeamMember],
    customizations: list[BudgetTeamCustomization],
    refs: dict,
) -> list[MonthlyAvailability]:
    """For each month in the budget, list the team members on the roster.

    Overrides are stored as ``(month, role_type, required_count)`` rows.
    For each role tier we pick the first ``required_count`` planned
    members (sorted by id) so the response stays deterministic. If
    ``required_count`` exceeds the planned tier headcount, the extras are
    rendered as placeholder rows (no employee_id) so the UI can flag
    "extra hire needed". With zero overrides this returns the full team
    for every month.
    """
    duration = float(budget.duration_months or 0)
    if not members or duration <= 0:
        return []

    max_month = max(1, math.ceil(duration))

    # month_index -> role_type -> required_count
    overrides_by_month: dict[int, dict[str, int]] = {}
    for ex in customizations:
        overrides_by_month.setdefault(ex.month_index, {})[ex.role_type] = (
            int(ex.required_count or 0)
        )

    # Stable order per tier so picks are deterministic.
    members_by_role: dict[str, list[BudgetTeamMember]] = {}
    for mem in members:
        members_by_role.setdefault(mem.role_type, []).append(mem)
    for tier in members_by_role.values():
        tier.sort(key=lambda m: m.id)

    def _entry(member: BudgetTeamMember) -> MonthlyTeamMember:
        # Dummy / placeholder rows carry no employee_id; show the free-text
        # label stored on the row so the UI still renders a name chip.
        if member.employee_id is None:
            return MonthlyTeamMember(
                employee_id=None,
                employee_name=member.name or None,
                role_type=member.role_type,
            )
        emp: Optional[Employee] = _ref(refs, "employees", member.employee_id)
        return MonthlyTeamMember(
            employee_id=member.employee_id,
            employee_name=_employee_name(emp),
            role_type=member.role_type,
        )

    def _extra_placeholder(role_type: str) -> MonthlyTeamMember:
        # Synthetic entry for an additional head this month does not yet
        # have a real assignee for.
        return MonthlyTeamMember(
            employee_id=None,
            employee_name="Extra (to be hired)",
            role_type=role_type,
        )

    months: list[MonthlyAvailability] = []
    for m in range(1, max_month + 1):
        overrides = overrides_by_month.get(m, {})
        roster: list[MonthlyTeamMember] = []
        for role_type, tier in members_by_role.items():
            required = overrides.get(role_type, len(tier))
            if required <= 0:
                continue
            take = min(required, len(tier))
            roster.extend(_entry(mem) for mem in tier[:take])
            if required > len(tier):
                roster.extend(
                    _extra_placeholder(role_type)
                    for _ in range(required - len(tier))
                )
        months.append(
            MonthlyAvailability(
                month=m,
                headcount=len(roster),
                employees=roster,
            )
        )
    return months
