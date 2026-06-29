from app.crud.invoice.credit_note import create_credit_note_entry, update_credit_note_entry
from app.schemas.credit_note import CreditNoteCreate, CreditNoteUpdate
from fastapi import Body




from fastapi import APIRouter, Depends, File, Form, Path, UploadFile
from sqlalchemy.orm import Session
from typing import Optional, List

from app.crud.invoice.invoice_operations import submit_invoice
from app.crud.invoice.invoice_tracking import (
    get_all_invoices,
    get_invoice_activity_wise_details,
    summarize_invoice_records,
)
from app.crud.invoice.bulk_operations import (
    get_bulk_invoice_columns,
    import_bulk_invoice_submissions,
    preview_bulk_invoice_updates,
    validate_invoice_uploaded_file,
)
from app.database.sqlalchemy_models import get_attendance_db, get_employees_db, get_projects_db
from app.schemas.invoice import InvoiceBulkImport, InvoiceBulkPreview, InvoiceSubmitRequest
from app.schemas.invoice_filters import InvoiceListFilters, InvoiceSummaryFilters
from app.schemas.invoice_filters import InvoiceActivityWiseFilters
from app.utils.authentication import get_current_user
from app.utils.response import SuccessResponse, ErrorResponse

router = APIRouter()


@router.get("/details", response_model=SuccessResponse)
async def get_invoice_activity_wise_details_route(
    filters: InvoiceActivityWiseFilters = Depends(),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
):
    """
    Get activity-wise invoice details for all sites and invoices.
    Returns a list of all invoices, each with site, PO, WCC, work, extra/write-off, credit notes, and activities.
    """
    if not current_user.data:
        return current_user
    return get_invoice_activity_wise_details(
        attendance_db=attendance_db,
        projects_db=projects_db,
        employees_db=employees_db,
        filters=filters
    )


@router.post("/submit", response_model=SuccessResponse)
async def submit_invoice_route(
    wcc_bundle_id: int = Form(..., description="WCC bundle ID"),
    work_site_id: int = Form(..., description="Work site ID"),
    invoice_no: str = Form(..., description="Invoice number from client"),
    invoice_date: str = Form(..., description="Invoice date (YYYY-MM-DD)"),
    invoice_amount: float = Form(..., description="Total invoice amount"),
    invoice_status: int = Form(..., description="Invoice status code"),
    remarks: Optional[str] = Form(None, description="Optional remarks"),
    files: Optional[List[UploadFile]] = File(None, description="Invoice supporting documents (optional)"),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
):
    """
    Submit Invoice for work site with optional file attachments.
    
    This endpoint stores invoice details received from client for a specific work site
    within a WCC bundle. Invoice is site-wise - one invoice covers all assignments at that site.
    Supports multiple optional file uploads.
    
    Form Data:
        - wcc_bundle_id: WCC bundle ID (REQUIRED)
        - work_site_id: Work site ID (REQUIRED)
        - invoice_no: Invoice number from client (REQUIRED)
        - invoice_date: Invoice date YYYY-MM-DD (REQUIRED)
        - invoice_amount: Total invoice amount (REQUIRED)
        - invoice_status: Invoice status code (REQUIRED)
        - remarks: Optional notes
        - files: Multiple invoice files/documents (OPTIONAL)
    
    Returns:
        SuccessResponse with invoice details and processed assignments count
    """
    if not current_user.data:
        return current_user
    
    # Create request object from form data
    request = InvoiceSubmitRequest(
        wcc_bundle_id=wcc_bundle_id,
        work_site_id=work_site_id,
        invoice_no=invoice_no,
        invoice_date=invoice_date,
        invoice_amount=invoice_amount,
        invoice_status=invoice_status,
        remarks=remarks,
    )
    
    return submit_invoice(
        attendance_db=attendance_db,
        employees_db=employees_db,
        request=request,
        files=files,
        current_user=current_user.data,
    )


# --- Credit Note Endpoints ---


