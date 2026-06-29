"""Step 5 -- Miscellaneous cost CRUD."""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.crud.budget.builders import build_misc
from app.crud.budget.data_fetchers import fetch_budget_children
from app.crud.budget.helpers import (
    diff_upsert_ids,
    ensure_editable,
    get_active_budget,
    recompute_budget_snapshot,
)
from app.models.model import BudgetMiscCost
from app.schemas.budget import BudgetMiscBulkUpsert
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def upsert_misc_costs(
    *,
    budget_id: int,
    payload: BudgetMiscBulkUpsert,
    db: Session,
    employees_db: Session,
    current_user: dict,
):
    """Replace-style bulk upsert for miscellaneous cost lines."""
    employee_id = current_user["employee_id"]

    budget = get_active_budget(db, budget_id)
    err = ensure_editable(budget)
    if err:
        return err

    existing_rows = (
        db.query(BudgetMiscCost)
        .filter(
            BudgetMiscCost.budget_id == budget_id,
            BudgetMiscCost.is_active == 1,
        )
        .all()
    )
    existing_by_id = {r.id: r for r in existing_rows}

    payload_ids = {it.id for it in payload.items if it.id is not None}
    unknown = payload_ids - existing_by_id.keys()
    if unknown:
        # An id can be "unknown" for three reasons: it never existed, it
        # was soft-deleted, or it belongs to a *different* budget. Tell
        # the client which case it is so they don't have to guess --
        # the wrong-budget case in particular is otherwise invisible.
        cross_budget = {
            r.id: r.budget_id
            for r in db.query(BudgetMiscCost)
            .filter(BudgetMiscCost.id.in_(unknown))
            .all()
        }
        wrong_budget = {
            i: bid for i, bid in cross_budget.items() if bid != budget_id
        }
        if wrong_budget:
            details = ", ".join(
                f"{i} belongs to budget {bid}" for i, bid in wrong_budget.items()
            )
            message = (
                "One or more items do not belong to this budget: "
                + details
                + ". Please refresh and try again."
            )
        else:
            missing = sorted(unknown - cross_budget.keys())
            if missing:
                message = (
                    "One or more items could not be found (likely deleted): "
                    + ", ".join(str(i) for i in missing)
                    + ". Please refresh and try again."
                )
            else:
                message = (
                    "One or more items could not be updated. Please refresh and try again."
                )
        return ErrorResponse(code=400, message=message, success=False)

    to_delete, _ = diff_upsert_ids(existing_by_id.keys(), payload_ids)
    for dead_id in to_delete:
        existing_by_id[dead_id].is_active = 0

    for it in payload.items:
        if it.id is not None:
            row = existing_by_id[it.id]
            row.description = it.description
            row.remarks = it.remarks
            row.amount = Decimal(str(it.amount))
        else:
            db.add(
                BudgetMiscCost(
                    id=generate_random_digit_id(employees_db),
                    budget_id=budget_id,
                    description=it.description,
                    remarks=it.remarks,
                    amount=Decimal(str(it.amount)),
                    added_by=employee_id,
                    is_active=1,
                )
            )

    db.flush()
    recompute_budget_snapshot(db, budget)
    db.commit()
    db.refresh(budget)

    children = fetch_budget_children(db, budget.id)
    return SuccessResponse(
        code=200,
        message="Miscellaneous costs saved successfully.",
        data=build_misc(budget, children["misc"]),
    )
