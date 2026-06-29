from app.schemas.projects import UtilsFilter
from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from app.crud.po import (
    assign_types_activities_to_po,
    create_purchase_order,
    delete_purchase_order,
    get_all_purchase_orders,
    get_purchase_order_by_id,
    get_purchase_orders_by_project_id,
    update_purchase_order,
)
from app.crud.po.approvals import approve_po
from app.crud.po.po_bulk import get_bulk_upload_columns as get_po_bulk_upload_columns
from app.crud.po.po_bulk import (
    import_bulk_po,
    preview_bulk_po,
    validate_po_uploaded_file,
)
from app.crud.po.zoho.preview import preview_po_sync_from_zoho
from app.crud.po.zoho.sync import (
    get_latest_sync_status,
    sync_pos_from_zoho,
)
from app.crud.po.zoho.vendor_preview import preview_vendor_po_sync_from_zoho
from app.crud.po.zoho.vendor_sync import (
    get_latest_vendor_sync_status,
    sync_vendor_pos_from_zoho,
)
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
)
from app.schemas.purchase_order import (
    AssignTypesActivitiesToPO,
    POApprovalRequest,
    POBulkImport,
    POBulkPreview,
    POSyncRequest,
    PurchaseOrderCreate,
    PurchaseOrderFilters,
    PurchaseOrderUpdate,
    VendorPOSyncRequest,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import ErrorResponse, SuccessResponse

router = APIRouter()


# ─── Zoho PO (Sales Order) sync ───


@router.get("/sync/zoho/preview", response_model=SuccessResponse)
def preview_po_zoho_sync_route(
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "view")),
):
    """
    Dry-run preview of what `POST /po/sync/zoho` would do.

    Pulls every Zoho Sales Order, classifies each against current WFMS
    state, and returns a structured breakdown without writing anything.

    Categories:
    - `to_link`         — Zoho SO matched a WFMS PO by po_number; sync will link & refresh it
    - `already_linked`  — already bridged; sync will refresh header + circle
    - `to_insert`       — no WFMS match; sync will INSERT a new PO
    - `conflicts`       — WFMS PO's po_number matches a SO but is already linked to a different SO
    - `pending_client`  — SO's customer is not yet linked in WFMS (run client sync first)
    - `pending_project` — SO's "End Customer" tag option not yet linked (run project sync first)
    - `pending_circle`  — SO's "Circle" tag option doesn't match any WFMS circle code/name
    - `no_tag`          — SO is missing the "Onaqt sync = yes" tag → excluded from sync
    - `unlinked_local`  — active WFMS POs with no Zoho counterpart (informational only)

    OAuth must be connected first (see `/vendor/zoho/connection-status`).
    """
    if not current_user.data:
        return current_user
    return preview_po_sync_from_zoho(
        employees_db=employees_db,
        projects_db=projects_db,
    )


@router.post("/sync/zoho", response_model=SuccessResponse)
def sync_po_zoho_route(
    payload: POSyncRequest = POSyncRequest(),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "edit")),
):
    """
    "Sync Zoho" button on the PO page. Pulls Sales Orders (with the
    "Onaqt sync = yes" reporting tag) from Zoho Books and upserts them
    into WFMS.

    **Body**:
    ```
    { "sync_type": "full" | "incremental" }
    ```
    Both modes behave the same right now — sync is additive-only (no auto-
    soft-delete). If a Zoho SO is truly removed, admin deletes the
    corresponding WFMS PO manually via DELETE /po/{id} (allowed only when
    not linked, i.e. on still-WFMS-native rows).

    Matching strategy: `zoho_salesorder_id` first, then `po_number ==
    salesorder_number` (first-sync bridge). Existing WFMS PO IDs are
    preserved on link — all vendor bills / work site references stay intact.

    Required Zoho setup per SO:
    - Customer (header field, must be a synced WFMS client)
    - "End Customer" reporting tag (must be a synced WFMS project)
    - "Circle" reporting tag (option matches a WFMS circle code/name)
    - "Onaqt sync = yes" reporting tag (eligibility filter)

    Types and activities are NOT touched by sync — admin assigns them via
    `POST /po/{id}/assign-types-activities` (mirrors update_po's logic).

    **FE must enforce preview-before-sync** as a UX guard rail — call
    `GET /po/sync/zoho/preview` first and only enable the sync button
    after admin confirms the preview output.

    OAuth must be connected first.
    """
    if not current_user.data:
        return current_user
    return sync_pos_from_zoho(
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
        sync_type=payload.sync_type,
    )


