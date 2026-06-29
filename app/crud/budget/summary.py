"""Step 6 -- Aggregate budget summary (cost breakdown, revenue, money flow).

The summary endpoint is the only one that:
  * Always recomputes the header snapshot before responding (handles edge
    cases where data was touched outside the normal upsert flow).
  * Fetches the FULL bundle (children + projects-refs + employees-refs).
  * Delegates assembly to a single builder, `build_full_budget`.
"""

from sqlalchemy.orm import Session

from app.crud.budget.builders import build_full_budget
from app.crud.budget.data_fetchers import fetch_budget_bundle
from app.crud.budget.helpers import get_active_budget, recompute_budget_snapshot
from app.utils.response import ErrorResponse, SuccessResponse


def get_budget_summary(
    *, budget_id: int, db: Session, employees_db: Session | None = None
):
    """Return the full Step 6 summary, with names enriched from both DBs."""
    budget = get_active_budget(db, budget_id)
    if not budget:
        return ErrorResponse(code=404, message="Budget not found.", success=False)

    recompute_budget_snapshot(db, budget)
    db.commit()
    db.refresh(budget)

    bundle = fetch_budget_bundle(db, budget, employees_db=employees_db)
    return SuccessResponse(
        code=200,
        message="Summary fetched.",
        data=build_full_budget(budget, bundle),
    )
