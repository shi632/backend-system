from datetime import date
from typing import Dict, Optional

from fastapi import APIRouter, Depends, File, Path, Query, Request, UploadFile
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.crud.claims.bulk_disbursement_upload import (
    get_bulk_disbursement_columns,
    import_bulk_disbursement,
    preview_bulk_disbursement,
    validate_disbursement_uploaded_file,
)
from app.crud.claims.claim_approvals import approve_claim, get_claim_approvals
from app.crud.claims.claims import (  # create_claim,
    get_all_claims,
    get_all_claims_mobile,
    get_claim_by_id,
)
from app.crud.claims.create_claim import create_claim, get_assigned_sites_by_date
from app.crud.claims.disbursement import disburse_amount, get_disbursement_list
from app.crud.claims.employees_for_claims import get_employees_for_claims
from app.crud.claims.get_claims_by_site_id import get_claims_by_site_id
from app.crud.claims.stats import get_claims_stats, get_expense_stats
from app.crud.claims.summarize_claims import summarize_claims
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
    get_reimbursement_db,
    get_roles_db,
    get_salary_db,
)
from app.schemas.claims import (
    BulkDisbursementPreviewRequest,
    ClaimApprovalStatus,
    ClaimFormPayload,
    ClaimMultiBatchApprovalRequest,
    DisburseAmountRequest,
    ExpenseStatsResponse,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import ErrorResponse, SuccessResponse

router = APIRouter()


@router.get("/all", response_model=SuccessResponse)
async def get_all_claims_route(
    date: Optional[date] = Query(None, description="ISO format date (YYYY-MM-DD)"),
    date_filter: Optional[str] = Query(
        None, description="Date filter shortcut (e.g. this_month, last_7_days)"
    ),
    from_date: Optional[date] = Query(None),
    to_date: Optional[date] = Query(None),
    employee_id: Optional[str] = Query(
        None, description="Employee ID(s), comma separated or single"
    ),
    site_id: Optional[str] = Query(
        None, description="Site ID(s), comma separated or single"
    ),
    claim_purpose: Optional[str] = Query(None),
    claim_category: Optional[str] = Query(None),
    expense_type: Optional[str] = Query(None),
    from_city_name: Optional[str] = Query(None),
    to_city_name: Optional[str] = Query(None),
    approval_status: Optional[str] = Query(
        None,
        description="Claim approval status (CSV): Submitted, Approved by PM, Approved by OPS, Approved by FINANCE, Approved by ADMIN",
    ),
    amount_filter: Optional[str] = Query(
        None,
        description='JSON numeric filter for total claim amount (sum of expenses), same shape as work_done_filter. Example: {"operator": "between", "value": 1000, "value_max": 5000}',
    ),
    search: Optional[str] = Query(
        None, description="Search across employee name/code and claim purpose"
    ),
    page: Optional[int] = Query(1, ge=1),
    page_size: Optional[int] = Query(10, ge=1),
    is_export: Optional[bool] = Query(False, description="If true, returns all records for export (no pagination)"),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user

    def parse_ids(val):
        if not val:
            return None
        if isinstance(val, list):
            return [int(v) for v in val]
        if isinstance(val, str):
            return [int(v.strip()) for v in val.split(",") if v.strip()]
        try:
            return [int(val)]
        except Exception:
            return None

    filters = {
        "date": date,
        "date_filter": date_filter,
        "from_date": from_date,
        "to_date": to_date,
        "employee_id": parse_ids(employee_id),
        "site_id": parse_ids(site_id),
        "claim_purpose": claim_purpose,
        "claim_category": claim_category,
        "expense_type": expense_type,
        "from_city_name": from_city_name,
        "to_city_name": to_city_name,
        "approval_status": approval_status,
        "amount_filter": amount_filter,
        "search": search,
        "is_export": is_export,
    }

    return get_all_claims(
        filters=filters,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
        page=page,
        page_size=page_size,
    )


@router.get("/all/mobile", response_model=SuccessResponse)
def get_all_claims_mobile_route(
    date: Optional[date] = Query(None, description="ISO format date (YYYY-MM-DD)"),
    date_filter: Optional[str] = Query(
        None, description="Date filter shortcut (e.g. this_month, last_7_days)"
    ),
    from_date: Optional[date] = Query(None),
    to_date: Optional[date] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    filters = {
        "date": date,
        "date_filter": date_filter,
        "from_date": from_date,
        "to_date": to_date,
    }
    return get_all_claims_mobile(
        filters=filters,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
        page=page,
        page_size=page_size,
    )


# @router.post("/create", response_model=SuccessResponse)
# async def create_claim_route(
#     claim_date: date = Form(...),
#     site_id: List[int] = Form(...),
#     expense_type: List[str] = Form(...),
#     travelling_with: List[Optional[int]] = Form(None),
#     travelling_from: List[str] = Form(...),
#     travelling_to: List[str] = Form(...),
#     amount: List[float] = Form(...),
#     remarks: List[Optional[str]] = Form(None),
#     claim_purpose: str = Form(""),
#     claim_category: str = Form(""),
#     files: List[UploadFile] = File(None),
#     reimbursement_db: Session = Depends(get_reimbursement_db),
#     projects_db: Session = Depends(get_projects_db),
#     employees_db: Session = Depends(get_employees_db),
#     attendance_db: Session = Depends(get_attendance_db),
#     current_user: dict = Depends(get_current_user),
# ):
#     if not current_user.data:
#         return current_user

#     # Validate files
#     allowed_exts = (
#         ".jpg",
#         ".jpeg",
#         ".png",
#         ".pdf",
#         ".heic",
#         ".heif",
#         ".webp",
#         ".bmp",
#         ".gif",
#         ".tiff",
#     )
#     if files:
#         for file in files:
#             filename = file.filename.lower() if file.filename else ""
#             if not any(filename.endswith(ext) for ext in allowed_exts):
#                 return ErrorResponse(
#                     code=400,
#                     message=f"File '{filename}' must be an image file (jpg, jpeg, png, pdf, heic, heif, webp, bmp, gif, tiff).",
#                 )

#     # Validate expense_type
#     if not expense_type or not all(e and e.strip() for e in expense_type):
#         return ErrorResponse(
#             code=400,
#             message="expense_type is required for all expenses and cannot be empty.",
#         )

#     # Validate travelling_from and travelling_to
#     if not travelling_from or not all(tf and tf.strip() for tf in travelling_from):
#         return ErrorResponse(
#             code=400, message="travelling_from is required for all expenses."
#         )
#     if not travelling_to or not all(tt and tt.strip() for tt in travelling_to):
#         return ErrorResponse(
#             code=400, message="travelling_to is required for all expenses."
#         )

#     # Validate amount
#     if not amount or not all(a is not None for a in amount):
#         return ErrorResponse(code=400, message="amount is required for all expenses.")

#     # Clean optional fields
#     remarks_clean = (
#         [r if r and r.strip() else None for r in remarks]
#         if remarks
#         else [None] * len(expense_type)
#     )
#     travelling_with_clean = (
#         travelling_with if travelling_with else [None] * len(expense_type)
#     )

#     # Validate that all expense-related lists have the same length as expense_type
#     list_fields = [
#         ("travelling_from", travelling_from),
#         ("travelling_to", travelling_to),
#         ("amount", amount),
#     ]
#     for field_name, field_value in list_fields:
#         if field_value and len(field_value) != len(expense_type):
#             return ErrorResponse(
#                 code=400,
#                 message="Please provide values for each expense.",
#             )

#     # Call the CRUD function
#     return await create_claim(
#         date=claim_date,
#         site_id=site_id,
#         expense_type=expense_type,
#         travelling_with=travelling_with_clean,
#         travelling_from=travelling_from,
#         travelling_to=travelling_to,
#         amount=amount,
#         remarks=remarks_clean,
#         files=files,
#         claim_purpose=claim_purpose,
#         claim_category=claim_category,
#         reimbursement_db=reimbursement_db,
#         projects_db=projects_db,
#         employees_db=employees_db,
#         attendance_db=attendance_db,
#         current_user=current_user.data,
#     )


@router.get("/employees/summary", response_model=SuccessResponse)
async def get_employees_for_claims_route(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(10, ge=1, le=100, description="Records per page"),
    is_all: bool = Query(False, description="If true, returns all records ignoring pagination"),
    search: Optional[str] = Query(
        None,
        description="Partial-match search across employee_code / first_name / last_name / short_name / email",
    ),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Reimbursement", "View")),
):
    """
    Employee list for the Claims Summary screen.

    Response shape mirrors ``GET /employees/all`` (same envelope, same
    employee keys including ``total_claims`` / ``total_claims_amount`` /
    ``all_details`` / ``salary``). Only visibility differs by role:

    - HR / OPS / ADMIN  → see every employee.
    - PM                → see only employees who report to them
                          (``EmployeeJobDetail.reporting_manager == pm_id``).
    - Other roles       → see only themselves.

    Listing-only endpoint — supports search + pagination, no other filters,
    no Redis dependency. ``salary`` is always masked (``********``); to
    unmask, use the OTP grant flow on ``/employees/all``.
    """
    if not current_user.data:
        return current_user
    return await get_employees_for_claims(
        db=db,
        roles_db=roles_db,
        projects_db=projects_db,
        current_user=current_user.data,
        reimbursement_db=reimbursement_db,
        page=page,
        page_size=page_size,
        is_all=is_all,
        search=search,
    )


@router.get("/{claim_id}", response_model=SuccessResponse)
def get_claim_by_id_route(
    claim_id: int = Path(..., description="Claim ID"),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return get_claim_by_id(
        claim_id=claim_id,
        reimbursement_db=reimbursement_db,
        projects_db=projects_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.post("/approve", response_model=SuccessResponse)
def approve_claim_route(
    payload: ClaimMultiBatchApprovalRequest,
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return approve_claim(
        payload=payload,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/approvals/{claim_id}", response_model=SuccessResponse)
def get_claim_approvals_route(
    claim_id: int = Path(..., description="Claim ID"),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return get_claim_approvals(
        claim_id=claim_id,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/approval/statuses", response_model=SuccessResponse)
def get_claim_status_list(current_user: dict = Depends(get_current_user)):

    if not current_user.data:
        return current_user
    """
    Returns the list of possible claim statuses.
    """
    status_list = [
        {"code": status.value, "name": status.name} for status in ClaimApprovalStatus
    ]
    return SuccessResponse(
        code=200,
        message="Claim status list fetched successfully.",
        data=status_list,
        success=True,
    )


@router.get("/by-site/{site_id}", response_model=SuccessResponse)
def get_claims_by_site_id_route(
    site_id: int = Path(..., description="Site ID"),
    project_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return get_claims_by_site_id(
        site_id=site_id,
        projects_db=project_db,
        reimbursement_db=reimbursement_db,
    )


@router.get("/summary/{employee_id}", response_model=SuccessResponse)
def summarize_claims_route(
    employee_id: int = Path(..., description="Employee ID"),
    date_filter: Optional[str] = Query(
        None, description="Date filter shortcut (e.g. this_month, last_7_days)"
    ),
    from_date: Optional[date] = Query(None),
    to_date: Optional[date] = Query(None),
    page: Optional[int] = Query(None),
    page_size: Optional[int] = Query(None),
    is_export: bool = Query(False, description="If true, returns all records for export (no pagination)"),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return summarize_claims(
        employee_id=employee_id,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        date_filter=date_filter,
        from_date=from_date,
        to_date=to_date,
        page=page,
        page_size=page_size,
        is_export=is_export,
    )


@router.get("/disbursement/list", response_model=SuccessResponse)
def get_disbursement_list_route(
    date: Optional[date] = Query(None, description="ISO format date (YYYY-MM-DD)"),
    date_filter: Optional[str] = Query(
        None, description="Date filter shortcut (e.g. this_month, last_7_days)"
    ),
    from_date: Optional[date] = Query(None),
    to_date: Optional[date] = Query(None),
    search: Optional[str] = Query(
        None, description="Search across employee name/code and claim unique id"
    ),
    page: Optional[int] = Query(1, ge=1),
    page_size: Optional[int] = Query(10, ge=1),
    is_export: bool = Query(
        False, description="If true, export all records without pagination."
    ),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    filters = {
        "date": date,
        "date_filter": date_filter,
        "from_date": from_date,
        "to_date": to_date,
        "search": search,
        "is_export": is_export,
    }
    return get_disbursement_list(
        filters=filters,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        page=page,
        page_size=page_size,
        is_export=is_export,
    )


@router.post("/disburse/{claim_id}", response_model=SuccessResponse)
def disburse_amount_route(
    claim_id: int = Path(..., description="Claim ID"),
    payload: DisburseAmountRequest = None,
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employee_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return disburse_amount(
        claim_id=claim_id,
        payload=payload,
        employee_db=employee_db,
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
    )


@router.post("/create-claim", response_model=SuccessResponse)
async def create_claim_route(
    request: Request,
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Create a claim with multipart form-data (data: JSON payload, file_* fields: attachments).
    """
    if not current_user.data:
        return current_user

    form = await request.form()
    raw_payload = form.get("data")
    if not raw_payload:
        return ErrorResponse(code=400, message="Missing form field: data")
    try:
        import json

        payload_dict = json.loads(raw_payload)
    except Exception as e:
        if hasattr(e, "msg") and hasattr(e, "lineno") and hasattr(e, "colno"):
            return ErrorResponse(
                code=400,
                message=f"Invalid JSON in form field 'data': {e.msg} at line {e.lineno} column {e.colno}",
            )
        return ErrorResponse(code=400, message="Invalid JSON in form field: data")
    try:
        payload = ClaimFormPayload.model_validate(payload_dict)
    except ValidationError as ve:
        first_error = ve.errors()[0]["msg"] if ve.errors() else "Invalid payload."
        return ErrorResponse(
            code=400,
            message=first_error,
            data={"errors": ve.errors()},
        )

    files_by_key: Dict[str, UploadFile] = {}
    form_field_types = {}
    for key, value in form.multi_items():
        form_field_types[key] = type(value).__name__
        if isinstance(value, (UploadFile, StarletteUploadFile)) or hasattr(
            value, "filename"
        ):
            files_by_key[key] = value
            if key.startswith("file_"):
                files_by_key[key[5:]] = value

    # if not files_by_key:
    #     return ErrorResponse(
    #         code=400,
    #         message="No files received in multipart form-data.",
    #         data={
    #             "form_keys": list(form.keys()),
    #             "form_field_types": form_field_types,
    #         },
    #     )

    return create_claim(
        payload=payload,
        files_by_key=files_by_key,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.get("/bulk-disbursement/template")
def bulk_disbursement_template_route():
    """
    API to get all columns for disbursement bulk upload (template).
    """
    return get_bulk_disbursement_columns()


@router.post("/bulk-disbursement/upload", response_model=SuccessResponse)
async def bulk_validate_disbursement_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """
    Step 1: Receive file, store it temporarily, and return columns for mapping.
    """
    if not current_user.data:
        return current_user
    return await validate_disbursement_uploaded_file(
        file=file, current_user=current_user.data
    )


@router.post("/bulk-disbursement/preview", response_model=SuccessResponse)
async def bulk_preview_disbursement(
    payload: BulkDisbursementPreviewRequest,
    current_user: dict = Depends(get_current_user),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
):
    """
    Step 2: Preview and validate disbursement file rows.
    """
    if not current_user.data:
        return current_user
    return await preview_bulk_disbursement(
        payload=payload,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.post("/bulk-disbursement/import", response_model=SuccessResponse)
async def import_bulk_disbursement_api(
    payload: BulkDisbursementPreviewRequest,
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employee_db: Session = Depends(get_employees_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Step 3: Import the validated and previewed bulk disbursements into the database.
    """
    if not current_user.data:
        return current_user
    return await import_bulk_disbursement(
        payload=payload,
        reimbursement_db=reimbursement_db,
        employee_db=employee_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.get("/sites/date", response_model=SuccessResponse)
def get_assigned_sites_route(
    date: date = Query(
        ..., description="Date for which to fetch assigned sites (YYYY-MM-DD)"
    ),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return get_assigned_sites_by_date(
        date=date,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.get("/disbursement/stats", response_model=SuccessResponse)
def get_claims_stats_route(
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Reimbursement", "View")),
):
    """
    Get claims statistics including total claims, total amount, disbursed amount, and pending amount.
    Only authorized users with 'Reimbursement' view permission can access this endpoint.
    
    Returns ClaimStatsResponse in SuccessResponse.data:
    - total_records: Total number of claims
    - total_amount: Sum of all claim expenses
    - disbursed_amount: Total disbursed amount
    - pending_amount: Pending amount (total - disbursed)
    """
    if not current_user.data:
        return current_user
    return get_claims_stats(
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
    )


@router.get("/expenses/stats", response_model=SuccessResponse)
def get_expense_stats_route(
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Reimbursement", "View")),
):
    """
    Get expense statistics including total claims, total claimed amount, PM approvals, and pending reviews.
    Only authorized users with 'Reimbursement' view permission can access this endpoint.
    
    Returns ExpenseStatsResponse in SuccessResponse.data:
    - total_claims: Total number of claims
    - total_claimed_amount: Sum of all claim expenses
    - approved_by_pm: Number of claims approved by PM
    - pending_review: Number of claims pending PM review
    """
    if not current_user.data:
        return current_user
    return get_expense_stats(
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
    )
