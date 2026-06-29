"""Budget & Resource Management API routes.

All endpoints are mounted under `/budget` (see app.main).

Authorization model:
    * Auth dependency: `get_current_user`.
    * Permission dependency: `require_permission("Budget", "<action>")`.
      The feature row must exist in the roles DB for these checks to pass.
"""

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.crud.budget.header import (
    create_budget,
    delete_budget,
    get_budget,
    list_budgets,
    update_budget,
)
from app.crud.budget.misc import upsert_misc_costs
from app.crud.budget.emp_analytics import (
    get_employee_daily_analytics,
    get_employees_budget_analytics,
)
from app.crud.budget.emp_analytics.mobile import (
    get_my_projects,
    get_my_targets,
)
from app.schemas.budget import EmpMobileFilters
from app.crud.budget.scope import upsert_scope
from app.crud.budget.site_targets import upsert_site_targets
from app.crud.budget.summary import get_budget_summary
from app.crud.budget.team import upsert_team_members
from app.crud.budget.team_candidates import list_team_candidates
from app.crud.budget.team_customization import (
    clear_team_customization,
    get_team_customization,
    upsert_team_customization,
)
from app.crud.budget.workflow import (
    act_on_budget_approval,
    get_budget_approval_timeline,
    submit_budget,
)
from app.crud.budget.getters import (
    get_misc as get_misc_step,
    get_project_step,
    get_scope as get_scope_step,
    get_site_targets as get_site_targets_step,
    get_team as get_team_step,
)
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
    get_roles_db,
    get_salary_db,
)
from app.schemas.budget import (
    BudgetApprovalActionIn,
    BudgetCreate,
    BudgetListFilters,
    BudgetMiscBulkUpsert,
    BudgetUpdate,
    EmployeeAnalyticsFilters,
    EmployeeDailyAnalyticsFilters,
    ScopeBulkUpsert,
    ScopeResponse,
    SiteTargetsBulkUpsert,
    SiteTargetsResponse,
    TeamBulkUpsert,
    TeamCandidatesFilters,
    TeamCustomizationUpsert,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


# ===========================================================================
# Step 1 -- Budget header
# ===========================================================================
@router.post("/create", response_model=SuccessResponse)
def create_budget_route(
    payload: BudgetCreate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "create")),
):
    """POST /budget/create -- Create a new budget header (Step 1).

    A budget is always tied to an existing project / client / circle.
    Returns the created budget row including the snapshot fields (all zeros
    at creation time).
    """
    if not current_user.data:
        return current_user
    return create_budget(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.put("/{budget_id:int}", response_model=SuccessResponse)
def update_budget_route(
    budget_id: int,
    payload: BudgetUpdate,
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "edit")),
):
    """PUT /budget/{id} -- Patch header fields (Step 1).

    Only DRAFT / REJECTED budgets are editable. Changing `duration_months`
    triggers a snapshot recompute because per-month totals depend on it.
    """
    if not current_user.data:
        return current_user
    return update_budget(
        budget_id=budget_id,
        payload=payload,
        db=db,
        current_user=current_user.data,
    )


@router.get("/{budget_id:int}", response_model=SuccessResponse)
def get_budget_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id} -- Fetch a single budget header row."""
    if not current_user.data:
        return current_user
    return get_budget(budget_id=budget_id, db=db, employees_db=employees_db)


@router.get("/all", response_model=SuccessResponse)
def list_budgets_route(
    filters: Annotated[BudgetListFilters, Query()],
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/all -- Paginated, filterable list of budgets.

    All query parameters are declared on `BudgetListFilters` so adding a
    new filter is a one-line change to the schema -- the route signature
    stays put.

    Reads denormalized snapshot columns -- no child aggregation done at the
    list endpoint, so this is fast even with many budgets.
    """
    if not current_user.data:
        return current_user
    return list_budgets(filters=filters, db=db)


@router.delete("/{budget_id:int}", response_model=SuccessResponse)
def delete_budget_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "delete")),
):
    """DELETE /budget/{id} -- Soft-delete a budget (any status)."""
    if not current_user.data:
        return current_user
    return delete_budget(budget_id=budget_id, db=db)


