"""Wizard step GET endpoints — return the saved state for one step.

When the user refreshes mid-wizard, the client calls the GET that mirrors
the PUT they would use to save the same step. The response shape is
identical to the PUT response on success, so the form re-hydrates with
zero remapping.

Each getter is a thin wrapper:
    1. Load the budget (404 if missing).
    2. Fetch its children + ref maps via `fetch_budget_bundle`.
    3. Hand off to the existing builder for that step.
"""

from sqlalchemy.orm import Session

from app.crud.budget.builders import (
    build_budget_step1,
    build_misc,
    build_scope_response,
    build_site_targets_response,
    build_team,
)
from app.crud.budget.data_fetchers import fetch_budget_bundle, fetch_projects_refs
from app.crud.budget.helpers import get_active_budget
from app.utils.response import ErrorResponse, SuccessResponse


def _load(db: Session, employees_db: Session, budget_id: int):
    """Common preamble: budget + bundle, or ErrorResponse on 404.

    Returns either `(budget, bundle)` or `(None, ErrorResponse)` — callers
    short-circuit on the second tuple element.
    """
    budget = get_active_budget(db, budget_id)
    if budget is None:
        return None, ErrorResponse(code=404, message="Budget not found.", success=False)
    bundle = fetch_budget_bundle(db, budget, employees_db=employees_db)
    return budget, bundle


def get_project_step(*, budget_id: int, db: Session):
    """Step 1 read: project / client / circle + duration / start_date.

    Slimmer than `GET /budget/{id}` -- skips the bundle fetch entirely and
    only resolves the three reference names. Cheap, single round-trip to
    the projects DB.
    """
    budget = get_active_budget(db, budget_id)
    if budget is None:
        return ErrorResponse(code=404, message="Budget not found.", success=False)
    refs = fetch_projects_refs(
        db,
        client_ids=[budget.client_id] if budget.client_id else [],
        circle_ids=[budget.circle_id] if budget.circle_id else [],
        project_ids=[budget.project_id] if budget.project_id else [],
    )
    return SuccessResponse(
        code=200,
        message="Project details fetched successfully.",
        data=build_budget_step1(budget, refs),
    )


def get_team(*, budget_id: int, db: Session, employees_db: Session):
    """Step 2 read: team members grouped by role tier."""
    budget, bundle_or_err = _load(db, employees_db, budget_id)
    if budget is None:
        return bundle_or_err
    return SuccessResponse(
        code=200,
        message="Team details fetched successfully.",
        data=build_team(
            budget,
            bundle_or_err["children"]["members"],
            bundle_or_err["refs"],
        ),
    )


def get_site_targets(*, budget_id: int, db: Session, employees_db: Session):
    """Step 3 read: site targets + POs (typed `SiteTargetsResponse.data`)."""
    budget, bundle_or_err = _load(db, employees_db, budget_id)
    if budget is None:
        return bundle_or_err
    children = bundle_or_err["children"]
    return SuccessResponse(
        code=200,
        message="Site targets fetched successfully.",
        data=build_site_targets_response(
            budget,
            children["site_targets"],
            children["budget_pos"],
            children["activities_by_po"],
            bundle_or_err["refs"],
            members=children["members"],
            customizations=children.get("team_customizations", []),
        ),
    )


def get_scope(*, budget_id: int, db: Session, employees_db: Session):
    """Step 4 read: vendor + material scope (typed `ScopeResponse.data`)."""
    budget, bundle_or_err = _load(db, employees_db, budget_id)
    if budget is None:
        return bundle_or_err
    children = bundle_or_err["children"]
    return SuccessResponse(
        code=200,
        message="Project scope fetched successfully.",
        data=build_scope_response(
            budget,
            children["vendors"],
            children["materials"],
            bundle_or_err["refs"],
        ),
    )


def get_misc(*, budget_id: int, db: Session, employees_db: Session):
    """Step 5 read: miscellaneous cost line items."""
    budget, bundle_or_err = _load(db, employees_db, budget_id)
    if budget is None:
        return bundle_or_err
    return SuccessResponse(
        code=200,
        message="Miscellaneous costs fetched successfully.",
        data=build_misc(budget, bundle_or_err["children"]["misc"]),
    )
