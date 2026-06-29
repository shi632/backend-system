from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.work_done.work_done_operations import lock_submission, move_to_draft, revert_from_draft
from app.crud.work_done.work_done_records import get_work_done_records
from app.crud.work_done.work_done_submissions import get_work_done_submissions
from app.database.sqlalchemy_models import get_attendance_db, get_employees_db, get_projects_db, get_reimbursement_db, get_salary_db
from app.schemas.work_done import (
    WorkDoneRecordsFilters,
    WorkDoneSubmissionRecordsFilters,
    WorkDoneSubmissionLockRequest,
    WorkDoneSubmissionMoveRequest,
    WorkDoneSubmissionRevertRequest,
)
from app.utils.authentication import get_current_user
from app.utils.response import SuccessResponse
from app.utils.permissions import require_permission

router = APIRouter()


@router.post("/submission/mv", response_model=SuccessResponse)
async def move_work_done_to_draft(
    request: WorkDoneSubmissionMoveRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    permission: None = Depends(require_permission("Work Done", "create")),
):
    """
    Move work assignments to work-done draft submission status.
    
    This endpoint allows PM/OPS to add completed work assignments to the
    submission page (draft status) before final submission. Captures rate
    snapshot at draft creation time.
    
    Args:
        request: WorkDoneSubmissionMoveRequest with list of work_assignment_ids
        current_user: Authenticated user from JWT
        db: Attendance database session
        employees_db: Employees database session
        projects_db: Projects database session
    
    Returns:
        SuccessResponse with work_site_id
    """
    if not current_user.data:
        return current_user
    
    return move_to_draft(
        db=db,
        employees_db=employees_db,
        projects_db=projects_db,
        request=request,
        current_user=current_user.data,
    )


@router.post("/submission/revert", response_model=SuccessResponse)
async def revert_work_done_from_draft(
    request: WorkDoneSubmissionRevertRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    permission: None = Depends(require_permission("Work Done", "delete")),
):
    """
    Revert work assignments from draft status back to not added.
    
    This endpoint allows PM/OPS to remove work assignments from the
    submission page, reverting them from draft status.
    
    Args:
        request: WorkDoneSubmissionRevertRequest with work_site and assignment IDs
        current_user: Authenticated user from JWT
        db: Attendance database session
        employees_db: Employees database session
    
    Returns:
        SuccessResponse with work_site_id
    """
    if not current_user.data:
        return current_user
    
    return revert_from_draft(
        db=db,
        employees_db=employees_db,
        request=request,
        current_user=current_user.data,
    )


@router.post("/submission/lock", response_model=SuccessResponse)
async def lock_work_done_submission(
    request: WorkDoneSubmissionLockRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    permission: None = Depends(require_permission("Work Done", "approve")),
):
    """
    Lock work assignments by submitting them (final submission).
    
    This endpoint allows PM/OPS to finalize and lock work assignments
    for billing/invoicing. Once locked, assignments cannot be modified.
    
    Args:
        request: WorkDoneSubmissionLockRequest with work_site and assignment IDs
        current_user: Authenticated user from JWT
        db: Attendance database session
        employees_db: Employees database session
    
    Returns:
        SuccessResponse with work_site_id
    """
    if not current_user.data:
        return current_user
    
    return lock_submission(
        db=db,
        employees_db=employees_db,
        request=request,
        current_user=current_user.data,
    )


