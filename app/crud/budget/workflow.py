"""Budget workflow transitions (submit / approve / reject).

Status machine (allowed transitions):
    DRAFT     -> SUBMITTED   (submit)
    REJECTED  -> SUBMITTED   (re-submit after fixes)
    SUBMITTED -> APPROVED    (approve)        [pending]
    SUBMITTED -> REJECTED    (reject)         [pending]
    APPROVED  -> ACTIVE / CLOSED              [pending]

Only `submit` is wired right now. The approve / reject helpers will live in
this same module when they're built so the workflow logic stays in one place.
"""

from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.budget.builders import build_full_budget
from app.crud.budget.constants import (
    BudgetApprovalAction,
    BudgetApprovalLevel,
    BudgetApproverRole,
    BudgetStatus,
    BudgetStatusGroup,
)
from app.crud.budget.data_fetchers import fetch_budget_bundle
from app.crud.budget.helpers import get_active_budget, recompute_budget_snapshot
from app.models.model import (
    BudgetApproval,
    BudgetMaterial,
    BudgetMiscCost,
    BudgetPO,
    BudgetTeamMember,
    BudgetVendor,
    Employee,
    ProjectBudget,
)
from app.utils.response import ErrorResponse, SuccessResponse

# Statuses that may transition INTO `SUBMITTED`.
# Sourced from the central constants module.
SUBMITTABLE_STATUSES = BudgetStatusGroup.SUBMITTABLE


# ---------------------------------------------------------------------------
# Pre-submit completeness check
# ---------------------------------------------------------------------------
def _validate_budget_for_submit(db: Session, budget) -> list[str]:
    """Return a list of human-readable issues that block submission.

    Empty list means the budget is OK to submit. We deliberately keep the
    rules light: the wizard already enforces shape, this is the safety net.
    """
    issues: list[str] = []

    if not budget.duration_months or Decimal(budget.duration_months) <= 0:
        issues.append("Budget duration must be greater than zero.")

    # At least one active team member is mandatory.
    team_count = (
        db.query(BudgetTeamMember)
        .filter(
            BudgetTeamMember.budget_id == budget.id,
            BudgetTeamMember.is_active == 1,
        )
        .count()
    )
    if team_count == 0:
        issues.append("Add at least one team member before submission.")

    # At least one revenue source (PO with activities) OR cost source must
    # exist -- otherwise the budget is empty and meaningless to approve.
    has_po = (
        db.query(BudgetPO)
        .filter(BudgetPO.budget_id == budget.id, BudgetPO.is_active == 1)
        .count()
        > 0
    )
    has_vendor = (
        db.query(BudgetVendor)
        .filter(BudgetVendor.budget_id == budget.id, BudgetVendor.is_active == 1)
        .count()
        > 0
    )
    has_material = (
        db.query(BudgetMaterial)
        .filter(
            BudgetMaterial.budget_id == budget.id,
            BudgetMaterial.is_active == 1,
        )
        .count()
        > 0
    )
    has_misc = (
        db.query(BudgetMiscCost)
        .filter(
            BudgetMiscCost.budget_id == budget.id,
            BudgetMiscCost.is_active == 1,
        )
        .count()
        > 0
    )
    if not (has_po or has_vendor or has_material or has_misc):
        issues.append(
            "Add at least one purchase order or cost line before submission."
        )

    return issues


