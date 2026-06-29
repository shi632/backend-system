"""Step 2 -- Team members (single flat table).

One row per (budget, role_type, employee). Headcount and per-tier monthly
cost are derived from row counts / sums; nothing about a tier is stored
separately from the rows themselves.
"""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.crud.budget.builders import build_team
from app.crud.budget.constants import RoleType
from app.crud.budget.data_fetchers import (
    fetch_budget_children,
    fetch_employees_refs,
)
from app.crud.budget.helpers import (
    ensure_editable,
    get_active_budget,
    recompute_budget_snapshot,
)
from app.models.model import BudgetTeamMember, Employee
from app.schemas.budget import TeamBulkUpsert
from app.utils.encryption import get_encryption_service
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def upsert_team_members(
    *,
    budget_id: int,
    payload: TeamBulkUpsert,
    db: Session,
    employees_db: Session,
    current_user: dict,
):
    """Replace-style upsert of team rows, scoped to the role tiers in the payload.

    Payload shape:
        {"members": {"head":        {"data": [{"employee_id": <emp_id>,
                                                 "utilisation_percentage": X}, ...]},
                      "circle_head": {...}, "pm": {...},
                      "team_lead":   {...}, "employee":    {...}}}

    Behavior per provided role tier:
      * Existing rows for that role whose employee_id is NOT in the new
        `data` list are soft-deleted.
      * Existing rows for matching employees are updated in place
        (utilisation only -- rate is managed by a separate flow).
      * New employees are inserted.
    Omitted role tiers are left untouched. To clear a tier, send
    `{"<role>": {"data": []}}`. Headcount is derived from `len(data)`.
    """
    employee_id = current_user["employee_id"]

    budget = get_active_budget(db, budget_id)
    err = ensure_editable(budget)
    if err:
        return err

    # Gather provided role blocks: {role_type: TeamRoleBlock}.
    provided: dict[str, object] = {}
    for key, role_type in RoleType.KEY_TO_ROLE.items():
        block = getattr(payload.members, key, None)
        if block is not None:
            provided[role_type] = block

    if not provided:
        # Nothing to do; just return current state.
        children = fetch_budget_children(db, budget.id)
        refs = fetch_employees_refs(
            employees_db,
            employee_ids={m.employee_id for m in children["members"]},
        )
        return SuccessResponse(
            code=200,
            message="No team changes.",
            data=build_team(budget, children["members"], refs),
        )

    # Validate referenced employee_ids exist in employees DB (one query).
    # Dummy rows (employee_id is None) are skipped -- they carry a
    # free-text `name` instead and don't need a master-data lookup.
    all_employee_ids = {
        item.employee_id
        for block in provided.values()
        for item in block.data
        if item.employee_id is not None
    }
    if all_employee_ids:
        found = {
            row[0]
            for row in employees_db.query(Employee.employee_id)
            .filter(Employee.employee_id.in_(all_employee_ids))
            .all()
        }
        missing = all_employee_ids - found
        if missing:
            return ErrorResponse(
                code=400,
                message="One or more selected employees are invalid.",
                success=False,
            )

    # Existing rows for the affected role tiers (both active and
    # soft-deleted), indexed two ways:
    #   * (role, employee_id) -> row    -- for real-employee matching
    #   * row_id              -> row    -- for dummy-row matching (since
    #                                      dummies share employee_id=None
    #                                      and need an explicit identifier)
    #
    # NOTE: We intentionally include inactive rows here. The unique
    # constraint `uq_budget_team_members_budget_role_employee` is on
    # (budget_id, role_type, employee_id) and does NOT consider
    # `is_active`, so re-adding a previously soft-deleted employee in the
    # same role would otherwise raise a duplicate-key error. Matching
    # them lets us reactivate the existing row instead of inserting.
    existing_rows = (
        db.query(BudgetTeamMember)
        .filter(
            BudgetTeamMember.budget_id == budget_id,
            BudgetTeamMember.role_type.in_(provided.keys()),
        )
        .all()
    )
    existing_by_emp_key: dict[tuple[str, int], BudgetTeamMember] = {
        (r.role_type, r.employee_id): r
        for r in existing_rows
        if r.employee_id is not None
    }
    existing_by_row_id: dict[int, BudgetTeamMember] = {
        r.id: r for r in existing_rows
    }

    for role_type, block in provided.items():
        # Track which existing rows the payload still references so we can
        # soft-delete the rest. Real employees keyed by employee_id;
        # dummies keyed by row_id (when echoed back from a previous PUT).
        retained_emp_ids: set[int] = {
            item.employee_id
            for item in block.data
            if item.employee_id is not None
        }
        retained_row_ids: set[int] = {
            item.row_id for item in block.data if item.row_id is not None
        }

        for r in existing_rows:
            if r.role_type != role_type:
                continue
            if r.is_active != 1:
                # Already soft-deleted; leave as-is unless it's matched
                # below for reactivation.
                continue
            if r.employee_id is not None:
                if r.employee_id not in retained_emp_ids:
                    r.is_active = 0
            else:
                # Dummy row: only retained if its id was echoed back.
                if r.id not in retained_row_ids:
                    r.is_active = 0

        # Insert / update.
        enc = get_encryption_service()
        for item in block.data:
            util = (
                Decimal(str(item.utilisation_percentage))
                if item.utilisation_percentage is not None
                else None
            )

            # Resolve the existing row (if any) the payload item refers to.
            row: BudgetTeamMember | None = None
            if item.employee_id is not None:
                row = existing_by_emp_key.get((role_type, item.employee_id))
            elif item.row_id is not None:
                candidate = existing_by_row_id.get(item.row_id)
                # Guard against a row_id that belongs to a different role
                # / different budget / a real employee row.
                if (
                    candidate is not None
                    and candidate.role_type == role_type
                    and candidate.employee_id is None
                ):
                    row = candidate

            # Encrypt CTC only when caller supplied it. Each row gets its own
            # DEK wrapped by the KEK -- matches the employee_salaries pattern.
            ctc_blob = ctc_kek = ctc_dek_wrapped = None
            if item.monthly_ctc is not None:
                dek = enc.generate_dek()
                ctc_dek_wrapped = enc.wrap_dek(dek)
                ctc_blob = enc.encrypt_field(str(item.monthly_ctc), dek)
                ctc_kek = enc.get_kek_key_id()

            if row is not None:
                row.utilisation_percentage = util
                # Reactivate if it was previously soft-deleted -- the
                # payload is re-adding this (role, employee) pair.
                row.is_active = 1
                # Dummy rows can have their label edited; real-employee
                # rows ignore `employee_name` (resolved from the employees DB).
                if row.employee_id is None:
                    row.name = item.employee_name
                if item.monthly_ctc is not None:
                    row.monthly_cost_per_head_enc = ctc_blob
                    row.kek_key_id = ctc_kek
                    row.dek_wrapped = ctc_dek_wrapped
            else:
                db.add(
                    BudgetTeamMember(
                        id=generate_random_digit_id(employees_db),
                        budget_id=budget_id,
                        role_type=role_type,
                        employee_id=item.employee_id,
                        name=item.employee_name if item.employee_id is None else None,
                        monthly_cost_per_head_enc=ctc_blob,
                        kek_key_id=ctc_kek,
                        dek_wrapped=ctc_dek_wrapped,
                        utilisation_percentage=util,
                        added_by=employee_id,
                        is_active=1,
                    )
                )

    db.flush()
    recompute_budget_snapshot(db, budget)
    db.commit()
    db.refresh(budget)

    children = fetch_budget_children(db, budget.id)
    refs = fetch_employees_refs(
        employees_db,
        employee_ids={m.employee_id for m in children["members"]},
    )
    return SuccessResponse(
        code=200,
        message="Team members saved successfully.",
        data=build_team(budget, children["members"], refs),
    )