@router.get("/sync/zoho/status", response_model=SuccessResponse)
def sync_po_zoho_status_route(
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "view")),
):
    """
    Latest PO sync run status. Powers the 'Last synced 2h ago' tile on
    the PO page header.
    """
    if not current_user.data:
        return current_user
    return get_latest_sync_status(projects_db)


# ─── Zoho Vendor PO (Zoho Purchase Order) sync ───


@router.get("/vendor/sync/zoho/preview", response_model=SuccessResponse)
def preview_vendor_po_zoho_sync_route(
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Purchase order", "view")),
):
    """
    Dry-run preview of what `POST /po/vendor/sync/zoho` would do.

    Pulls every Zoho Purchase Order, classifies each against current WFMS
    state, and returns a structured breakdown without writing anything.

    Categories:
    - `to_link`         — Zoho PO matched a WFMS vendor PO by po_number; sync will link & refresh it
    - `already_linked`  — already bridged; sync will refresh header + circle
    - `to_insert`       — no WFMS match; sync will INSERT a new vendor PO
    - `conflicts`       — WFMS vendor PO's po_number matches a Zoho PO but it's already linked to a different one
    - `pending_vendor`  — Zoho PO's vendor isn't a synced WFMS vendor (run vendor sync first)
    - `pending_project` — Zoho PO's "End Customer" tag option isn't a synced WFMS project (run project sync first)
    - `pending_circle`  — Zoho PO's "Circle" tag option doesn't match any WFMS circle code/name
    - `no_tag`          — Zoho PO is missing the "Onaqt sync = yes" tag → excluded from sync
    - `unlinked_local`  — active WFMS vendor POs with no Zoho counterpart (informational only)

    OAuth must be connected first (see `/vendor/zoho/connection-status`).
    """
    if not current_user.data:
        return current_user
    return preview_vendor_po_sync_from_zoho(
        employees_db=employees_db,
        projects_db=projects_db,
    )


@router.post("/vendor/sync/zoho", response_model=SuccessResponse)
def sync_vendor_po_zoho_route(
    payload: VendorPOSyncRequest = VendorPOSyncRequest(),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Purchase order", "edit")),
):
    """
    "Sync Zoho" button on the Vendor PO page. Pulls Zoho Purchase Orders
    (with the "Onaqt sync = yes" reporting tag) and upserts them into
    WFMS as vendor PO rows in the `purchase_orders` table.

    A vendor PO row has `vendor_id` set and `client_id` NULL (vs. a
    client PO row which is the opposite). DB CHECK constraint enforces
    exactly one of the two.

    **Body**:
    ```
    { "sync_type": "full" | "incremental" }
    ```
    Both modes behave the same right now — sync is additive-only.

    Matching strategy: `zoho_purchaseorder_id` first, then `po_number ==
    purchaseorder_number` (first-sync bridge). Only matches against existing
    VENDOR PO rows — never bridges by name to a client PO row.

    Required Zoho setup per PO:
    - Vendor (header field; must be a synced WFMS vendor — `vendors.zoho_contact_id`)
    - "End Customer" reporting tag (must be a synced WFMS project)
    - "Circle" reporting tag (option matches a WFMS circle code/name)
    - "Onaqt sync = yes" reporting tag (eligibility filter)

    Types and activities are assigned in WFMS via the SAME endpoint as
    client POs: `POST /po/{id}/assign-types-activities` — director enters
    the vendor-side (lower) amounts there.

    OAuth must be connected first.
    """
    if not current_user.data:
        return current_user
    return sync_vendor_pos_from_zoho(
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
        sync_type=payload.sync_type,
    )


@router.get("/vendor/sync/zoho/status", response_model=SuccessResponse)
def sync_vendor_po_zoho_status_route(
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Purchase order", "view")),
):
    """
    Latest vendor PO sync run status. Powers the 'Last synced 2h ago'
    tile on the Vendor PO page header.
    """
    if not current_user.data:
        return current_user
    return get_latest_vendor_sync_status(projects_db)


@router.post("/{id:int}/assign-types-activities", response_model=SuccessResponse)
def assign_types_activities_route(
    id: int,
    payload: AssignTypesActivitiesToPO,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "edit")),
):
    """
    Set the type-activity tree on a PO (replace-set semantics).

    **Body**: `{ "types": [{ "type_id": <int>, "activities": [{ "activity_id": <int>, "amount": <float?> }, ...] }, ...] }`

    Mirrors the types/activities portion of `update_po` exactly — old
    POType + POTypeActivity rows are soft-deactivated, fresh rows are
    inserted from the payload.

    Allowed on BOTH Zoho-synced and WFMS-native POs. Types and activities
    are always WFMS-managed (Zoho has no equivalent concept), so this
    endpoint is the only path on synced POs (where PUT /po/{id} is locked).
    """
    if not current_user.data:
        return current_user
    return assign_types_activities_to_po(
        payload=payload,
        db=db,
        employee_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
        po_id=id,
    )


