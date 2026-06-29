"""
WCC (Work Completion Certificate) API Router
"""
from fastapi import APIRouter, Depends, File, Path, UploadFile
from sqlalchemy.orm import Session

from app.crud.wcc.wcc_operations import submit_wcc
from app.crud.wcc.wcc_records import get_wcc_records
from app.crud.wcc.bulk_operations import (
    get_bulk_upload_columns,
    import_bulk_wcc_updates,
    preview_bulk_wcc_updates,
    validate_wcc_uploaded_file,
)
from app.database.sqlalchemy_models import get_attendance_db, get_employees_db, get_projects_db
from app.schemas.wcc import WCCBulkImport, WCCBulkPreview, WCCFilters, WCCSubmitRequest
from app.utils.authentication import get_current_user
from app.utils.response import SuccessResponse
from app.utils.permissions import require_permission

router = APIRouter()


@router.get("/{po_id}/all", response_model=SuccessResponse)
async def get_wcc_records_route(
    po_id: int = Path(..., description="Purchase Order ID", gt=0),
    filters: WCCFilters = Depends(),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    permission: None = Depends(require_permission("WCC", "view")),
):
    """
    Get WCC (Work Completion Certificate) records for a specific purchase order.
    
    This endpoint retrieves all sites associated with a PO where work has been done
    (work done status = IN_DRAFT or SUBMITTED). Each site shows its current WCC status
    and detailed assignee information.
    
    Path Parameters:
        po_id: Purchase Order ID
    
    Query Parameters:
        page: Page number (default: 1)
        page_size: Number of records per page (default: 10)
        from_date: Start date filter (YYYY-MM-DD)
        to_date: End date filter (YYYY-MM-DD)
        date: Specific date filter (YYYY-MM-DD)
        site_id: Comma-separated site IDs
        wcc_status: WCC status filter (0=Not Ready, 1=Ready, 2=Submitted, 3=Accepted, 4=Rejected, 5=Rejected with Amendment)
        columns: Comma-separated column names
        is_all: Return all records without pagination (default: false)
        view_type: Filter by status (all/pending/completed)
        work_done_filter: Numeric filter for work done amount
        wcc_recieving_amt_filter: Numeric filter for WCC receiving amount
    
    WCC Status Codes:
        0: NOT_READY - Work done not yet submitted (default state)
        1: READY_FOR_SUBMISSION - Work done submitted, ready for WCC submission
        2: SUBMITTED - WCC submitted to client
        3: ACCEPTED - WCC accepted by client (completed)
        4: REJECTED - WCC rejected by client
        5: REJECTED_WITH_AMENDMENT - WCC rejected but can be amended
    
    View Types:
        all: All WCC records (default)
        pending: READY_FOR_SUBMISSION, SUBMITTED, REJECTED_WITH_AMENDMENT
        completed: ACCEPTED only
    
    Args:
        po_id: Purchase order ID from path
        filters: Query parameters for filtering and pagination
        current_user: Authenticated user from JWT
        attendance_db: Attendance database session
        projects_db: Projects database session
        employees_db: Employees database session
    
    Returns:
        SuccessResponse with:
        - Pagination metadata (page, page_size, total_count, total_pages)
        - PO details (po_number, quantity, dates, client, project, circle)
        - WCC records grouped by site (one record per site)
        - Each record shows aggregated WCC status, work done amounts, and assignee details
        - Assignees include breakdown by type, activities, amounts, and work done status
    """
    if not current_user.data:
        return current_user
    
    return get_wcc_records(
        attendance_db=attendance_db,
        projects_db=projects_db,
        employees_db=employees_db,
        po_id=po_id,
        filters=filters,
    )


