from datetime import datetime

from sqlalchemy.orm import Session

from app.models.model import (
    Attendance,
    AttendanceApproval,
    Employee,
    EmployeeRole,
    Role,
)
from app.schemas.attendance import AttendanceApprovalRequest, AttendanceApprovalResponse
from app.utils.firebase import notify_employee
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def approve_attendance(
    *,
    attendance_id: int,
    payload: AttendanceApprovalRequest,
    attendance_db: Session,
    employees_db: Session,
    roles_db: Session,
    current_user,
):
    # Fetch attendance record
    attendance = (
        attendance_db.query(Attendance).filter(Attendance.id == attendance_id).first()
    )
    if not attendance:
        return ErrorResponse(
            code=404, message="Attendance record not found.", success=False
        )

    user_role = str(current_user.get("role", "")).lower()

    # Permission checks based on the new hierarchy
    if user_role not in ("pm", "ops", "hr", "admin"):
        return ErrorResponse(
            code=403,
            message="Only PM, OPS, HR, or Admin can approve/reject/mark attendance.",
            success=False,
        )

    # Determine the current step in the approval hierarchy
    last_approval = (
        attendance_db.query(AttendanceApproval)
        .filter(AttendanceApproval.attendance_id == attendance_id)
        .order_by(AttendanceApproval.approved_at.desc())
        .first()
    )

    if not last_approval:
        current_step = "PM"
    elif last_approval.step == "PM" and last_approval.status == payload.status.value:
        current_step = "OPS"
    elif last_approval.step == "OPS":
        current_step = "HR"  # Ensure HR is the next step after OPS
    else:
        current_step = last_approval.step

    # Check if HR has already acted
    hr_action_exists = (
        attendance_db.query(AttendanceApproval)
        .filter(
            AttendanceApproval.attendance_id == attendance_id,
            AttendanceApproval.step == "HR",
        )
        .first()
    )

    # Role-specific rules
    if user_role == "pm":
        # Prevent duplicate action by PM
        if last_approval and last_approval.approver_id == current_user["employee_id"]:
            return ErrorResponse(
                code=400,
                message="You have already performed this action.",
                success=False,
            )
        if current_step != "PM":
            return ErrorResponse(
                code=403,
                message="PM can only approve/reject only once.",
                success=False,
            )
    elif user_role == "ops":
        # Check if HR has already acted
        if hr_action_exists:
            return ErrorResponse(
                code=403,
                message="OPS cannot approve/reject after HR has already acted.",
                success=False,
            )
        # Allow OPS to act multiple times until HR acts
        if current_step not in ("OPS", "HR", "PM"):
            return ErrorResponse(
                code=403,
                message="OPS can only approve/reject after PM approval.",
                success=False,
            )
    elif user_role == "hr":
        # Ensure HR can act after OPS
        if current_step != "HR":
            return ErrorResponse(
                code=403,
                message="HR can only approve/reject after OPS approval.",
                success=False,
            )
    elif user_role == "admin":
        pass  # Admin can approve/reject at any stage

    # Set step value based on user role
    step_value = user_role.upper()

    # Insert approval record (history)
    approval = AttendanceApproval(
        id=generate_random_digit_id(employees_db),
        attendance_id=attendance_id,
        employee_id=attendance.employee_id,  # Set employee_id from Attendance
        approver_id=current_user["employee_id"],
        status=payload.status.value,  # store as int in DB
        approved_at=datetime.utcnow(),
        remarks=payload.remarks if payload.remarks else None,
        step=step_value,
    )

    attendance_db.add(approval)
    attendance_db.commit()
    attendance_db.refresh(approval)

    # NOTE: We intentionally do NOT overwrite `attendance.status` here.
    # `attendance.status` is the employee-marked status and must remain
    # untouched. The approver's decision lives in the `attendance_approvals`
    # table and read endpoints derive the approval status from the latest
    # AttendanceApproval row for that attendance_id.

    # Notify employee about attendance approval
    try:
        notify_employee(
            employees_db,
            attendance.employee_id,
            "Attendance Update",
            f"Your attendance status has been updated to {payload.status.name}.",
            {"attendance_id": str(attendance_id)},
        )
    except Exception:
        pass

    # Fetch approver details for current user
    emp_name = ""
    role_name = ""
    if employees_db:
        emp = (
            employees_db.query(Employee.short_name)
            .filter(Employee.employee_id == current_user["employee_id"])
            .first()
        )
        if emp:
            emp_name = emp.short_name
    if roles_db:
        role = (
            roles_db.query(EmployeeRole.employee_id, Role.role_name)
            .join(Role, EmployeeRole.role_id == Role.id)
            .filter(
                EmployeeRole.employee_id == current_user["employee_id"],
                EmployeeRole.is_active == 1,
                Role.is_active == 1,
            )
            .first()
        )
        if role:
            role_name = role.role_name

    approval_response = AttendanceApprovalResponse(
        id=approval.id,
        attendance_id=approval.attendance_id,
        step=approval.step,
        approver={
            "id": approval.approver_id,
            "name": emp_name,
            "role": role_name,
        },
        status=payload.status.value,  # return as Enum name (string)
        approved_at=approval.approved_at,
        remarks=approval.remarks,
    )

    # Use Enum name for message
    message = f"Attendance marked as {payload.status.name}."

    return SuccessResponse(
        code=200,
        message=message,
        data=approval_response,
        success=True,
    )