@router.post("/create", response_model=SuccessResponse)
def create_po_route(
    payload: PurchaseOrderCreate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "create")),
):
    """
    POST /create API endpoint to create a new purchase order.

    Receives purchase order details and creates a new PO in the database.
    Requires authentication and database dependencies.

    Args:
        payload (PurchaseOrderCreate): The purchase order details.

    Returns:
        SuccessResponse: If PO is created successfully.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return create_purchase_order(
        payload=payload,
        db=db,
        employee_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.put("/{id:int}", response_model=SuccessResponse)
def update_po_route(
    id: int,
    payload: PurchaseOrderUpdate,
    action: int = None,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "edit")),
):
    """
    PUT /{id} API endpoint to update an existing purchase order.

    Receives updated purchase order details and updates the PO in the database.
    Optionally approve the PO after updating by passing action=1 query parameter.
    Requires authentication and database dependencies.

    Args:
        id (int): The ID of the purchase order to update.
        payload (PurchaseOrderUpdate): The updated purchase order details.
        action (int, optional): Action to perform after update. Use 1 to approve.
                               Only finance/admin users can approve.

    Returns:
        SuccessResponse: If PO is updated successfully (and optionally approved).
        OR
        ErrorResponse: If authentication fails or user data is missing.
        
    Examples:
        PUT /po/123 - Update PO
        PUT /po/123?action=1 - Update and approve PO
    """
    if not current_user.data:
        return current_user
    
    # Validate action parameter
    if action is not None and action != 1:
        return ErrorResponse(
            code=400,
            message="Invalid action. Only approve is supported for this purchase order.",
            success=False,
        )
    
    return update_purchase_order(
        payload=payload,
        db=db,
        employee_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
        po_id=id,
        action=action,
    )


@router.delete("/{id:int}", response_model=SuccessResponse)
def delete_po_route(
    id: int,
    db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "delete")),
):
    """
    DELETE /{id} — soft-delete a Purchase Order.

    Deletion is BLOCKED when the PO is still in use. A PO can only be
    deleted if BOTH of the following are true:
      - it has NO active types/activities, AND
      - it is NOT referenced by any work site.

    On success the row is soft-deleted (`is_active=0`); the PO is hidden
    from all list / detail endpoints and its `po_number` is freed for
    reuse on a fresh PO.

    Args:
        id (int): The ID of the purchase order to delete.

    Returns:
        SuccessResponse: On successful soft-delete.
        ErrorResponse: 404 if PO not found / already deleted, 400 if it
            still has types/activities or is in use on a work site.
    """
    if not current_user.data:
        return current_user
    return delete_purchase_order(
        po_id=id,
        db=db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/act", response_model=SuccessResponse)
def update_po_status_route(
    payload: POApprovalRequest,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "approve")),
):
    """
    POST /act API endpoint to approve or reject a purchase order.

    Only finance users can approve or reject POs.
    This endpoint handles both approval and rejection based on the status field.
    Users can change their decision by submitting a different status.
    All actions are logged, and the latest record is considered the current status.
    
    Validation:
    - Cannot reject a PO if it is already associated with a work site

    Args:
        payload (POApprovalRequest): 
            - po_id: ID of the purchase order
            - status: 0 (PENDING), 1 (APPROVED), or 2 (REJECTED)
            - remarks: Optional comments for the approval/rejection

    Returns:
        SuccessResponse: If PO status is updated successfully.
        OR
        ErrorResponse: If authentication fails, user is not authorized, or PO not found.
        
    Examples:
        To approve: {"po_id": 1, "status": 1, "remarks": "Approved by finance"}
        To reject: {"po_id": 1, "status": 2, "remarks": "Budget exceeded"}
        To change decision: Submit with different status than the latest action
    """
    if not current_user.data:
        return current_user
    return approve_po(
        payload=payload,
        db=db,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


# @router.post("/clone/{po_id:int}", response_model=SuccessResponse)
# def clone_po_route(
#     po_id: int = Path(..., description="ID of the PO to clone"),
#     body: ClonePurchaseOrderRequest = Body(...),
#     db: Session = Depends(get_projects_db),
#     employees_db: Session = Depends(get_employees_db),
#     current_user: dict = Depends(get_current_user),
#     permission: None = Depends(require_permission("Sales order", "create")),
# ):
#     if not current_user.data:
#         return current_user
#     return clone_purchase_order(
#         po_id=po_id,
#         body=body,
#         db=db,
#         employee_db=employees_db,
#         current_user=current_user.data,
#     )


@router.get("/all", response_model=SuccessResponse)
def get_all_po_route(
    filters: PurchaseOrderFilters = Depends(),
    db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "view")),
):
    """
    GET /all API endpoint to fetch all purchase orders.

    Retrieves a list of purchase orders based on provided filters.
    Requires authentication and database dependencies.

    Args:
        filters (PurchaseOrderFilters): Filters for querying purchase orders.

    Returns:
        SuccessResponse: List of purchase orders.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return get_all_purchase_orders(
        db=db, attendance_db=attendance_db, current_user=current_user.data, filters=filters.dict()
    )