@router.get("/{budget_id:int}/project", response_model=SuccessResponse)
def get_project_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/project -- Re-hydrate the Step 1 form on page refresh.

    Returns only the fields the Step 1 form edits (project / client / circle
    + duration / start_date / name / notes / currency) along with the
    resolved names for the three reference ids -- matches the slim shape
    used by the other wizard step GETs.
    """
    if not current_user.data:
        return current_user
    return get_project_step(budget_id=budget_id, db=db)


# ===========================================================================
# Step 2 -- Team
# ===========================================================================
@router.put("/{budget_id:int}/team", response_model=SuccessResponse)
def upsert_team_route(
    budget_id: int,
    payload: TeamBulkUpsert,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "edit")),
):
    """PUT /budget/{id}/team -- Bulk upsert team members (Step 2).

    Replace-style per role tier present in the payload. Omitted role tiers
    are left untouched. Pass `{"<role>": {"data": []}}` to clear a tier.
    Headcount is derived from `len(data)` server-side.
    """
    if not current_user.data:
        return current_user
    return upsert_team_members(
        budget_id=budget_id,
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/{budget_id:int}/team", response_model=SuccessResponse)
def get_team_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/team -- Re-hydrate the Step 2 form on page refresh.

    Response shape mirrors the PUT response so the client can drop it
    straight into the form state with no remapping.
    """
    if not current_user.data:
        return current_user
    return get_team_step(budget_id=budget_id, db=db, employees_db=employees_db)