# ---------------------------------------------------------------------------
# Submit
# ---------------------------------------------------------------------------
def submit_budget(
    *,
    budget_id: int,
    db: Session,
    employees_db: Session | None,
    current_user: dict,
):
    """Move a DRAFT / REJECTED budget into SUBMITTED state.

    Steps:
        1. Load budget; reject if missing or not in a submittable status.
        2. Recompute snapshot (in case any child changed since last save).
        3. Run completeness checks; bail out with 400 + list of issues.
        4. Flip status to SUBMITTED, stamp `submitted_at`.
        5. Commit and return the full summary so the UI can land on the
           "submitted" view without an extra fetch.
    """
    budget = get_active_budget(db, budget_id)
    if not budget:
        return ErrorResponse(code=404, message="Budget not found.", success=False)

    if budget.status not in SUBMITTABLE_STATUSES:
        if budget.status == BudgetStatus.SUBMITTED:
            message = "This budget has already been submitted."
        elif budget.status == BudgetStatus.APPROVED:
            message = "This budget has already been approved and cannot be submitted again."
        else:
            message = (
                "This budget cannot be submitted in its current state. "
                "Only draft or rejected budgets can be submitted."
            )
        return ErrorResponse(code=400, message=message, success=False)

    # Always recompute first -- the user might have edited a child row
    # outside the wizard flow (e.g. via API directly).
    recompute_budget_snapshot(db, budget)

    issues = _validate_budget_for_submit(db, budget)
    if issues:
        return ErrorResponse(
            code=400,
            message="Budget cannot be submitted. " + " ".join(issues),
            success=False,
        )

    budget.status = BudgetStatus.SUBMITTED
    budget.submitted_at = func.now()
    budget.submitted_by = current_user.get("employee_id")
    # Clear any prior approval mirror -- a re-submit after rejection (or
    # even after a previous full approve -> reject cycle) starts fresh,
    # and the `budget_approvals` table keeps the full history anyway.
    budget.l1_approved_at = None
    budget.l1_approved_by = None
    budget.approved_at = None
    budget.approved_by = None

    db.commit()
    db.refresh(budget)

    bundle = fetch_budget_bundle(db, budget, employees_db=employees_db)
    return SuccessResponse(
        code=200,
        message="Budget submitted successfully.",
        data=build_full_budget(budget, bundle),
    )


# ---------------------------------------------------------------------------
# Approve / Reject (single entry point)
# ---------------------------------------------------------------------------
# Status transitions intentionally live in code (not the DB) so the rule
# set is testable, diff-able and reviewable in one place. Adding a new
# tier (e.g. CFO_APPROVED) is a matter of extending these maps.
#
# Allowed *source* statuses for each (level, action) combination.
_ALLOWED_TRANSITIONS: dict[tuple[str, str], frozenset[int]] = {
    # OPS (L1 tier) can only act while the budget is still pending review.
    # Once admin has approved (status APPROVED) ops are locked out
    # entirely -- by absence from the allowed set.
    (BudgetApprovalLevel.OPS, BudgetApprovalAction.APPROVE): frozenset(
        {BudgetStatus.SUBMITTED}
    ),
    (BudgetApprovalLevel.OPS, BudgetApprovalAction.REJECT): frozenset(
        {BudgetStatus.SUBMITTED, BudgetStatus.L1_APPROVED}
    ),
    # Admin can approve at any submitted/in-review state (including
    # bypassing OPS), and can reject from any non-terminal state -- this
    # lets them flip approve <-> reject multiple times if needed.
    (BudgetApprovalLevel.ADMIN, BudgetApprovalAction.APPROVE): frozenset(
        {BudgetStatus.SUBMITTED, BudgetStatus.L1_APPROVED}
    ),
    (BudgetApprovalLevel.ADMIN, BudgetApprovalAction.REJECT): frozenset(
        {
            BudgetStatus.SUBMITTED,
            BudgetStatus.L1_APPROVED,
            BudgetStatus.APPROVED,
        }
    ),
}


def _employee_ref(employees_db, employee_id: int | None, role: str | None = None):
    """Build a minimal {id, name, role} ref. Safe for missing employees_db."""
    if employee_id is None:
        return None
    name = ""
    if employees_db is not None:
        emp = (
            employees_db.query(Employee)
            .filter(Employee.employee_id == employee_id)
            .first()
        )
        if emp is not None:
            name = (
                " ".join(
                    p for p in [emp.first_name, emp.middle_name, emp.last_name] if p
                )
                or (emp.short_name or "")
            )
    return {"id": employee_id, "name": name, "role": role}