@router.get("/{po_id:int}", response_model=SuccessResponse)
def get_po_by_id_route(
    po_id: int,
    db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "view")),
):
    """
    GET /{po_id} API endpoint to fetch a purchase order by ID.

    Retrieves details of a specific purchase order.
    Requires authentication and database dependencies.

    Args:
        po_id (int): The ID of the purchase order.

    Returns:
        SuccessResponse: Purchase order details.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return get_purchase_order_by_id(po_id=po_id, db=db, attendance_db=attendance_db, current_user=current_user.data)


@router.get("/rec/{project_id:int}", response_model=SuccessResponse)
def get_purchase_orders_by_project_route(
    project_id: int,
    search: str = None,
    kind: str = Query(
        None,
        regex="^(client|vendor)$",
        description="Filter by PO kind: 'client' (client_id set) or 'vendor' (vendor_id set). Omit to return both.",
    ),
    client_id: int = Query(
        None,
        description="Optional client ID filter. When provided, only POs belonging to this client are returned.",
    ),
    db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "view")),
):
    """
    GET /rec/{project_id} API endpoint to fetch purchase orders by project ID.

    Retrieves all purchase orders associated with a specific project. Use the
    optional `kind` query param to restrict to client POs or vendor POs, and
    `client_id` to restrict to a specific client.

    Args:
        project_id (int): The project ID.
        kind (str, optional): 'client' or 'vendor' to filter by PO kind.
        client_id (int, optional): Restrict to POs of this client.

    Returns:
        SuccessResponse: List of purchase orders for the project.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return get_purchase_orders_by_project_id(
        db=db,
        attendance_db=attendance_db,
        project_id=project_id,
        current_user=current_user.data,
        search=search,
        kind=kind,
        client_id=client_id,
    )


@router.get("/bulk-upload/template")
def po_bulk_upload_columns(
    permission: None = Depends(require_permission("Sales order", "create")),
):
    """
    GET /bulk-upload/template API endpoint to get all columns for PO bulk upload.

    Returns the required and optional columns for preparing a PO bulk upload template.

    Returns:
        SuccessResponse: List of all columns for PO bulk upload.
    """
    return get_po_bulk_upload_columns()


@router.post("/bulk/upload", response_model=SuccessResponse)
async def bulk_validate_po_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "create")),
):
    """
    POST /bulk/upload API endpoint to validate and upload PO bulk file.

    Receives a file, stores it temporarily, and returns columns for mapping.
    Requires authentication.

    Args:
        file (UploadFile): The uploaded PO bulk file.

    Returns:
        SuccessResponse: If file is valid and stored successfully.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return await validate_po_uploaded_file(file=file, current_user=current_user.data)


@router.post("/bulk/preview", response_model=SuccessResponse)
async def bulk_preview_po(
    payload: POBulkPreview,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    permission: None = Depends(require_permission("Sales order", "create")),
):
    """
    POST /bulk/preview API endpoint to preview PO bulk upload file.

    Receives mapping and file info, validates and previews the data before import.
    Requires authentication and database dependencies.

    Args:
        payload (dict): Mapping and file information for preview.

    Returns:
        SuccessResponse: Preview of the PO bulk upload.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return await preview_bulk_po(
        payload=payload,
        db=db,
        employee_db=employees_db,
        current_user=current_user.data,
    )


@router.post("/bulk/import", response_model=SuccessResponse)
async def bulk_import_po(
    payload: POBulkImport,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Sales order", "create")),
):
    """
    POST /bulk/import API endpoint to import validated and previewed bulk POs.

    Imports the validated and previewed purchase orders into the database.
    Requires authentication and database dependencies.

    Args:
        payload (dict): Validated and previewed PO bulk data.

    Returns:
        SuccessResponse: If bulk import is completed successfully.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return await import_bulk_po(
        payload=payload,
        db=db,
        employee_db=employees_db,
        current_user=current_user.data,
    )
