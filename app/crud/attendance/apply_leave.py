import os
from datetime import date, datetime
from typing import Optional
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.model import Attendance, Employee, LeaveApplication
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def apply_leave(
    *,
    leave_type: str,
    from_date: date,
    to_date: date,
    reason: Optional[str],
    attachment: Optional[object],
    attendance_db: Session,
    employees_db: Session,
    current_user: dict,
):
    """
    Apply for leave and create an entry in the leave_applications table.

    Args:
        employee_id (int): ID of the employee applying for leave.
        leave_type (str): Type of leave (Sick, Casual).
        from_date (date): Start date of the leave.
        to_date (date): End date of the leave.
        reason (Optional[str]): Reason for the leave (optional).
        attachment (Optional[object]): File object for the attachment (optional).
        attendance_db (Session): Database session for attendance-related queries.
        employees_db (Session): Database session for employee-related queries.

    Returns:
        SuccessResponse or ErrorResponse: Response indicating success or failure.
    """
    # Extract employee_id from current_user
    employee_id = current_user.get("employee_id")

    # Validate employee
    employee = (
        employees_db.query(Employee)
        .filter(Employee.employee_id == employee_id, Employee.is_active == 1)
        .first()
    )
    if not employee:
        return ErrorResponse(code=404, message="Employee not found.")

    # Check if leave dates overlap with existing leave applications
    overlapping_leave = (
        attendance_db.query(LeaveApplication)
        .filter(
            LeaveApplication.employee_id == employee_id,
            LeaveApplication.from_date <= to_date,
            LeaveApplication.to_date >= from_date,
        )
        .first()
    )
    if overlapping_leave:
        return ErrorResponse(
            code=400,
            message="Leave dates overlap with an existing leave application.",
        )

    # Save attachment file if provided
    attachment_path = None
    if attachment:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        photos_dir = os.path.join(
            base_dir,
            "..",
            "..",
            "static",
            "apply_leave_photos",
            str(employee_id),
        )
        os.makedirs(photos_dir, exist_ok=True)
        ext = (
            os.path.splitext(attachment.filename)[1]
            if hasattr(attachment, "filename")
            else ".jpg"
        )
        unique_name = f"{uuid4().hex}{ext}"
        photo_path = os.path.join(photos_dir, unique_name)
        with open(photo_path, "wb") as f:
            f.write(attachment.file.read())
        # Store relative path in DB (relative to backend root)
        backend_root = os.path.abspath(os.path.join(base_dir, "..", ".."))
        attachment_path = os.path.relpath(photo_path, backend_root)

    # Create a new leave application entry
    leave_application = LeaveApplication(
        id=generate_random_digit_id(employees_db),
        employee_id=employee_id,
        type=leave_type,
        from_date=from_date,
        to_date=to_date,
        reason=reason if reason else None,  # Store as null if not provided
        attachment=(
            attachment_path if attachment_path else None
        ),  # Store as null if not provided
    )
    try:
        attendance_db.add(leave_application)
        attendance_db.commit()
        attendance_db.refresh(leave_application)
    except IntegrityError:
        attendance_db.rollback()
        return ErrorResponse(
            code=500,
            message="Failed to apply leave due to a database error.",
        )

    # Create a single entry in the attendance table for the leave
    attendance_entry = Attendance(
        id=generate_random_digit_id(employees_db),
        employee_id=employee_id,
        leave_id=leave_application.id,
        checkin_time=None,
        checkout_time=None,
        checkin_latitude=None,
        checkin_longitude=None,
        checkout_latitude=None,
        checkout_longitude=None,
        status=0,  # Default status
        created_at=datetime.utcnow(),  # Use the current timestamp
    )
    attendance_db.add(attendance_entry)
    attendance_db.commit()

    # Add employee details to the response
    return SuccessResponse(
        code=200,
        message="Leave applied successfully.",
        data={
            "employee_id": employee.employee_id,
            "employee_name": employee.short_name,
            "leave_id": leave_application.id,
            "photo_path": attachment_path,
            "created_at": leave_application.created_at,
            "updated_at": leave_application.updated_at,
        },
    )