@router.get("/submission/all", response_model=SuccessResponse)
async def get_work_done_submissions_route(
    filters: WorkDoneSubmissionRecordsFilters = Depends(),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    salary_db: Session = Depends(get_salary_db),
    permission: None = Depends(require_permission("Work Done", "view"))
):
    """
    Get work done submissions ready for OPS approval.
    
    This endpoint retrieves work sites with submitted work done (status: IN_DRAFT or SUBMITTED)
    for OPS to review and approve. Shows work that has been submitted by PM/OPS and is
    awaiting final approval for billing/invoicing.
    
    Query Parameters (same as /wd/all):
        page: Page number (default: 1)
        page_size: Number of records per page (default: 10)
        from_date: Start date filter (YYYY-MM-DD)
        to_date: End date filter (YYYY-MM-DD)
        date: Specific date filter (YYYY-MM-DD)
        start_date: Work site start date filter (YYYY-MM-DD)
        end_date: Work site end date filter (YYYY-MM-DD)
        employee_id: Comma-separated employee IDs
        assigned_by: Comma-separated assigned by IDs
        project_id: Comma-separated project IDs
        site_id: Comma-separated site IDs
        type_id: Comma-separated type IDs
        activity_id: Comma-separated activity IDs
        status: Work done status filter (IN_DRAFT=1, SUBMITTED=2, REVERTED=3)
        columns: Comma-separated column names
        is_all: Return all records without pagination (default: false)
        view_type: Filter by completion (all/completed/pending/unassigned)
        work_done_filter: Numeric filter for work done amount
        salary_filter: Numeric filter for salary
        total_cost_filter: Numeric filter for total cost
        transport_filter: Numeric filter for transport
        material_filter: Numeric filter for material
        misc_filter: Numeric filter for miscellaneous
        claims_filter: Numeric filter for claims
        net_value_filter: Numeric filter for net value
    
    Args:
        filters: Query parameters for filtering and pagination
        current_user: Authenticated user from JWT
        attendance_db: Attendance database session
        employees_db: Employees database session
        projects_db: Projects database session
        reimbursement_db: Reimbursement database session
    
    Returns:
        SuccessResponse with paginated work done submission records including:
        - Pagination metadata (page, page_size, total_count, total_pages)
        - Aggregated metrics (total_wd_this_month, wd_today, active_resources, etc.)
        - Nested records with work_site, assignee, types, activities with work_done amounts
        - status field represents WorkDoneStatus (NOT_ADDED=0, IN_DRAFT=1, SUBMITTED=2, REVERTED=3)
    """
    if not current_user.data:
        return current_user
    
    user_data = current_user.data
    user_id = user_data.get("employee_id")
    user_role = user_data.get("role", "").upper()
    
    return get_work_done_submissions(
        attendance_db=attendance_db,
        employees_db=employees_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
        filters=filters,
        user_id=user_id,
        user_role=user_role,
    )


@router.get("/all", response_model=SuccessResponse)
async def get_work_done_records_route(
    filters: WorkDoneRecordsFilters = Depends(),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    salary_db: Session = Depends(get_salary_db),
    permission: None = Depends(require_permission("Work Done", "view"))
):
    """
    Get work sites ready for work done submission.
    
    This endpoint retrieves work sites with completed or in-progress activities,
    grouped by assignee. Shows which activities are ready to be moved to draft
    status for billing/invoicing. Includes both assigned and unassigned activities.
    
    Query Parameters:
        page: Page number (default: 1)
        page_size: Number of records per page (default: 10)
        from_date: Start date filter (YYYY-MM-DD)
        to_date: End date filter (YYYY-MM-DD)
        date: Specific date filter (YYYY-MM-DD)
        start_date: Work site start date filter (YYYY-MM-DD)
        end_date: Work site end date filter (YYYY-MM-DD)
        employee_id: Comma-separated employee IDs
        assigned_by: Comma-separated assigned by IDs
        project_id: Comma-separated project IDs
        site_id: Comma-separated site IDs
        type_id: Comma-separated type IDs
        activity_id: Comma-separated activity IDs
        status: Work done status filter
        columns: Comma-separated column names
        is_all: Return all records without pagination (default: false)
    
    Args:
        filters: Query parameters for filtering and pagination
        current_user: Authenticated user from JWT
        attendance_db: Attendance database session
        employees_db: Employees database session
        projects_db: Projects database session
        reimbursement_db: Reimbursement database session
    
    Returns:
        SuccessResponse with paginated work done records including:
        - Pagination metadata (page, page_size, total_count, total_pages)
        - Aggregated metrics (total_wd_this_month, wd_today, active_resources, etc.)
        - Nested records with work_site, assignee, types, activities with work_done amounts
    """
    if not current_user.data:
        return current_user
    
    user_data = current_user.data
    user_id = user_data.get("employee_id")
    user_role = user_data.get("role", "").upper()
    
    return get_work_done_records(
        attendance_db=attendance_db,
        employees_db=employees_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
        filters=filters,
        user_id=user_id,
        user_role=user_role,
    )
