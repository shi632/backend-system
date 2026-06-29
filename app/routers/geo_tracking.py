from typing import Optional

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.crud.geo_tracking import (
    get_employee_live_details,
    get_employee_locations_by_date,
    store_employee_location,
)
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_geo_tracking_db,
    get_projects_db,
)
from app.schemas.geo_tracking import GeoTrackingInput
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import ErrorResponse, SuccessResponse

router = APIRouter()


@router.post(
    "/location",
    response_model=SuccessResponse,
)
def store_location(
    payload: GeoTrackingInput,
    current_user: dict = Depends(get_current_user),
    employee_db: Session = Depends(get_employees_db),
    geo_tracking_db: Session = Depends(get_geo_tracking_db),
):
    """
    POST /location API endpoint to store an employee's location.

    Receives location data in the request payload and stores it for the
    authenticated employee.
    Requires authentication and database dependencies for employees and geo tracking.

    Args:
        payload (GeoTrackingInput): The location data to be stored.

    Returns:
        SuccessResponse: Response indicating successful storage of location data.
        OR
        ErrorResponse: If authentication fails or user data is missing.
    """
    if not current_user.data:
        return current_user

    return store_employee_location(
        current_user=current_user.data,
        employee_db=employee_db,
        geo_tracking_db=geo_tracking_db,
        location=payload,
    )


@router.get(
    "/locations",
    response_model=SuccessResponse,
)
def get_locations(
    employee_id: str,  # Accept as string for manual validation
    date: str,
    current_user: dict = Depends(get_current_user),
    geo_tracking_db: Session = Depends(get_geo_tracking_db),
):
    """
    GET /locations API endpoint to retrieve an employee's locations for a specific date.

    Accepts employee_id and date as query parameters and returns the location data
    for the specified employee on the given date.
    Requires authentication and geo tracking database dependency.

    Query parameters:
        employee_id (str): The ID of the employee whose locations are to be retrieved.
        date (str): The date (in YYYY-MM-DD format) for which to retrieve location data.

    Returns:
        SuccessResponse: Response containing the location data for the employee on the
        specified date.
        OR
        ErrorResponse: If validation fails for employee_id or date, or if authentication fails.
    """
    if not current_user.data:
        return current_user

    # Validate employee_id is integer
    try:
        employee_id_int = int(employee_id)
    except (TypeError, ValueError):
        return ErrorResponse(code=400, message="Employee ID must be a valid integer")

    # Validate date format (YYYY-MM-DD)
    from datetime import datetime

    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return ErrorResponse(code=400, message="Date must be in YYYY-MM-DD format")

    return get_employee_locations_by_date(
        geo_tracking_db=geo_tracking_db, employee_id=employee_id_int, date=date
    )


@router.get(
    "/employees/{employee_id}/locations",
    response_model=SuccessResponse,
)
def get_employee_live_location_details(
    employee_id: int = Path(..., ge=1, description="Employee ID"),
    date: Optional[str] = Query(
        None, description="ISO date (YYYY-MM-DD). Defaults to today (UTC)."
    ),
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    geo_tracking_db: Session = Depends(get_geo_tracking_db),
    permission: None = Depends(require_permission("Attendance", "View")),
):
    """
    GET /geo-tracking/employees/{employee_id}/locations

    Detail view used when the user clicks an employee on the live tracking
    screen. Returns the employee's profile snapshot, latest location, and the
    deduplicated location track for the requested date (default today).
    """
    if not current_user.data:
        return current_user

    return get_employee_live_details(
        employee_id=employee_id,
        date_str=date,
        current_user=current_user.data,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        geo_tracking_db=geo_tracking_db,
    )