@router.post("/credit-note", response_model=SuccessResponse)
async def create_credit_note_route(
    payload: CreditNoteCreate = Body(...),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    
    if not current_user.data:
        return current_user
    """
    Create a new credit note for an invoice. Deactivates previous credit notes for the invoice.
    """
    return create_credit_note_entry(
        db=attendance_db,
        employees_db=employees_db,
        data=payload,
        current_user=current_user.data
    )



@router.put("/credit-note/{credit_note_id}", response_model=SuccessResponse)
async def update_credit_note_route(
    credit_note_id: int,
    payload: CreditNoteUpdate = Body(...),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
):
    
    if not current_user.data:
        return current_user
    """
    Update a credit note: deactivates the old one and creates a new record for the invoice.
    """
    return update_credit_note_entry(
        db=attendance_db,
        employees_db=employees_db,
        credit_note_id=credit_note_id,
        data=payload,
        current_user=current_user.data
    )



# --- Bulk Invoice Submission Endpoints ---


@router.get("/bulk/columns", response_model=SuccessResponse)
async def get_bulk_invoice_columns_route(
    current_user: dict = Depends(get_current_user),
):
    """
    Get column names for invoice bulk upload template.
    
    Returns:
        SuccessResponse with required and optional column names for the bulk upload file
    """
    if not current_user.data:
        return current_user
    
    return get_bulk_invoice_columns()


@router.post("/bulk/upload", response_model=SuccessResponse)
async def bulk_upload_invoice_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """
    Step 1: Upload CSV/Excel file for bulk invoice submission.
    
    Accepts Excel (.xlsx, .xls) or CSV (.csv) files with invoice data.
    Returns file_id and column mapping suggestions for the next step.
    
    Expected columns in file:
    - Required: wcc_bundle_id, po_number, site_id, invoice_no, invoice_date, invoice_amount
    - Optional: invoice_status, remarks
    
    Returns:
        SuccessResponse with file_id and column mapping suggestions
    """
    if not current_user.data:
        return current_user
    
    return await validate_invoice_uploaded_file(file=file, current_user=current_user.data)


@router.post("/bulk/preview", response_model=SuccessResponse)
async def bulk_preview_invoice_submissions(
    payload: InvoiceBulkPreview,
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
):
    """
    Step 2: Preview bulk invoice submissions with validation.
    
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
    - Work site exists for PO + Site
    - WCC bundle has ACCEPTED submissions for the work site
    - Invoice number provided
    - Valid invoice date and amount
    
    Returns:
        SuccessResponse with preview data and validation logs
    """
    if not current_user.data:
        return current_user
    
    return await preview_bulk_invoice_updates(
        payload=payload,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.post("/bulk/import", response_model=SuccessResponse)
async def import_bulk_invoice_submissions_route(
    payload: InvoiceBulkImport,
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
):
    """
    Step 3: Import bulk invoice submissions into database.
    
    Creates invoice records based on validated file data.
    Only valid rows (marked as "ready" in preview) will be imported.
    
    Request Body:
        - file_id: File ID from /bulk/upload
        - mapped_columns: Column mapping (same as preview)
    
    For each valid row:
    - Creates invoice_submissions record
    - Updates work assignments with invoice reference
    - Creates invoice event log for audit trail
    
    Returns:
        SuccessResponse with import results (success count, error count, error list)
    """
    if not current_user.data:
        return current_user
    
    return await import_bulk_invoice_submissions(
        payload=payload,
        attendance_db=attendance_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.get("/all", response_model=SuccessResponse)
async def get_all_invoices_route(
    filters: InvoiceListFilters = Depends(),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
):
    """
    Get all invoices with pagination and filters.
    
    Filters:
        - project_id: Filter by project ID
        - circle_id: Filter by circle ID
        - site_id: CSV/site IDs filter (matches WorkSite.site_id)
        - pm_name: Case-insensitive substring on assigned PM name
        - wcc_status: CSV of WCC status codes (0-5)
        - invoice_status: CSV of invoice status codes (0-5)
    """
    if not current_user.data:
        return current_user
    
    return get_all_invoices(
        attendance_db=attendance_db,
        projects_db=projects_db,
        employees_db=employees_db,
        filters=filters,
    )


@router.get("/summarize", response_model=SuccessResponse)
async def summarize_invoices_route(
    filters: InvoiceSummaryFilters = Depends(),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Get monthly invoice summary with project breakdown.
    
    Provides month-wise summary of invoices including:
    - Total projects with invoices in each month
    - Project-wise breakdown:
      - Number of sites
      - Total work done amount
      - Total WCC amount
      - Total invoice amount
      - Invoice status breakdown
    - Overall monthly totals
    
    Query Parameters (via filters):
        from_date: Start date (YYYY-MM-DD) - optional
        to_date: End date (YYYY-MM-DD) - optional
        date_filter: Preset filter (this_month, last_month, this_quarter, etc.) - optional
        page: Page number (default: 1)
        page_size: Items per page (default: 10, max: 100)
        is_all: Get all records without pagination (default: false)
    
    Returns:
        SuccessResponse with monthly summary including:
        - month: Month name (e.g., "July 2024")
        - total_projects: Number of projects with invoices
        - total_sites: Total sites across all projects
        - total_work_done_amount: Sum of work done amounts
        - total_wcc_amount: Sum of WCC amounts
        - total_invoice_amount: Sum of invoice amounts
        - projects: Array of project-wise breakdown
    """
    if not current_user.data:
        return current_user
    
    return summarize_invoice_records(
        attendance_db=attendance_db,
        projects_db=projects_db,
        employees_db=employees_db,
        filters=filters,
    )

