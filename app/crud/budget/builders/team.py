"""Step 2 builders -- team rows + per-role aggregation."""

from decimal import Decimal
from typing import Optional

from app.crud.budget.constants import RoleType
from app.models.model import BudgetTeamMember, Employee, ProjectBudget
from app.schemas.budget import (
    TeamMemberRowOut,
    TeamMembersByRoleOut,
    TeamOut,
    TeamRoleBlockOut,
)

from ._helpers import _employee_name, _ref, _to_float


def _build_team_role_block(
    role_type: str,
    rows: list[BudgetTeamMember],
    duration_months,
    refs: dict | None = None,
) -> TeamRoleBlockOut:
    """Build the per-role response block from this tier's rows.

    Each row's `monthly_ctc` is decrypted server-side and returned in the
    response. The picker is already RBAC gated, so we do not re-check the
    Redis salary-view grant here.
    """
    # Lazy import to avoid circular dependency between
    # app.crud.budget.helpers and app.crud.budget.builders.
    from app.crud.budget.helpers import decrypt_member_ctc

    refs = refs or {}
    duration = Decimal(str(duration_months or 0))
    monthly_cost_total = Decimal("0")
    data: list[TeamMemberRowOut] = []
    for r in rows:
        rate = decrypt_member_ctc(r)
        util_pct = (
            float(r.utilisation_percentage)
            if r.utilisation_percentage is not None
            else None
        )
        util_factor = (
            Decimal(r.utilisation_percentage) / Decimal("100")
            if r.utilisation_percentage is not None
            else Decimal("1")
        )
        monthly_cost_total += rate * util_factor
        # Real employee -> resolve name from the employees DB.
        # Dummy / placeholder row -> use the free-text label stored on
        # the row itself; `is_dummy` lets the UI render a different chip.
        if r.employee_id is not None:
            display_name = _employee_name(_ref(refs, "employees", r.employee_id)) or ""
            is_dummy = False
        else:
            display_name = r.name or ""
            is_dummy = True
        data.append(
            TeamMemberRowOut(
                row_id=r.id,
                employee_id=r.employee_id,
                name=display_name,
                is_dummy=is_dummy,
                monthly_ctc=_to_float(rate),
                utilisation_percentage=util_pct,
            )
        )
    total_cost = monthly_cost_total * duration
    return TeamRoleBlockOut(
        role_type=role_type,
        headcount=len(rows),
        monthly_cost_total=_to_float(monthly_cost_total),
        duration_months=_to_float(duration_months),
        total_cost=_to_float(total_cost),
        data=data,
    )


def build_team(
    budget: ProjectBudget,
    members: list[BudgetTeamMember],
    refs: dict | None = None,
) -> TeamOut:
    rows_by_role: dict[str, list[BudgetTeamMember]] = {}
    for m in members:
        rows_by_role.setdefault(m.role_type, []).append(m)

    # Always emit every role key so the response shape is stable -- empty
    # tiers come back as a zero-headcount block with `data: []` rather than
    # being omitted. The frontend can rely on `members.<role>` existing.
    blocks_by_key: dict[str, TeamRoleBlockOut] = {}
    for key, role_type in RoleType.KEY_TO_ROLE.items():
        rows = rows_by_role.get(role_type, [])
        blocks_by_key[key] = _build_team_role_block(
            role_type, rows, budget.duration_months, refs
        )
    return TeamOut(
        budget_id=budget.id,
        total_headcount=budget.total_headcount or 0,
        projected_manpower_cost=_to_float(budget.projected_manpower_cost),
        members=TeamMembersByRoleOut(**blocks_by_key),
    )