@router.post("/submit", response_model=SuccessResponse)
async def submit_wcc_route(
    request: WCCSubmitRequest,
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    permission: None = Depends(require_permission("WCC", "edit")),
):
    """
    Submit WCC (Work Completion Certificate) for work sites.
    
    This endpoint handles partial WCC submissions - it only processes work assignments that:
    - Have wcc_status = READY_FOR_SUBMISSION (ready but not yet submitted to client)
    - Have submitted work done records
    
    This allows you to submit WCC for a subset of activities at a time.
    For example, if a work site has 10 activities, you can submit 5 now and 5 later.
    
    Request Body:
        List of objects containing:
        - work_site_id: Work site ID
        - po_id: Purchase order ID (for validation - must match work site's PO)
        - status: WCC status to set (2=SUBMITTED, 3=ACCEPTED, etc.)
    
    The endpoint will:
    1. Validate all work sites exist and belong to the specified POs
    2. Find work assignments with wcc_status = READY_FOR_SUBMISSION (not already submitted)
    3. Verify those assignments have submitted work done
    4. Create WCCSubmission records for qualifying assignments
    5. Create WCCEvent logs for audit trail
    6. Update work assignment wcc_status to the provided status
    7. Set wcc_submit_date if status is SUBMITTED or higher
    
    WCC Status Codes:
        1: READY_FOR_SUBMISSION - Ready but not yet submitted
        2: SUBMITTED - WCC submitted to client
        3: ACCEPTED - WCC accepted by client
        4: REJECTED - WCC rejected by client
        5: REJECTED_WITH_AMENDMENT - WCC rejected but can be amended
    
    Returns:
        SuccessResponse with list of work_site_id, po_id, and status for each processed site
    
    Example Request:
        [
            {
                "work_site_id": 49586395860,
                "po_id": 3929389223,
                "status": 2
            }
        ]
    
    Example Response:
        {
            "code": 200,
            "message": "WCC status updated to SUBMITTED successfully",
            "data": [
                {
                    "work_site_id": 49586395860,
                    "po_id": 3929389223,
                    "status": 2
                }
            ],
            "success": true
        }
    """
    if not current_user.data:
        return current_user
    
    return submit_wcc(
        attendance_db=attendance_db,
        employees_db=employees_db,
        request=request,
        current_user=current_user.data,
    )


# --- Bulk WCC Update Endpoints ---


@router.get("/bulk/columns", response_model=SuccessResponse)
async def get_bulk_wcc_columns(
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("WCC", "edit")),
):
    """
    Get column names for WCC bulk upload template.
    
    Returns:
        SuccessResponse with required and optional column names for the bulk upload file
    """
    if not current_user.data:
        return current_user
    
    return get_bulk_upload_columns()


@router.post("/bulk/upload", response_model=SuccessResponse)
async def bulk_upload_wcc_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("WCC", "edit")),
):
    """
    Step 1: Upload CSV/Excel file for bulk WCC update.
    
    Accepts Excel (.xlsx, .xls) or CSV (.csv) files with WCC update data.
    Returns file_id and column mapping suggestions for the next step.
    
    Expected columns in file:
    - Required: wcc_bundle_id, po_number, site_id, type, activity, wcc_status
    - Optional: wcc_sign_completion_date, wcc_recive_date, wcc_no, wcc_recieving_amt, remarks
    
    Note: Use column names, not database IDs:
    - po_number: PO number from purchase_orders table
    - site_id: Site ID from sites table  
    - type: Type name from types table
    - activity: Activity name from activities table
    
    Returns:
        SuccessResponse with file_id and column mapping suggestions
    """
    if not current_user.data:
        return current_user
    
    return await validate_wcc_uploaded_file(file=file, current_user=current_user.data)


@router.post("/bulk/preview", response_model=SuccessResponse)
async def bulk_preview_wcc_updates(
    payload: WCCBulkPreview,
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    permission: None = Depends(require_permission("WCC", "edit")),
):
    """
    Step 2: Preview bulk WCC updates with validation.
    
    Validates the uploaded file data and shows preview with:
    - Row-by-row validation results
    - Error messages for invalid rows
    - Count of ready vs error rows
    
    Request Body:
        - file_id: File ID from /bulk/upload
        - mapped_columns: Column mapping (required columns to file columns)
    
    Validation checks:
    - All required fields present
    - PO number exists
    - Site ID exists
    - Type name exists
    - Activity name exists
    - WCC status is valid (1-5)
    - Work site exists for PO + Site
    - Activity configured for work site
    - WCC submission exists for bundle_id
    
    Returns:
        SuccessResponse with preview data and validation logs
    """
    if not current_user.data:
        return current_user
    
    return await preview_bulk_wcc_updates(
        payload=payload,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.post("/bulk/import", response_model=SuccessResponse)
async def import_bulk_wcc_updates_route(
    payload: WCCBulkImport,
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    permission: None = Depends(require_permission("WCC", "edit")),
):
    """
    Step 3: Import bulk WCC updates into database.
    
    Updates WCC submissions based on validated file data.
    Only valid rows (marked as "ready" in preview) will be imported.
    
    Request Body:
        - file_id: File ID from /bulk/upload
        - mapped_columns: Column mapping (same as preview)
    
    For each valid row:
    - Updates WCC submission with provided status and details
    - Updates work assignment wcc_status
    - Creates WCC event log for audit trail
    - Tracks status changes (from_status → to_status)
    
    Returns:
        SuccessResponse with import results (success count, error count, error list)
    """
    if not current_user.data:
        return current_user
    
    return await import_bulk_wcc_updates(
        payload=payload,
        attendance_db=attendance_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )
