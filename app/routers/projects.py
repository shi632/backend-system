from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.circles import get_circles_by_project_id
from app.crud.projects import (
    assign_circles_to_project,
    assign_client_to_project,
    create_project,
    delete_project,
    get_all_projects,
    get_project_by_id,
    get_projects_by_client_id,
    update_project,
)
from app.crud.projects.zoho.preview import preview_project_sync_from_zoho
from app.crud.projects.zoho.sync import (
    get_latest_sync_status,
    sync_projects_from_zoho,
)
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
)
from app.schemas.projects import (
    AssignCirclesToProject,
    AssignClientToProject,
    ProjectCreate,
    ProjectFilters,
    ProjectSyncRequest,
    ProjectUpdate,
    UtilsFilter,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


# ─── Zoho project (End Customer reporting tag) sync ───


@router.get("/sync/zoho/preview", response_model=SuccessResponse)
def preview_project_zoho_sync_route(
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "view")),
):
    """
    Dry-run preview of what `POST /project/sync/zoho` would do.

    Pulls all options under Zoho's "End Customer" reporting tag and
    classifies each one against current WFMS state. No writes.

    Categories:
    - `to_link`         — Zoho option matched a WFMS project by name; sync will link & refresh it
    - `already_linked`  — already bridged; sync will just refresh the name
    - `to_insert`       — no WFMS match; sync will INSERT with client_id=NULL (admin assigns later)
    - `conflicts`       — WFMS row already linked to a *different* zoho_tag_option_id; needs review
    - `unlinked_local`  — active WFMS projects with no Zoho counterpart (informational)

    OAuth must be connected first (see `/vendor/zoho/connection-status`).
    """
    if not current_user.data:
        return current_user
    return preview_project_sync_from_zoho(
        employees_db=employees_db,
        projects_db=projects_db,
    )


@router.post("/sync/zoho", response_model=SuccessResponse)
def sync_project_zoho_route(
    payload: ProjectSyncRequest = ProjectSyncRequest(),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "edit")),
):
    """
    "Sync Zoho" button on the Projects page. Pulls options under the
    "End Customer" reporting tag and upserts them into WFMS.

    **Body**:
    ```
    { "sync_type": "full" | "incremental" }
    ```
    Both modes are currently additive-only — sync inserts new projects
    and refreshes existing ones, but never deactivates anything. Auto-
    soft-delete is disabled because synthetic IDs make a Zoho rename
    indistinguishable from a delete + new (would risk orphaning POs/bills
    that reference renamed projects). If a Zoho option is truly removed,
    admin deletes the corresponding WFMS project manually via
    DELETE /project/{id}.

    Matching strategy: `zoho_tag_option_id` first, then name (first-sync
    bridge). New projects come in with `client_id = NULL` — admin assigns
    the real client via `POST /project/{id}/assign-client`.

    **FE must enforce preview-before-sync** as a UX guard rail — call
    `GET /project/sync/zoho/preview` first and only enable the sync button
    after admin confirms the preview output.

    OAuth must be connected first.
    """
    if not current_user.data:
        return current_user
    return sync_projects_from_zoho(
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
        sync_type=payload.sync_type,
    )


@router.get("/sync/zoho/status", response_model=SuccessResponse)
def sync_project_zoho_status_route(
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "view")),
):
    """
    Latest project-sync run status. Powers the "Last synced 2h ago" tile
    on the Projects page header.
    """
    if not current_user.data:
        return current_user
    return get_latest_sync_status(projects_db)


@router.post("/{id:int}/assign-client", response_model=SuccessResponse)
def assign_client_to_project_route(
    id: int,
    payload: AssignClientToProject,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "edit")),
):
    """
    Assign a real client to a Zoho-imported project that currently has
    `client_id = NULL`. The ONLY endpoint that can transition a project's
    client_id from NULL to a real value.

    **Body**: `{ "client_id": <int> }`

    Use `GET /project/all?is_pending=true` to list projects awaiting
    assignment. After assignment, the project becomes usable in financial
    workflows (PO/bill/invoice/budget).
    """
    if not current_user.data:
        return current_user
    return assign_client_to_project(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        project_id=id,
        client_id=payload.client_id,
    )


@router.post("/{id:int}/assign-circles", response_model=SuccessResponse)
def assign_circles_to_project_route(
    id: int,
    payload: AssignCirclesToProject,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "edit")),
):
    """
    Set the circle list for a project (replace-set semantics).

    **Body**: `{ "circle_ids": [<int>, ...] }` — non-empty list of circle ids.

    Needed because Zoho-synced projects arrive with NO circles (Zoho's
    reporting tag only carries a name), and `PUT /project/{id}` is locked
    for Zoho-synced rows. This endpoint is the only way to manage circles
    on synced projects, and also works on WFMS-native projects.

    Replace-set means: circles in the payload are inserted or reactivated;
    currently-active circles missing from the payload are soft-deactivated.
    The net result is the project's active circle list becomes exactly
    what was sent.
    """
    if not current_user.data:
        return current_user
    return assign_circles_to_project(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        project_id=id,
        circle_ids=payload.circle_ids,
    )


@router.post("/create", response_model=SuccessResponse)
def create_project_route(
    payload: ProjectCreate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "create")),
):
    if not current_user.data:
        return current_user
    return create_project(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/all", response_model=SuccessResponse)
def get_all_projects_route(
    filters: ProjectFilters = Depends(),
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "view")),
):
    if not current_user.data:
        return current_user
    return get_all_projects(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        filters=filters.dict(),
    )


@router.get("/{id:int}", response_model=SuccessResponse)
def get_project_by_id_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "view")),
):
    if not current_user.data:
        return current_user
    return get_project_by_id(
        db=db, employees_db=employees_db, current_user=current_user.data, project_id=id
    )


@router.put("/{id:int}", response_model=SuccessResponse)
def update_project_route(
    id: int,
    payload: ProjectUpdate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "edit")),
):
    if not current_user.data:
        return current_user
    return update_project(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        project_id=id,
    )


@router.delete("/{id:int}", response_model=SuccessResponse)
def delete_project_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    attedance_db: Session = Depends(get_attendance_db),
    permission: None = Depends(require_permission("project", "delete")),
):
    if not current_user.data:
        return current_user
    return delete_project(
        db=db,
        employees_db=employees_db,
        attendance_db=attedance_db,
        current_user=current_user.data,
        project_id=id,
    )


@router.get("/client/{client_id:int}", response_model=SuccessResponse)
def get_projects_by_client_id_route(
    client_id: int,
    filters: UtilsFilter = Depends(),
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "view")),
):
    if not current_user.data:
        return current_user

    return get_projects_by_client_id(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        client_id=client_id,
        filters=filters.dict(),
    )


@router.get("/circle/{project_id:int}", response_model=SuccessResponse)
def get_circles_by_project_id_route(
    project_id: int,
    filters: UtilsFilter = Depends(),
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("project", "view")),
):
    if not current_user.data:
        return current_user

    return get_circles_by_project_id(
        db=db,
        current_user=current_user.data,
        project_id=project_id,
        filters=filters.dict(),
    )
