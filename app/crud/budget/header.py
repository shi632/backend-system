"""Step 1 -- Budget header CRUD (create / update / get / list / delete)."""

from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.budget.builders import build_budget_header
from app.crud.budget.constants import BudgetStatus
from app.crud.budget.data_fetchers import fetch_employees_refs, fetch_projects_refs
from app.crud.budget.helpers import (
    ensure_editable,
    get_active_budget,
    recompute_budget_snapshot,
)
from app.models.model import (
    BudgetSiteTarget,
    BudgetTeamMember,
    Circle,
    Client,
    Project,
    ProjectBudget,
)
from app.schemas.budget import (
    BudgetCreate,
    BudgetListFilters,
    BudgetListOut,
    BudgetUpdate,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    generate_random_digit_id,
    get_date_range_from_filter,
    search_filter,
)


# ---------------------------------------------------------------------------
# Header-only ref fetch (used by single-row endpoints / list rows)
# ---------------------------------------------------------------------------
def _fetch_header_refs(
    db: Session,
    budgets: list[ProjectBudget],
    employees_db: Session | None = None,
    extra_employee_ids: set[int] | None = None,
) -> dict:
    """Fetch only the references needed to render the header dict.

    Avoids loading children / activities / vendors when callers don't need them.
    `extra_employee_ids` lets single-row callers (e.g. `get_budget`) batch-load
    team-member names in the same employees-DB round trip.
    """
    client_ids = {b.client_id for b in budgets}
    circle_ids = {b.circle_id for b in budgets}
    project_ids = {b.project_id for b in budgets if b.project_id}
    refs = fetch_projects_refs(
        db,
        client_ids=client_ids,
        circle_ids=circle_ids,
        project_ids=project_ids,
    )
    if employees_db is not None:
        emp_ids = {b.added_by for b in budgets} | {
            b.approved_by for b in budgets if b.approved_by
        }
        if extra_employee_ids:
            emp_ids |= {i for i in extra_employee_ids if i}
        refs.update(fetch_employees_refs(employees_db, employee_ids=emp_ids))
    return refs


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------
def create_budget(
    *,
    payload: BudgetCreate,
    db: Session,
    employees_db: Session,
    current_user: dict,
):
    """Create a new budget header (version 1 of a new budget group).

    Validates client / circle / project (project must belong to the client).
    Allocates a single global id used for both `id` and `budget_group_id`.
    """
    employee_id = current_user["employee_id"]

    client = (
        db.query(Client)
        .filter(Client.id == payload.client_id, Client.is_active == 1)
        .first()
    )
    if not client:
        return ErrorResponse(code=400, message="Client not found.", success=False)

    circle = (
        db.query(Circle)
        .filter(Circle.id == payload.circle_id, Circle.is_active == 1)
        .first()
    )
    if not circle:
        return ErrorResponse(code=400, message="Circle not found.", success=False)

    project = (
        db.query(Project)
        .filter(
            Project.id == payload.project_id,
            Project.client_id == payload.client_id,
            Project.is_active == 1,
        )
        .first()
    )
    if not project:
        return ErrorResponse(
            code=400,
            message="Project not found or does not belong to the given client.",
            success=False,
        )

    new_id = generate_random_digit_id(employees_db)

    # `name` is required by the DB but no longer accepted in the create payload
    # -- seed it from the project name so the list view stays readable. Users
    # can rename via the PUT endpoint later.
    budget = ProjectBudget(
        id=new_id,
        budget_group_id=new_id,  # v1: group equals id
        version=1,
        name=project.name,
        project_id=payload.project_id,
        client_id=payload.client_id,
        circle_id=payload.circle_id,
        duration_months=(
            Decimal(str(payload.duration_months))
            if payload.duration_months is not None
            else Decimal("0")
        ),
        start_date=None,
        currency="INR",
        status=BudgetStatus.DRAFT,
        notes=None,
        added_by=employee_id,
        is_active=1,
    )
    db.add(budget)
    db.commit()
    db.refresh(budget)

    refs = _fetch_header_refs(db, [budget], employees_db=employees_db)
    return SuccessResponse(
        code=201,
        message="Budget created successfully.",
        data=build_budget_header(budget, refs),
    )


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------
def update_budget(
    *,
    budget_id: int,
    payload: BudgetUpdate,
    db: Session,
    current_user: dict,
):
    """Patch-style update of header fields. Only mutable while DRAFT/REJECTED."""
    budget = get_active_budget(db, budget_id)
    err = ensure_editable(budget)
    if err:
        return err

    changes = payload.dict(exclude_unset=True)
    if not changes:
        return ErrorResponse(
            code=400, message="No fields supplied for update.", success=False
        )

    if "name" in changes and changes["name"]:
        budget.name = changes["name"]
    if "duration_months" in changes and changes["duration_months"] is not None:
        budget.duration_months = Decimal(str(changes["duration_months"]))
    if "start_date" in changes:
        budget.start_date = changes["start_date"]
    if "notes" in changes:
        budget.notes = changes["notes"]
    if "currency" in changes and changes["currency"]:
        budget.currency = changes["currency"].upper()

    # Duration changes ripple into per-month / per-site totals -- recompute.
    recompute_budget_snapshot(db, budget)
    db.commit()
    db.refresh(budget)

    refs = _fetch_header_refs(db, [budget])
    return SuccessResponse(
        code=200,
        message="Budget updated successfully.",
        data=build_budget_header(budget, refs),
    )