def act_on_budget_approval(
    *,
    budget_id: int,
    action: int,
    comments: str | None,
    db: Session,
    employees_db,
    current_user: dict,
):
    """Apply an APPROVE or REJECT action by an ops (L1) or admin user.

    Responsibilities (in order):

        1. Resolve the actor's level (L1 / ADMIN) from their role name.
           Anyone else is 403.
        2. Look up the budget; 404 if missing.
        3. Check that the (level, action) is permitted from the current
           status -- this is where the "ops can't change once admin
           approved" rule is enforced (ops simply aren't in the allowed
           source set for any action when status is APPROVED).
        4. Apply the state change:
              * approve  -> bump status (L1_APPROVED / APPROVED) and stamp
                            the matching mirror columns.
              * reject   -> set REJECTED and clear the *downstream* mirror
                            columns so a future re-submit starts clean.
        5. Append an audit row to `budget_approvals` (append-only -- the
           same user can approve / reject / approve again and every flip
           is preserved).
        6. Commit and return a small action summary.
    """
    actor_role = current_user.get("role")
    level = BudgetApproverRole.level_for(actor_role)
    if level is None:
        return ErrorResponse(
            code=403,
            message="You are not authorized to approve or reject budgets.",
            success=False,
        )

    actor_id = current_user.get("employee_id")
    if not actor_id:
        return ErrorResponse(
            code=401,
            message="Authenticated user has no employee id.",
            success=False,
        )

    budget = get_active_budget(db, budget_id)
    if not budget:
        return ErrorResponse(code=404, message="Budget not found.", success=False)

    allowed_sources = _ALLOWED_TRANSITIONS.get((level, action))
    if not allowed_sources or budget.status not in allowed_sources:
        # Tailored messages keep the API self-explanatory.
        if (
            level == BudgetApprovalLevel.OPS
            and budget.status == BudgetStatus.APPROVED
        ):
            message = (
                "This budget has already been approved by an admin and "
                "cannot be changed by ops."
            )
        elif budget.status == BudgetStatus.DRAFT:
            message = "Budget must be submitted before it can be approved or rejected."
        elif budget.status == BudgetStatus.REJECTED:
            message = (
                "Budget is currently rejected. The owner must re-submit "
                "before another approval action can be taken."
            )
        elif budget.status == BudgetStatus.CLOSED:
            message = "This budget is closed and cannot be acted on."
        else:
            message = (
                "This action is not allowed from the budget's current state."
            )
        return ErrorResponse(code=400, message=message, success=False)

    # --- Apply state change ------------------------------------------------
    if action == BudgetApprovalAction.APPROVE:
        if level == BudgetApprovalLevel.OPS:
            budget.status = BudgetStatus.L1_APPROVED
            budget.l1_approved_at = func.now()
            budget.l1_approved_by = actor_id
        else:  # ADMIN
            budget.status = BudgetStatus.APPROVED
            budget.approved_at = func.now()
            budget.approved_by = actor_id
    else:  # REJECT
        budget.status = BudgetStatus.REJECTED
        # Clear *all* downstream mirrors -- a reject wipes the slate so
        # the next re-submit starts pending L1 again. The audit table
        # still has every prior approval row for the full history.
        budget.l1_approved_at = None
        budget.l1_approved_by = None
        budget.approved_at = None
        budget.approved_by = None

    # --- Append audit row (always, never updated in place) -----------------
    approval = BudgetApproval(
        budget_id=budget.id,
        level=level,
        action=action,
        approver_id=actor_id,
        approver_role=actor_role,
        comments=comments,
    )
    db.add(approval)

    db.commit()
    db.refresh(budget)
    db.refresh(approval)

    actor_ref = _employee_ref(employees_db, actor_id, role=actor_role) or {
        "id": actor_id,
        "name": "",
        "role": actor_role,
    }

    verb = BudgetApprovalAction.past_tense(action)
    return SuccessResponse(
        code=200,
        message=f"Budget {verb} successfully.",
        data={
            "budget_id": budget.id,
            "status": budget.status,
            "status_label": BudgetStatus.label(budget.status),
            "level": level,
            "action": action,
            "action_label": BudgetApprovalAction.label(action),
            "acted_at": approval.acted_at,
            "actor": actor_ref,
        },
    )


