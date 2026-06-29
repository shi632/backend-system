from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.clients import (
    create_client,
    delete_client,
    get_all_clients,
    get_client_by_id,
    update_client,
)
from app.crud.clients.zoho.preview import preview_client_sync_from_zoho
from app.crud.clients.zoho.sync import (
    get_latest_sync_status,
    sync_clients_from_zoho,
)
from app.database.sqlalchemy_models import get_employees_db, get_projects_db
from app.schemas.client import ClientCreate, ClientFilters, ClientSyncRequest
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


# ─── Zoho client (customer) sync ───


@router.get("/sync/zoho/preview", response_model=SuccessResponse)
def preview_client_zoho_sync_route(
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("client", "view")),
):
    """
    Dry-run preview of what `POST /client/sync/zoho` would do.

    Pulls all Zoho customers, classifies each one against current WFMS state,
    and returns a structured breakdown without writing anything:

    - `to_link`         — Zoho contact matched a WFMS row by GST; sync will link & refresh it
    - `already_linked`  — already bridged; sync will just refresh the WFMS row
    - `to_insert`       — no WFMS match; sync will insert a new row
    - `skip_no_gst`     — Zoho contact missing GST (WFMS requires it) → skipped
    - `skip_no_tag`     — Zoho contact missing reporting tag "Onaqt sync = yes" → skipped
    - `conflicts`       — WFMS row's GST matches a Zoho contact but it's already
                          linked to a *different* zoho_contact_id; needs review
    - `unlinked_local`  — active WFMS clients with no Zoho counterpart (informational)

    OAuth must be connected first (see `/vendor/zoho/connection-status`).
    """
    if not current_user.data:
        return current_user
    return preview_client_sync_from_zoho(
        employees_db=employees_db,
        projects_db=projects_db,
    )


@router.post("/sync/zoho", response_model=SuccessResponse)
def sync_client_zoho_route(
    payload: ClientSyncRequest = ClientSyncRequest(),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("client", "edit")),
):
    """
    "Sync Zoho" button on the Clients page. Pulls customer records (with the
    "Onaqt sync = yes" reporting tag + a GST number) from Zoho Books and
    upserts them into WFMS.

    **Body**:
    ```
    { "sync_type": "full" | "incremental" }
    ```
    - `full` (default) — fetches all + soft-deletes linked rows whose Zoho contact disappeared.
    - `incremental` — skips the soft-delete pass.

    Matching strategy: `zoho_contact_id` first, then `gst_number` (first-sync
    bridge). Existing WFMS row IDs are preserved on link — all foreign keys
    stay intact.

    OAuth must be connected first.
    """
    if not current_user.data:
        return current_user
    return sync_clients_from_zoho(
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
        sync_type=payload.sync_type,
    )


@router.get("/sync/zoho/status", response_model=SuccessResponse)
def sync_client_zoho_status_route(
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("client", "view")),
):
    """
    Latest client-sync run status. Use to render a "Last synced 2h ago"
    tile on the Clients page header.
    """
    if not current_user.data:
        return current_user
    return get_latest_sync_status(projects_db)


@router.post("/create", response_model=SuccessResponse)
def create_client_route(
    payload: ClientCreate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("client", "create")),
):
    if not current_user.data:
        return current_user
    return create_client(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/all", response_model=SuccessResponse)
def get_all_clients_route(
    filters: ClientFilters = Depends(),
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("client", "view")),
):
    if not current_user.data:
        return current_user
    return get_all_clients(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        filters=filters.dict(),
    )


@router.get("/{id:int}", response_model=SuccessResponse)
def get_client_by_id_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("client", "view")),
):
    if not current_user.data:
        return current_user
    return get_client_by_id(
        db=db, employees_db=employees_db, current_user=current_user.data, client_id=id
    )


@router.put("/{id:int}", response_model=SuccessResponse)
def update_client_route(
    id: int,
    payload: ClientCreate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("client", "edit")),
):
    if not current_user.data:
        return current_user
    return update_client(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        client_id=id,
    )


@router.delete("/{id:int}", response_model=SuccessResponse)
def delete_client_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("client", "delete")),
):
    if not current_user.data:
        return current_user
    return delete_client(
        db=db, employees_db=employees_db, current_user=current_user.data, client_id=id
    )