def get_attendance_approvals(
    *,
    attendance_id: int,
    attendance_db: Session,
    employees_db: Session = None,
    roles_db: Session = None,
    current_user=None,
):
    # Fetch attendance record
    attendance = (
        attendance_db.query(Attendance).filter(Attendance.id == attendance_id).first()
    )
    if not attendance:
        return ErrorResponse(
            code=404,
            message="Attendance record not found.",
            success=False,
        )

    # If PM, ensure the attendance is associated to an employee reporting to them
    if current_user and str(current_user.get("role", "")).lower() == "pm":
        if employees_db:
            from app.models.model import EmployeeJobDetail

            reporting_manager = (
                employees_db.query(EmployeeJobDetail.reporting_manager)
                .filter(EmployeeJobDetail.employee_id == attendance.employee_id)
                .scalar()
            )
            if reporting_manager != current_user["employee_id"]:
                return ErrorResponse(
                    code=403,
                    message="You are not authorized to view this attendance record.",
                    success=False,
                )

    # Fetch latest approval per user for this attendance_id
    subquery = (
        attendance_db.query(
            AttendanceApproval.approver_id,
            AttendanceApproval.attendance_id,
            AttendanceApproval.status,
            AttendanceApproval.remarks,
            AttendanceApproval.approved_at,
            AttendanceApproval.id,
            AttendanceApproval.step,
        )
        .filter(AttendanceApproval.attendance_id == attendance_id)
        .order_by(AttendanceApproval.approver_id, AttendanceApproval.approved_at.desc())
        .distinct(AttendanceApproval.approver_id)
        .subquery()
    )

    latest_approvals = (
        attendance_db.query(AttendanceApproval)
        .join(subquery, AttendanceApproval.id == subquery.c.id)
        .all()
    )

    # Map step to approval object
    step_to_approval = {a.step: a for a in latest_approvals}

    # Expected steps: PM, OPS, HR, ADMIN (in the defined hierarchy)
    expected_steps = ["PM", "OPS", "HR", "ADMIN"]

    # Prepare employee and role maps
    approver_ids = [a.approver_id for a in latest_approvals]
    emp_map, role_map = {}, {}
    if employees_db and roles_db and approver_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(approver_ids))
            .all()
        )
        emp_map = {e.employee_id: e.short_name for e in employees}

        roles = (
            roles_db.query(EmployeeRole.employee_id, Role.role_name)
            .join(Role, EmployeeRole.role_id == Role.id)
            .filter(
                EmployeeRole.employee_id.in_(approver_ids),
                EmployeeRole.is_active == 1,
                Role.is_active == 1,
            )
            .all()
        )
        role_map = {r.employee_id: r.role_name for r in roles}

    # Final data list
    data = []

    for step in expected_steps:
        approval = step_to_approval.get(step)
        if approval:
            data.append(
                AttendanceApprovalResponse(
                    id=approval.id,
                    attendance_id=approval.attendance_id,
                    step=approval.step,
                    approver={
                        "id": approval.approver_id,
                        "name": emp_map.get(approval.approver_id, ""),
                        "role": role_map.get(approval.approver_id, ""),
                    },
                    status=approval.status,
                    approved_at=approval.approved_at,
                    remarks=approval.remarks,
                )
            )
        else:
            # If no approval yet for this step
            data.append(
                AttendanceApprovalResponse(
                    id=None,
                    attendance_id=attendance_id,
                    step=step,
                    approver=None,
                    status=None,
                    approved_at=None,
                    remarks=None,
                )
            )

    return SuccessResponse(
        code=200,
        message="Attendance approvals fetched successfully.",
        data=data,
        success=True,
    )