@router.get("/{budget_id:int}/team/candidates", response_model=SuccessResponse)
async def list_team_candidates_route(
    budget_id: int,
    filters: Annotated[TeamCandidatesFilters, Query()],
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    salary_db: Session = Depends(get_salary_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/team/candidates?role=<key> -- Step 2 picker source.

    Returns employees eligible for the chosen tier (filtered by their
    assigned org role) along with monthly CTC. CTC is masked unless the
    caller holds an active salary-view grant -- same gating used by
    `GET /employee/all`.

    Employees already added to this budget for the same tier are excluded.
    Supports an optional `search` query param for case-insensitive partial
    matching across employee code, name, email, and phone.
    """
    if not current_user.data:
        return current_user
    return await list_team_candidates(
        budget_id=budget_id,
        role_key=filters.role,
        search=filters.search,
        db=db,
        employees_db=employees_db,
        roles_db=roles_db,
        salary_db=salary_db,
        current_user=current_user.data,
    )


@router.post("/{budget_id:int}/team/customization", response_model=SuccessResponse)
def upsert_team_customization_route(
    budget_id: int,
    payload: TeamCustomizationUpsert,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "edit")),
):
    """POST /budget/{id}/team/customization -- Customize a month's role-tier headcount.

    Body: ``{"month": 2, "team": [{"role_type": "employee", "count": 3}]}``.
    The ``count`` is the REQUIRED headcount for that role in the selected
    month -- lower than the planned tier headcount means heads excluded
    (cost decreases), equal means no change, higher means extra heads
    added (cost increases). Recomputes the budget snapshot in the same
    transaction.
    """
    if not current_user.data:
        return current_user
    return upsert_team_customization(
        budget_id=budget_id,
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.delete("/{budget_id:int}/team/customization", response_model=SuccessResponse)
def clear_team_customization_route(
    budget_id: int,
    payload: TeamCustomizationUpsert,
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "edit")),
):
    """DELETE /budget/{id}/team/customization -- Drop a month's role-tier customization.

    Body shape matches the POST endpoint so the frontend can use the same
    form. Soft-deletes the customization rows (audit trail preserved) so
    the listed roles fall back to the planned tier headcount for that
    month, then recomputes the snapshot.
    """
    if not current_user.data:
        return current_user
    return clear_team_customization(
        budget_id=budget_id,
        payload=payload,
        db=db,
        current_user=current_user.data,
    )


@router.get("/{budget_id:int}/team/customization", response_model=SuccessResponse)
def get_team_customization_route(
    budget_id: int,
    month: int | None = Query(
        None,
        ge=1,
        description=(
            "Optional 1-based month index to filter the result to a single "
            "month. Omit to receive every month within the budget duration."
        ),
    ),
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/team/customization -- Effective team composition per month."""
    if not current_user.data:
        return current_user
    return get_team_customization(
        budget_id=budget_id, db=db, employees_db=employees_db, month=month
    )


# ===========================================================================
# Employee analytics (per-month roll-up across budgets)
# ===========================================================================
@router.get("/emp/analytics", response_model=SuccessResponse)
def employees_budget_analytics_route(
    filters: Annotated[EmployeeAnalyticsFilters, Query()],
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Resource Analytics", "view")),
):
    """GET /budget/emp/analytics -- Paginated, per-employee monthly roll-up.

    One item per employee added to any budget active in the requested
    month. When the same employee is in multiple budgets/projects, their
    revenue/sites/efficiency are merged and the touched projects/circles
    are returned as arrays. See `get_employees_budget_analytics` for the
    full shape and formulas.
    """
    if not current_user.data:
        return current_user
    return get_employees_budget_analytics(
        filters=filters,
        db=db,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


# ===========================================================================
# Employee analytics -- per-day drill-down for a single employee
# ===========================================================================
@router.get("/emp/analytics/daily", response_model=SuccessResponse)
def employee_daily_analytics_route(
    filters: Annotated[EmployeeDailyAnalyticsFilters, Query()],
    db: Session = Depends(get_projects_db),    employees_db: Session = Depends(get_employees_db),    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Resource Analytics", "view")),
):
    """GET /budget/emp/analytics/daily -- per-day activity for one employee.

    Drill-down from the `/emp/analytics` row: for the given
    `employee_id` and `month` (YYYY-MM, defaults to current), returns one
    item per day with working hours, the work sites and activities they
    touched, and a derived `attendance_status` bucket
    (`full_day` / `half_day` / `absent`).
    """
    if not current_user.data:
        return current_user
    return get_employee_daily_analytics(
        filters=filters,
        db=db,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


# ===========================================================================
# Mobile dashboard -- "My Targets" + "Projects" tabs (logged-in employee)
# ===========================================================================
@router.get("/emp/my-targets", response_model=SuccessResponse)
def my_targets_route(
    filters: Annotated[EmpMobileFilters, Query()],
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /budget/emp/my-targets -- the mobile "My Targets" tab.

    Per-employee monthly KPIs for the logged-in user: revenue and sites
    achievement, active days (target 22), hours worked (target 176),
    efficiency, an overall status badge and their reporting manager /
    designation. Defaults to the current month; pass `?month=YYYY-MM`.
    Auth only -- every employee can read their own targets.
    """
    if not current_user.data:
        return current_user
    return get_my_targets(
        filters=filters,
        db=db,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.get("/emp/my-projects", response_model=SuccessResponse)
def my_projects_route(
    filters: Annotated[EmpMobileFilters, Query()],
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /budget/emp/my-projects -- the mobile "Projects" tab.

    One card per project (per active budget) the logged-in user is on this
    month: project name, client, circle/location, a sites and revenue
    achievement block and a status badge. Defaults to the current month;
    pass `?month=YYYY-MM`. Auth only -- own data.
    """
    if not current_user.data:
        return current_user
    return get_my_projects(
        filters=filters,
        db=db,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


# ===========================================================================
# Step 3 -- Site targets (per employee) + POs (with activities) -- merged
# ===========================================================================
@router.put("/{budget_id:int}/site-targets", response_model=SiteTargetsResponse)
def upsert_site_targets_route(
    budget_id: int,
    payload: SiteTargetsBulkUpsert,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "edit")),
):
    """PUT /budget/{id}/site-targets -- Save site targets + PO scope in one shot.

    Payload:
        {
          "site_targets": [{"employee_id": <id>, "sites_per_month": <n>}, ...],
          "pos": [{"po_id": <id>,
                   "activities": [{"activity_id": <id>,
                                   "quantity": <n>}, ...]}, ...]
        }

    `site_targets` MUST list every active team member of this budget exactly
    once. PO + activity rows are upserted by natural key
    (`(budget_id, po_id)` and `(budget_po_id, activity_id)`); rows omitted
    from the payload are soft-deleted.

    Activity rates are NOT supplied by the client -- they are looked up from
    `po_type_activities.amount` (joined via `po_types`) and snapshotted onto
    the budget at save time, so historical budgets stay stable when the
    master rate-card changes later.
    """
    if not current_user.data:
        return current_user
    return upsert_site_targets(
        budget_id=budget_id,
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/{budget_id:int}/site-targets", response_model=SiteTargetsResponse)
def get_site_targets_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/site-targets -- Re-hydrate Step 3 on page refresh."""
    if not current_user.data:
        return current_user
    return get_site_targets_step(
        budget_id=budget_id, db=db, employees_db=employees_db
    )


# ===========================================================================
# Step 4 -- Project scope: vendors + materials (merged)
# ===========================================================================
@router.put("/{budget_id:int}/scope", response_model=ScopeResponse)
def upsert_scope_route(
    budget_id: int,
    payload: ScopeBulkUpsert,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "edit")),
):
    """PUT /budget/{id}/scope -- Save vendor + material scope in one shot.

    Payload:
        {
          "vendors": [{"vendor_id": <id?>, "vendor_name": <str?>,
                       "vendor_type": <str>, "rate": <n>,
                       "number_of_sites": <n>}, ...],
          "materials": [{"item_name": <str>, "unit": <str>,
                         "quantity": <n>, "unit_cost": <n>}, ...]
        }

    Each vendor row is either an EXISTING master vendor (`vendor_id` set)
    or a NEW free-text vendor (`vendor_name` set, `vendor_id` NULL). The
    server infers which case applies from `vendor_id` -- the client does
    NOT send an `is_existing` flag. Free-text vendors are stored only on
    the budget row; we do NOT create rows in the Zoho-synced Vendor master.

    Materials follow the same pattern via `material_id`: send the inventory
    master id to reference an existing item (name/unit/unit_cost optional --
    snapshotted from the master), or omit it and provide item_name + unit +
    unit_cost for a free-text new line.

    Replace-all semantics: every existing vendor + material row of this
    budget is soft-deleted on each save and the payload is inserted fresh.
    """
    if not current_user.data:
        return current_user
    return upsert_scope(
        budget_id=budget_id,
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/{budget_id:int}/scope", response_model=ScopeResponse)
def get_scope_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/scope -- Re-hydrate Step 4 (vendors + materials)."""
    if not current_user.data:
        return current_user
    return get_scope_step(budget_id=budget_id, db=db, employees_db=employees_db)


# ===========================================================================
# Step 5 -- Misc costs
# ===========================================================================
@router.put("/{budget_id:int}/misc", response_model=SuccessResponse)
def upsert_misc_route(
    budget_id: int,
    payload: BudgetMiscBulkUpsert,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "edit")),
):
    """PUT /budget/{id}/misc -- Bulk upsert miscellaneous costs (Step 5)."""
    if not current_user.data:
        return current_user
    return upsert_misc_costs(
        budget_id=budget_id,
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/{budget_id:int}/misc", response_model=SuccessResponse)
def get_misc_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/misc -- Re-hydrate Step 5 (misc costs)."""
    if not current_user.data:
        return current_user
    return get_misc_step(budget_id=budget_id, db=db, employees_db=employees_db)


# ===========================================================================
# Step 6 -- Summary
# ===========================================================================
@router.get("/{budget_id:int}/summary", response_model=SuccessResponse)
def get_summary_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/summary -- Full Step 6 summary.

    Always recomputes header snapshot before returning, so the response
    reflects the latest state of all child rows. Use this for the final
    review screen and the money-flow / cost-breakdown widgets.
    """
    if not current_user.data:
        return current_user
    return get_budget_summary(budget_id=budget_id, db=db)


# ===========================================================================
# Workflow -- Submit
# ===========================================================================
@router.post("/{budget_id:int}/submit", response_model=SuccessResponse)
def submit_budget_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "edit")),
):
    """POST /budget/{id}/submit -- Submit a DRAFT/REJECTED budget for approval.

    Recomputes totals, runs completeness checks (team present, at least one
    cost or revenue line, valid duration & start date), then flips the status
    to SUBMITTED and stamps `submitted_at`. Returns the full Step 6 summary
    so the UI can show the post-submit review screen without an extra call.
    """
    if not current_user.data:
        return current_user
    return submit_budget(
        budget_id=budget_id,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


# ===========================================================================
# Workflow -- Approve / Reject + Timeline
# ===========================================================================
@router.post("/{budget_id:int}/action", response_model=SuccessResponse)
def approve_budget_route(
    budget_id: int,
    payload: BudgetApprovalActionIn,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "approve")),
):
    """POST /budget/{id}/action -- Approve or reject a submitted budget.

    Single endpoint for both actions: the body's `action` is either
    `APPROVE` or `REJECT`. The acting user's tier (L1 / ADMIN) is
    derived from their role on the server side -- ops users grant L1
    approval, admin users grant final approval (and may bypass L1).

    Rules enforced server-side:
        * Only ops or admin roles may call this endpoint.
        * Once an admin has approved, ops cannot make further changes.
        * Either role can flip between approve and reject as many times
          as needed; every flip is recorded in `budget_approvals`.
    """
    if not current_user.data:
        return current_user
    return act_on_budget_approval(
        budget_id=budget_id,
        action=payload.action,
        comments=payload.comments,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/{budget_id:int}/approvals", response_model=SuccessResponse)
def budget_approval_timeline_route(
    budget_id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Plan & WBS", "view")),
):
    """GET /budget/{id}/approvals -- Full approval timeline.

    Returns the four-stage progress (created, submitted, L1 approval,
    admin approval) along with the append-only history of every
    approve / reject event so the UI can render a complete audit trail.
    """
    if not current_user.data:
        return current_user
    return get_budget_approval_timeline(
        budget_id=budget_id,
        db=db,
        employees_db=employees_db,
    )