# ---------------------------------------------------------------------------
# Timeline (GET)
# ---------------------------------------------------------------------------
def get_budget_approval_timeline(
    *,
    budget_id: int,
    db: Session,
    employees_db,
):
    """Return the full creation -> submission -> L1 -> admin timeline.

    Bundles current-state mirror columns (cheap, single row) with the
    append-only audit history so the UI gets one payload covering both
    "where are we now" and "how did we get here".
    """
    budget = get_active_budget(db, budget_id)
    if not budget:
        return ErrorResponse(code=404, message="Budget not found.", success=False)

    history_rows = (
        db.query(BudgetApproval)
        .filter(BudgetApproval.budget_id == budget.id)
        .order_by(BudgetApproval.acted_at.desc(), BudgetApproval.id.desc())
        .all()
    )

    # Bulk-resolve every actor in one query (creator + submitter + each
    # mirror column + every audit row) so no per-row N+1 lookup happens.
    actor_ids: set[int] = set()
    for v in (
        budget.added_by,
        budget.submitted_by,
        budget.l1_approved_by,
        budget.approved_by,
    ):
        if v:
            actor_ids.add(v)
    for row in history_rows:
        if row.approver_id:
            actor_ids.add(row.approver_id)

    actor_map: dict[int, dict] = {}
    if actor_ids and employees_db is not None:
        for emp in (
            employees_db.query(Employee)
            .filter(Employee.employee_id.in_(actor_ids))
            .all()
        ):
            name = (
                " ".join(
                    p for p in [emp.first_name, emp.middle_name, emp.last_name] if p
                )
                or (emp.short_name or "")
            )
            actor_map[emp.employee_id] = {"id": emp.employee_id, "name": name}

    # Resolve the approver role for each workflow level from the audit
    # history -- pick the most recent APPROVE row at that level so the
    # mirror stages (l1_approval / admin_approval) carry the same role
    # string that was recorded when the action happened.
    role_by_level: dict[str, str | None] = {}
    for row in reversed(history_rows):  # oldest first
        if row.action == BudgetApprovalAction.APPROVE and row.level:
            role_by_level[row.level] = row.approver_role

    def _stage(at, by_id, role=None):
        if at is None and by_id is None:
            return {"at": None, "by": None}
        by_ref = actor_map.get(by_id) if by_id else None
        if by_ref:
            by_ref = {**by_ref, "role": role}
        elif by_id:
            by_ref = {"id": by_id, "name": "", "role": role}
        return {"at": at, "by": by_ref}

    history = []
    for row in history_rows:
        actor = actor_map.get(row.approver_id)
        if actor:
            actor = {**actor, "role": row.approver_role}
        elif row.approver_id:
            actor = {"id": row.approver_id, "name": "", "role": row.approver_role}
        history.append(
            {
                "id": row.id,
                "level": row.level,
                "action": row.action,
                "action_label": BudgetApprovalAction.label(row.action),
                "actor": actor,
                "comments": row.comments,
                "acted_at": row.acted_at,
            }
        )

    data = {
        "budget_id": budget.id,
        "status": budget.status,
        "status_label": BudgetStatus.label(budget.status),
        "created": _stage(budget.created_at, budget.added_by),
        "submitted": _stage(budget.submitted_at, budget.submitted_by),
        "l1_approval": _stage(
            budget.l1_approved_at,
            budget.l1_approved_by,
            role=role_by_level.get(BudgetApprovalLevel.OPS),
        ),
        "admin_approval": _stage(
            budget.approved_at,
            budget.approved_by,
            role=role_by_level.get(BudgetApprovalLevel.ADMIN),
        ),
        "history": history,
    }

    return SuccessResponse(
        code=200,
        message="Budget approval timeline fetched successfully.",
        data=data,
    )