# ---------------------------------------------------------------------------
# Get one
# ---------------------------------------------------------------------------
def get_budget(*, budget_id: int, db: Session, employees_db: Session | None = None):
    """Fetch a single budget header (read-only)."""
    budget = get_active_budget(db, budget_id)
    if not budget:
        return ErrorResponse(code=404, message="Budget not found.", success=False)

    # Step-2 + Step-3 children needed to render `project_team_structure`.
    members = (
        db.query(BudgetTeamMember)
        .filter(
            BudgetTeamMember.budget_id == budget.id,
            BudgetTeamMember.is_active == 1,
        )
        .all()
    )
    site_targets = (
        db.query(BudgetSiteTarget)
        .filter(
            BudgetSiteTarget.budget_id == budget.id,
            BudgetSiteTarget.is_active == 1,
        )
        .all()
    )

    refs = _fetch_header_refs(
        db,
        [budget],
        employees_db=employees_db,
        extra_employee_ids={m.employee_id for m in members if m.employee_id},
    )
    return SuccessResponse(
        code=200,
        message="Budget fetched successfully.",
        data=build_budget_header(
            budget, refs, members=members, site_targets=site_targets
        ),
    )


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------
def list_budgets(*, filters: BudgetListFilters, db: Session):
    """Paginated budget list with server-side filters.

    Reads denormalized snapshot columns -- no child aggregation. References
    (client / project / circle names) are batched once for the whole page.
    """
    q = db.query(ProjectBudget).filter(ProjectBudget.is_active == 1)
    if filters.project_id is not None:
        q = q.filter(ProjectBudget.project_id == filters.project_id)
    if filters.client_id is not None:
        q = q.filter(ProjectBudget.client_id == filters.client_id)
    if filters.circle_id is not None:
        q = q.filter(ProjectBudget.circle_id == filters.circle_id)
    if filters.status:
        q = q.filter(ProjectBudget.status == filters.status)
    if filters.search:
        # `search` matches the budget name as well as any of its joined
        # reference labels (project / client / circle). LEFT OUTER joins
        # keep budgets whose references were soft-deleted or never set --
        # they just won't match on those columns. `distinct()` guards
        # against duplicate rows from the join + the COUNT below.
        q = (
            q.outerjoin(Project, Project.id == ProjectBudget.project_id)
            .outerjoin(Client, Client.id == ProjectBudget.client_id)
            .outerjoin(Circle, Circle.id == ProjectBudget.circle_id)
        )
        q = search_filter(
            q,
            filters.search,
            ProjectBudget.name,
            Project.name,
            Client.company_name,
            Client.display_name,
            Circle.name,
            Circle.code,
        ).distinct()

    # ---- Date filter on created_at -------------------------------------
    # Explicit `from_date` / `to_date` take precedence over the named
    # `date_filter` shortcut. Either bound may be omitted (open-ended).
    # When `is_export=true` is sent without any date filter, default to
    # the current month so an export call can't accidentally pull the
    # entire history table in one shot.
    from_date = filters.from_date
    to_date = filters.to_date
    if from_date is None and to_date is None and filters.date_filter:
        from_date, to_date = get_date_range_from_filter(filters.date_filter)
    if (
        filters.is_export
        and from_date is None
        and to_date is None
        and not filters.date_filter
    ):
        from_date, to_date = get_date_range_from_filter("this_month")
    if from_date is not None:
        q = q.filter(func.date(ProjectBudget.created_at) >= from_date)
    if to_date is not None:
        q = q.filter(func.date(ProjectBudget.created_at) <= to_date)

    # `total` must be computed AFTER all filters are applied, so the
    # pagination metadata reflects the filtered set -- not the table.
    # COUNT(DISTINCT id) is required because the optional joins added by
    # `search` can produce duplicate rows.
    total = (
        q.with_entities(func.count(func.distinct(ProjectBudget.id))).scalar() or 0
    )
    q = q.order_by(ProjectBudget.created_at.desc())
    if filters.is_export:
        # Export branch -- skip pagination, return every matching row. The
        # pagination metadata is normalized to a single page covering the
        # full result set so the client can still rely on the same shape.
        rows = q.all()
        page = 1
        page_size = total
        total_pages = 1
    else:
        page = filters.page
        page_size = filters.page_size
        # Ceiling division; at least 1 page even when the result set is
        # empty so the frontend pager has a sane lower bound to render.
        total_pages = max(1, (total + page_size - 1) // page_size)
        offset = (page - 1) * page_size
        rows = q.offset(offset).limit(page_size).all()
    refs = _fetch_header_refs(db, rows)
    items = [build_budget_header(b, refs) for b in rows]
    return SuccessResponse(
        code=200,
        message="Budgets fetched successfully.",
        data=BudgetListOut(
            page=page,
            page_size=page_size,
            total_count=total,
            total_records=len(items),
            total_pages=total_pages,
            items=items,
        ),
    )


# ---------------------------------------------------------------------------
# Soft delete
# ---------------------------------------------------------------------------
def delete_budget(*, budget_id: int, db: Session):
    """Soft-delete a budget. Allowed in any status as long as it still exists."""
    budget = get_active_budget(db, budget_id)
    if budget is None:
        return ErrorResponse(code=404, message="Budget not found.", success=False)

    budget.is_active = 0
    db.commit()
    return SuccessResponse(
        code=200, message="Budget deleted successfully.", data={"id": budget_id}
    )
