from datetime import datetime
from types import SimpleNamespace
from typing import List

from fastapi import APIRouter, Depends, File, Form, Path, Query, UploadFile
from sqlalchemy.orm import Session

from app.crud.work.approvals import approve_work, get_work_approvals
from app.crud.work.get_work_assignments import get_work_assignments
from app.crud.work.helpers import STATUSES
from app.crud.work.work_assignment import assign_work
from app.crud.work.work_details import (
    get_work_details_operation,
    get_work_site_types_operation,
)
from app.crud.work.work_operations import cancel_work, reassign_work
from app.crud.work.work_progress import accept_work, end_work, reject_work, start_work
from app.crud.work.work_records import (
    get_assigned_work_sites_and_types,
    get_employee_work_records_by_date,
    get_work_by_id,
)
from app.crud.work.work_site import (
    get_work_site_activities_and_progress,
    get_work_site_details,
)
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
)
from app.schemas.work import WorkAssignmentFilters  # <-- import the schema
from app.schemas.work import WorkEndRequest  # <-- import new schema
from app.schemas.work import (
    AssignedWorkSitesFilters,
    AssignWorkRequest,
    SelfAssignRequest,
    WorkApprovalRequest,
    WorkApprovalStatus,
    WorkCancelRequest,
    WorkReassignRequest,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import ErrorResponse, SuccessResponse

router = APIRouter()


@router.post("/assign", response_model=SuccessResponse)
def assign_work_route(
    payload: List[AssignWorkRequest],
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Assign Work", "create")),
):
    """
    POST /assign API endpoint to assign work to employees.

    Receives assignment details in the request payload and assigns work to employees.
    Requires authentication, permission, and database dependencies.

    Args:
        payload (List[AssignWorkRequest]): The work assignment details.

    Returns:
        SuccessResponse: If work is assigned successfully.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return assign_work(
        payload=payload,
        employees_db=employees_db,
        projects_db=projects_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/self-assign", response_model=SuccessResponse)
def self_assign_work_route(
    payload: SelfAssignRequest,
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Self Assign Work", "create")),
):
    """
    POST /self-assign API endpoint for employees to self-assign work.

    Receives self-assignment details and assigns work to the authenticated employee.
    Requires authentication, permission, and database dependencies.

    Args:
        payload (SelfAssignRequest): The self-assignment details.

    Returns:
        SuccessResponse: If work is self-assigned successfully.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    # Convert Pydantic models to dicts for nested fields
    site_dicts = [s.model_dump() for s in payload.site]
    type_dicts = [t.model_dump() for t in payload.type]

    # Build a compatible payload for assign_work
    assign_payload = [
        AssignWorkRequest(
            po_id=payload.po_id,
            client_id=payload.client_id,
            project_id=payload.project_id,
            circle_id=payload.circle_id,
            employee=[
                {
                    "members": [{"id": current_user.data["employee_id"]}],
                    "site": site_dicts,
                    "type": type_dicts,
                }
            ],
        )
    ]

    return assign_work(
        payload=assign_payload,
        employees_db=employees_db,
        projects_db=projects_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
        default_status=STATUSES["ACCEPTED"],
    )


@router.post("/start", response_model=SuccessResponse)
async def start_work_route(
    work_site_id: str = Form(...),
    latitude: str = Form(...),
    longitude: str = Form(...),
    photo: UploadFile = File(None),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    project_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    """
    POST /start API endpoint to start work progress for an assignment.

    Receives work ID, latitude, longitude, and photo to mark the start of work.
    Requires authentication and database dependencies.

    Args:
        work_id (str): The work assignment ID.
        latitude (str): Latitude where work is started.
        longitude (str): Longitude where work is started.
        photo (UploadFile): Photo proof of work start.

    Returns:
        SuccessResponse: If work start is recorded successfully.
        OR
        ErrorResponse: If validation or authentication fails.
    """
    if not current_user.data:
        return current_user

    # Manual validation for work_site_id
    if not work_site_id or not work_site_id.strip():
        return ErrorResponse(code=400, message="work_site_id is required.")
    try:
        work_site_id_int = int(work_site_id)
    except Exception:
        return ErrorResponse(
            code=400, message="Invalid work_site_id format. It must be an integer."
        )

    # Manual validation for latitude
    if not latitude or not latitude.strip():
        return ErrorResponse(code=400, message="latitude is required.")
    try:
        latitude_float = float(latitude)
    except Exception:
        return ErrorResponse(code=400, message="latitude must be a float value.")
    if not (-90 <= latitude_float <= 90):
        return ErrorResponse(code=400, message="latitude must be between -90 and 90.")

    # Manual validation for longitude
    if not longitude or not longitude.strip():
        return ErrorResponse(code=400, message="longitude is required.")
    try:
        longitude_float = float(longitude)
    except Exception:
        return ErrorResponse(code=400, message="longitude must be a float value.")
    if not (-180 <= longitude_float <= 180):
        return ErrorResponse(
            code=400, message="longitude must be between -180 and 180."
        )

    # Photo validation: must be provided and must be a common image format
    if photo is None:
        return ErrorResponse(
            code=400,
            message="photo is required.",
        )
    allowed_exts = (
        ".jpg",
        ".jpeg",
        ".png",
        ".heic",
        ".heif",
        ".webp",
        ".bmp",
        ".gif",
        ".tiff",
    )
    filename = photo.filename.lower() if photo.filename else ""
    if not any(filename.endswith(ext) for ext in allowed_exts):
        return ErrorResponse(
            code=400,
            message="photo must be an image file (jpg, jpeg, png, heic, heif, webp, bmp, gif, tiff).",
        )

    # Build payload as object for start_work
    payload = SimpleNamespace(
        work_site_id=work_site_id_int,
        latitude=latitude_float,
        longitude=longitude_float,
    )

    return start_work(
        payload=payload,
        attendance_db=attendance_db,
        employees_db=employees_db,
        project_db=project_db,
        current_user=current_user.data,
        photo=photo,
    )


@router.post("/end", response_model=SuccessResponse)
async def end_work_route(
    payload: WorkEndRequest,
    attendance_db: Session = Depends(get_attendance_db),
    project_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    """
    POST /end API endpoint to end work progress for an assignment.

    Receives work end details and marks the end of work for the assignment.
    Requires authentication and database dependencies.

    Args:
        payload (WorkEndRequest): The work end details.

    Returns:
        SuccessResponse: If work end is recorded successfully.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return end_work(
        payload=payload,
        attendance_db=attendance_db,
        employees_db=employees_db,
        project_db=project_db,
        current_user=current_user.data,
    )


@router.put("/accept/{work_site_id}", response_model=SuccessResponse)
def accept_work_route(
    work_site_id: int = Path(..., description="Work assignment ID"),
    attendance_db: Session = Depends(get_attendance_db),
    project_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    """
    PUT /accept/{work_site_id} API endpoint to accept a work site and all its open assignments.

    Marks the specified work site as accepted by the authenticated user,
    and automatically accepts all open types and activities assigned to that employee for the site.
    Requires authentication and database dependencies.

    Args:
        work_site_id (int): The work site ID.

    Returns:
        SuccessResponse: If all open assignments for the site are accepted.
        OR
        ErrorResponse: If authentication fails or no open assignments are found.
    """
    if not current_user.data:
        return current_user

    return accept_work(
        work_site_id=work_site_id,
        attendance_db=attendance_db,
        project_db=project_db,
        current_user=current_user.data,
    )


@router.post("/approve", response_model=SuccessResponse)
def approve_work_route(
    payload: list[WorkApprovalRequest],
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    """
    POST /approve API endpoint to approve or reject work assignments.

    Receives a list of approval requests and processes each for the authenticated approver.
    Requires authentication and database dependencies.

    Args:
        payload (list[WorkApprovalRequest]): List of approval/rejection requests.

    Returns:
        SuccessResponse: If approvals are processed successfully.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    return approve_work(
        payload=payload,
        attendance_db=attendance_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/approvals", response_model=SuccessResponse)
def get_work_approvals_route(
    work_site_id: int = Query(..., description="Work site ID"),
    employee_id: int = Query(..., description="Employee ID"),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    """
    GET /approvals API endpoint to fetch approval status for a work site and employee.

    Returns the approval status for each approval step for the specified work site and employee.
    Requires authentication and database dependencies.

    Args:
        work_site_id (int): The work site ID.
        employee_id (int): The employee ID.

    Returns:
        SuccessResponse: Approval status data.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return get_work_approvals(
        work_site_id=work_site_id,
        employee_id=employee_id,
        attendance_db=attendance_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.put("/reject/{work_id}", response_model=SuccessResponse)
def reject_work_route(
    work_id: int = Path(..., description="Work assignment ID"),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
):
    """
    PUT /reject/{work_id} API endpoint to reject a work assignment.

    Marks the specified work assignment as rejected by the authenticated user.
    Requires authentication and database dependencies.

    Args:
        work_id (int): The work assignment ID.

    Returns:
        SuccessResponse: If work assignment is rejected.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return reject_work(
        work_id=work_id, attendance_db=attendance_db, current_user=current_user.data
    )


@router.get("/all", response_model=SuccessResponse)
def get_work_assignments_route(
    filters: WorkAssignmentFilters = Depends(),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Assign work", "View")),
):
    """
    GET /all API endpoint to fetch all work assignments with filters.

    Returns a list of work assignments based on the provided filters.
    Requires authentication, permission, and database dependencies.

    Args:
        filters (WorkAssignmentFilters): Filters for querying work assignments.

    Returns:
        SuccessResponse: List of work assignments.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return get_work_assignments(
        filters=filters.dict(),
        attendance_db=attendance_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


# Employee Work Records
# This endpoint retrieves work records for a specific employee on a given date.
# It includes details about the employee, their job details, and the work progress records.
@router.get("/emp/records", response_model=SuccessResponse)
def get_employee_work_records_route(
    employee_id: int = Query(..., description="Employee ID"),
    work_date: str = Query(..., description="Date in YYYY-MM-DD"),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    """
    GET /emp/records API endpoint to fetch work records for an employee on a given date.

    Returns work records including progress and details for the specified employee and date.
    Requires authentication and database dependencies.

    Args:
        employee_id (int): The employee ID.
        work_date (str): The date in YYYY-MM-DD format.

    Returns:
        SuccessResponse: Work records data.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user
    try:
        query_date = datetime.strptime(work_date, "%Y-%m-%d").date()
    except Exception:
        return ErrorResponse(code=400, message="Invalid date format. Use YYYY-MM-DD.")
    return get_employee_work_records_by_date(
        attendance_db=attendance_db,
        employees_db=employees_db,
        employee_id=employee_id,
        project_db=projects_db,
        work_date=query_date,
    )


@router.get("/{work_id:int}", response_model=SuccessResponse)
def get_work_by_id_route(
    work_id: int = Path(..., description="Work assignment ID"),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Assign work", "View")),
):
    """
    GET /{work_id} API endpoint to fetch details of a specific work assignment.

    Returns detailed information about the specified work assignment.
    Requires authentication, permission, and database dependencies.

    Args:
        work_id (int): The work assignment ID.

    Returns:
        SuccessResponse: Work assignment details.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return get_work_by_id(
        work_id=work_id,
        attendance_db=attendance_db,
        projects_db=projects_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/details", response_model=SuccessResponse)
def get_work_details(
    date: str = Query(..., description="Date in YYYY-MM-DD"),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Assign work", "View")),
):
    """
    GET /details API endpoint to fetch work details for the current employee on a given date.

    Returns work details including assignments and progress for the authenticated employee.
    Requires authentication, permission, and database dependencies.

    Args:
        date (str): The date in YYYY-MM-DD format.

    Returns:
        SuccessResponse: Work details data.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return get_work_details_operation(
        date=date,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


def get_all_statuses():
    status_list = [{"code": code, "name": name} for name, code in STATUSES.items()]
    return SuccessResponse(
        code=200,
        message="Statuses fetched successfully.",
        data=status_list,
        success=True,
    )


@router.get("/statuses", response_model=SuccessResponse)
def get_all_statuses_route(
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return get_all_statuses()


@router.get("/approval/statuses", response_model=SuccessResponse)
def get_work_status_list():
    """
    Returns the list of possible work statuses.
    """
    status_list = [
        {"code": status.value, "name": status.name} for status in WorkApprovalStatus
    ]
    return SuccessResponse(
        code=200,
        message="Work status list fetched successfully.",
        data=status_list,
        success=True,
    )


# this is for sites detail of that employee on that date
@router.get("/sites/{employee_id}", response_model=SuccessResponse)
def get_employee_work_sites_route(
    employee_id: int = Path(..., description="Employee ID"),
    date: str = Query(..., description="Filter work sites by date (YYYY-MM-DD)"),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Assign Work", "View")),
):
    """
    GET /sites/{employee_id} API endpoint to fetch work site details for an employee on a date.

    Returns work site details for the specified employee and date.
    Requires authentication, permission, and database dependencies.

    Args:
        employee_id (int): The employee ID.
        date (str): The date in YYYY-MM-DD format.

    Returns:
        SuccessResponse: Work site details.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return get_work_site_details(
        employee_id=employee_id,
        date=date,
        attendance_db=attendance_db,
        projects_db=projects_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


# this is for progress of that employee on that site on that date
@router.get("/site/progress/{work_site_id}", response_model=SuccessResponse)
def get_work_site_activities_and_progress_route(
    work_site_id: int = Path(..., description="Work Site ID"),
    employee_id: int = Query(..., description="Employee ID"),
    date: str = Query(..., description="Date in YYYY-MM-DD"),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    """
    GET /site/progress/{work_site_id} API endpoint to fetch activities and progress for a work site.

    Returns all activities and their progress records for the specified work site and employee on a date.
    Requires authentication and database dependencies.

    Args:
        work_site_id (int): The work site ID.
        employee_id (int): The employee ID.
        date (str): The date in YYYY-MM-DD format.

    Returns:
        SuccessResponse: Activities and progress data.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return get_work_site_activities_and_progress(
        work_site_id=work_site_id,
        employee_id=employee_id,
        date=date,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user,
    )


@router.get("/site/assigned", response_model=SuccessResponse)
def get_assigned_work_sites_and_types_route(
    filters: AssignedWorkSitesFilters = Depends(),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    """
    GET /site/assigned API endpoint to fetch assigned work sites and types for the current employee.

    Returns all assigned work sites and their types for the authenticated employee.
    Supports pagination plus two filters mirroring ``/work/all``:

    * ``search`` -- case-insensitive partial match on site name / project name.
    * ``status`` -- CSV of status codes or names (e.g. ``WIP`` or ``3,5``) filtered
      against the rolled-up *site* status.

    Requires authentication and database dependencies.

    Returns:
        SuccessResponse: Assigned work sites and types data.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return get_assigned_work_sites_and_types(
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
        filters=filters,
    )


@router.post("/reassign")
def reassign_work_route(
    payload: WorkReassignRequest,
    employee_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Assign Work", "Edit")),
):
    """
    POST /reassign API endpoint to reassign work to a new employee.

    Args:
        payload (WorkReassignRequest): The reassignment details including:
        new_employee_id (int): The ID of the new employee.
        old_employee_id (int): The ID of the old employee who is being replaced.
        work_site_id (int): The ID of the work site.
        type_id List[int]: List of type IDs and type names representing the types to be reassigned.

    Returns:
        SuccessResponse: If reassignment is successful.
        OR
        ErrorResponse: If validation fails.
    """
    return reassign_work(
        payload=payload,
        employee_db=employee_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.get("/site/{work_site_id}/types", response_model=SuccessResponse)
def get_work_site_types(
    work_site_id: int = Path(..., description="Work Site ID"),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    """
    GET /work/site/{work_site_id}/types
    Returns unique types assigned to employees for a work site, with site/project/circle info.
    """
    if not current_user.data:
        return current_user

    return get_work_site_types_operation(
        work_site_id=work_site_id,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.post("/cancel")
def cancel_work_route(
    payload: WorkCancelRequest,
    employee_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Assign Work", "Delete")),
):
    """
    POST /cancel API endpoint to cancel assigned work for an employee.

    Args:
        payload (WorkCancelRequest): The cancellation details including:
        employee_id (int): The ID of the employee whose work is being cancelled.
        work_site_id (int): The ID of the work site.
        type_id List[int]: List of type IDs and type names representing the types to cancel.

    Returns:
        SuccessResponse: If cancellation is successful.
        OR
        ErrorResponse: If validation fails.
    """
    if not current_user.data:
        return current_user

    return cancel_work(
        payload=payload,
        employee_db=employee_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )
