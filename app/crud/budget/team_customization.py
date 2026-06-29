"""Step 2b -- per-month team role-tier customization.

By default each month uses the planned tier headcount stored under
``budget_team_members``. A row in ``budget_team_customizations`` says
"in month M, the required headcount for ``role_type`` is
``required_count``" -- the manpower-cost recompute then deducts (or adds)
``(required_count - tier_headcount) * avg_per_role_monthly_cost`` for
that month. So ``count`` can be lower than the planned headcount (heads
excluded), equal (no change), or higher (extra heads added to cost).

Endpoints (mounted under ``/budget/{id}``):

    POST   /team/customization   -- upsert per-month role customizations
    DELETE /team/customization   -- clear per-month role customizations
    GET    /team/customization   -- read the effective team per month

Payload shape (POST/DELETE)::

    {"month": 1, "team": [{"role_type": "delivery_head", "count": 1}]}
"""

import math
from collections import defaultdict

from sqlalchemy.orm import Session

from app.crud.budget.constants import RoleType
from app.crud.budget.helpers import (
    ensure_editable,
    get_active_budget,
    recompute_budget_snapshot,
)
from app.models.model import (
    BudgetTeamCustomization,
    BudgetTeamMember,
)
from app.schemas.budget import (
    TeamCustomizationClearOut,
    TeamCustomizationListOut,
    TeamCustomizationMonthOut,
    TeamCustomizationRoleItem,
    TeamCustomizationRoleOut,
    TeamCustomizationUpsert,
    TeamCustomizationUpsertOut,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _max_month(budget) -> int:
    """Number of months the budget covers, rounded up so a 2.5-month budget
    still allows month_index=3."""
    return max(1, math.ceil(float(budget.duration_months or 0)))


def _validate_month(month: int, budget) -> ErrorResponse | None:
    """Reject month values outside the budget's duration window."""
    cap = _max_month(budget)
    if month < 1 or month > cap:
        duration = float(budget.duration_months or 0)
        if cap == 1:
            msg = (
                f"This budget is only {duration:g} month long, so the "
                f"selected month {month} is out of range. Pick month 1."
            )
        else:
            msg = (
                f"Selected month {month} is outside this budget's "
                f"duration ({duration:g} months). Pick a month between "
                f"1 and {cap}."
            )
        return ErrorResponse(code=400, message=msg, success=False)
    return None


def _role_headcount(db: Session, budget_id: int) -> dict[str, int]:
    """role_type -> active headcount in this budget."""
    rows = (
        db.query(BudgetTeamMember.role_type, BudgetTeamMember.id)
        .filter(
            BudgetTeamMember.budget_id == budget_id,
            BudgetTeamMember.is_active == 1,
        )
        .all()
    )
    counts: dict[str, int] = defaultdict(int)
    for role_type, _ in rows:
        counts[role_type] += 1
    return dict(counts)


# ---------------------------------------------------------------------------
# Mutations
# ---------------------------------------------------------------------------
def upsert_team_customization(
    *,
    budget_id: int,
    payload: TeamCustomizationUpsert,
    db: Session,
    employees_db: Session,
    current_user: dict,
):
    """Upsert customization rows for ``(month, role_type)``. Latest count wins."""
    actor_id = current_user["employee_id"]

    budget = get_active_budget(db, budget_id)
    err = ensure_editable(budget)
    if err:
        return err

    err = _validate_month(payload.month, budget)
    if err:
        return err

    # No upper-bound check on count: a month can require MORE heads than
    # the planned tier headcount (extra cost) or fewer (heads excluded).
    # We still require the role tier to exist in the budget so the
    # average per-member cost can be computed.
    headcount = _role_headcount(db, budget_id)
    missing_role = [
        item.role_type
        for item in payload.team
        if headcount.get(item.role_type, 0) == 0
    ]
    if missing_role:
        return ErrorResponse(
            code=400,
            message=(
                "These role tiers have no planned members in this "
                f"budget: {', '.join(missing_role)}. Add at least one "
                "member to the tier before customizing its monthly headcount."
            ),
            success=False,
        )

    role_types = [item.role_type for item in payload.team]
    existing = (
        db.query(BudgetTeamCustomization)
        .filter(
            BudgetTeamCustomization.budget_id == budget_id,
            BudgetTeamCustomization.month_index == payload.month,
            BudgetTeamCustomization.role_type.in_(role_types),
        )
        .all()
    )
    existing_by_role: dict[str, BudgetTeamCustomization] = {
        e.role_type: e for e in existing
    }

    for item in payload.team:
        row = existing_by_role.get(item.role_type)
        if row is not None:
            row.is_active = 1
            row.required_count = item.count
            row.added_by = actor_id
            continue
        db.add(
            BudgetTeamCustomization(
                id=generate_random_digit_id(employees_db),
                budget_id=budget_id,
                role_type=item.role_type,
                required_count=item.count,
                month_index=payload.month,
                added_by=actor_id,
                is_active=1,
            )
        )

    db.flush()
    recompute_budget_snapshot(db, budget)
    db.commit()
    db.refresh(budget)
    return SuccessResponse(
        code=200,
        message="Team customization saved for the selected month.",
        data=TeamCustomizationUpsertOut(
            budget_id=budget_id,
            month=payload.month,
            customized=payload.team,
            projected_manpower_cost=float(budget.projected_manpower_cost or 0),
        ),
    )


def clear_team_customization(
    *,
    budget_id: int,
    payload: TeamCustomizationUpsert,
    db: Session,
    current_user: dict,
):
    """Soft-delete customization rows so the listed roles fall back to the
    planned tier headcount for that month."""
    budget = get_active_budget(db, budget_id)
    err = ensure_editable(budget)
    if err:
        return err

    err = _validate_month(payload.month, budget)
    if err:
        return err

    role_types = [item.role_type for item in payload.team]
    affected = (
        db.query(BudgetTeamCustomization)
        .filter(
            BudgetTeamCustomization.budget_id == budget_id,
            BudgetTeamCustomization.month_index == payload.month,
            BudgetTeamCustomization.role_type.in_(role_types),
            BudgetTeamCustomization.is_active == 1,
        )
        .all()
    )
    if not affected:
        return SuccessResponse(
            code=200,
            message="No matching customizations to clear.",
            data=TeamCustomizationClearOut(
                budget_id=budget_id,
                month=payload.month,
                cleared=[],
                projected_manpower_cost=float(budget.projected_manpower_cost or 0),
            ),
        )

    cleared_payload: list[TeamCustomizationRoleItem] = []
    for row in affected:
        cleared_payload.append(
            TeamCustomizationRoleItem(
                role_type=row.role_type, count=row.required_count or 0
            )
        )
        row.is_active = 0

    db.flush()
    recompute_budget_snapshot(db, budget)
    db.commit()
    db.refresh(budget)
    return SuccessResponse(
        code=200,
        message="Team customization cleared for the selected month.",
        data=TeamCustomizationClearOut(
            budget_id=budget_id,
            month=payload.month,
            cleared=cleared_payload,
            projected_manpower_cost=float(budget.projected_manpower_cost or 0),
        ),
    )


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------
def get_team_customization(
    *,
    budget_id: int,
    db: Session,
    employees_db: Session,  # kept for router parity; not used.
    month: int | None = None,
):
    """Return the effective per-month team composition for a budget.

    Always lists every role tier that has at least one planned team
    member, for every month within the budget duration. When an active
    customization exists for a (month, role) pair, the row carries the
    customization's ``id`` and the customized ``count``; otherwise ``id``
    is None and ``count`` is the planned tier headcount.

    ``month`` (optional) restricts the result to a single month index.
    """
    del employees_db  # no employee lookup needed anymore.

    budget = get_active_budget(db, budget_id)
    if budget is None:
        return ErrorResponse(code=404, message="Budget not found.", success=False)

    cap = _max_month(budget)
    if month is not None:
        err = _validate_month(month, budget)
        if err:
            return err

    # Planned headcount per role tier (active members only). This is the
    # default count for any month that has no customization row.
    planned = _role_headcount(db, budget_id)

    # Stable role ordering: follow RoleType so the UI always renders
    # tiers head -> circle_head -> pm -> team_lead -> employee.
    role_order = [
        RoleType.DELIVERY_HEAD,
        RoleType.CIRCLE_HEAD,
        RoleType.PROJECT_MANAGER,
        RoleType.TEAM_LEAD,
        RoleType.EMPLOYEE,
    ]
    ordered_roles = [r for r in role_order if planned.get(r, 0) > 0]
    # Defensive: include any non-canonical role types present in the data
    # so they aren't silently dropped from the response.
    for r in planned:
        if r not in ordered_roles:
            ordered_roles.append(r)

    # Pull customizations for the requested window in a single query.
    q = db.query(BudgetTeamCustomization).filter(
        BudgetTeamCustomization.budget_id == budget_id,
        BudgetTeamCustomization.is_active == 1,
    )
    if month is not None:
        q = q.filter(BudgetTeamCustomization.month_index == month)
    customizations = q.all()
    by_month: dict[int, dict[str, BudgetTeamCustomization]] = defaultdict(dict)
    for ex in customizations:
        by_month[ex.month_index][ex.role_type] = ex

    month_range = [month] if month is not None else list(range(1, cap + 1))
    months: list[TeamCustomizationMonthOut] = []
    for m in month_range:
        per_month = by_month.get(m, {})
        team_rows: list[TeamCustomizationRoleOut] = []
        for role_type in ordered_roles:
            override = per_month.get(role_type)
            if override is not None:
                count = int(override.required_count or 0)
                row_id: int | None = override.id
            else:
                count = planned.get(role_type, 0)
                row_id = None
            team_rows.append(
                TeamCustomizationRoleOut(
                    id=row_id,
                    role_type=role_type,
                    role_key=RoleType.ROLE_TO_KEY.get(role_type),
                    count=count,
                )
            )
        months.append(TeamCustomizationMonthOut(month=m, team=team_rows))

    return SuccessResponse(
        code=200,
        message="Team composition fetched successfully.",
        data=TeamCustomizationListOut(
            budget_id=budget_id,
            duration_months=float(budget.duration_months or 0),
            max_month=cap,
            months=months,
        ),
    )
