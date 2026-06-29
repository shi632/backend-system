from datetime import datetime

from sqlalchemy.orm import Session

from app.models.model import AssignWork, Employee, WorkApproval, WorkSite
from app.schemas.work import (
    WorkApprovalRequest,
    WorkApprovalResponse,
    WorkApprovalStatus,
    WorkApprovalStep,
)
from app.utils.firebase import notify_employee
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def approve_work(
    *,
    payload: WorkApprovalRequest,
    attendance_db: Session,
    employees_db: Session,
    current_user,
):
    # Support both single and bulk approval
    approval_payloads = payload if isinstance(payload, list) else [payload]
    results = []

    for single_payload in approval_payloads:
        work_site_id = single_payload.work_site_id
        employee_id = single_payload.employee_id
        type_id = single_payload.type_id  # Accept and store type_id directly

        # Fetch work site and employee

        work_site = (
            attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
        )
        if not work_site:
            results.append(
                ErrorResponse(
                    code=404, message="Work site not found.", success=False
                ).dict()
            )
            continue

        employee = (
            employees_db.query(Employee)
            .filter(Employee.employee_id == employee_id)
            .first()
        )
        if not employee:
            results.append(
                ErrorResponse(
                    code=404, message="Employee not found.", success=False
                ).dict()
            )
            continue

        user_role = str(current_user.get("role", "")).lower()

        # PM can only approve work of employees reporting to them
        if user_role == "pm":
            from app.models.model import EmployeeJobDetail

            try:
                reporting_manager = (
                    employees_db.query(EmployeeJobDetail.reporting_manager)
                    .filter(EmployeeJobDetail.employee_id == employee_id)
                    .scalar()
                )
            except Exception:
                results.append(
                    ErrorResponse(
                        code=500,
                        message="Reporting manager information is not available. Please contact admin.",
                        success=False,
                    ).dict()
                )
                continue
            if reporting_manager != current_user["employee_id"]:
                results.append(
                    ErrorResponse(
                        code=403,
                        message="You are not authorized to approve this work. Only the reporting manager (PM) can approve.",
                        success=False,
                    ).dict()
                )
                continue

        # Only fetch AssignWork if needed (for existence check)
        assign_work = (
            attendance_db.query(AssignWork)
            .filter(
                AssignWork.work_site_id == work_site_id,
                AssignWork.employee_id == employee_id,
                # AssignWork.type_id == type_id,  # Uncomment if needed
            )
            .first()
        )
        if not assign_work:
            # Try to fetch type name for better error context
            error_data = {
                "work_site_id": work_site_id,
                "type_id": type_id,
                "employee_id": employee_id,
                "step": "",
                "approver_id": None,
                "status": None,
                "approved_at": None,
                "remarks": "",
            }
            results.append(
                ErrorResponse(
                    code=404,
                    message="Work assignment not found.",
                    data=error_data,
                    success=False,
                ).dict()
            )
            continue

        # PM can approve/reject once for a given work_site, employee, type
        if user_role == "pm":
            pm_approval_exists = (
                attendance_db.query(WorkApproval)
                .filter(
                    WorkApproval.work_site_id == work_site_id,
                    WorkApproval.employee_id == employee_id,
                    WorkApproval.type_id == type_id,
                    WorkApproval.approver_id == current_user["employee_id"],
                    WorkApproval.step == WorkApprovalStep.PM.value,
                )
                .first()
            )
            if pm_approval_exists:
                results.append(
                    ErrorResponse(
                        code=400,
                        message="You have already approved/rejected this as PM.",
                        success=False,
                    ).dict()
                )
                continue

        # Determine approval step for this work site and employee
        last_approval = (
            attendance_db.query(WorkApproval)
            .filter(
                WorkApproval.work_site_id == work_site_id,
                WorkApproval.employee_id == employee_id,
                WorkApproval.type_id == type_id,  # <-- Add type_id filter
                WorkApproval.step.in_(
                    [WorkApprovalStep.PM.value, WorkApprovalStep.OPS.value, "ADMIN"]
                ),
            )
            .order_by(WorkApproval.approved_at.desc())
            .first()
        )

        # Approval step logic
        if not last_approval:
            current_step = WorkApprovalStep.PM
        elif (
            last_approval.step == WorkApprovalStep.PM
            and last_approval.status == WorkApprovalStatus.APPROVED
        ):
            current_step = WorkApprovalStep.OPS
        elif last_approval.status == WorkApprovalStatus.REJECTED:
            current_step = last_approval.step
        else:
            current_step = last_approval.step

        # Check last approval by this user for this work site, employee, and type (no step filter)
        last_user_approval = (
            attendance_db.query(WorkApproval)
            .filter(
                WorkApproval.work_site_id == work_site_id,
                WorkApproval.employee_id == employee_id,
                WorkApproval.type_id == type_id,  # <-- Add type_id filter
                WorkApproval.approver_id == current_user["employee_id"],
            )
            .order_by(WorkApproval.approved_at.desc())
            .first()
        )

        print("last_user_approval:", last_user_approval)

        if (
            last_user_approval
            and last_user_approval.status == single_payload.status.value
        ):
            action = (
                "approved"
                if single_payload.status == WorkApprovalStatus.APPROVED
                else "rejected"
            )
            results.append(
                ErrorResponse(
                    code=400,
                    message=f"You already {action} this.",
                    success=False,
                ).dict()
            )
            continue

        # Permission checks
        if user_role not in ("admin", "pm", "ops"):
            results.append(
                ErrorResponse(
                    code=403,
                    message="You are not authorized to approve/reject a work.",
                    success=False,
                ).dict()
            )
            continue
        # Admin can always approve/reject
        if user_role == "admin":
            pass
        # OPS can only approve/reject if there is at least one PM action for this work_site, employee, and type
        elif user_role == "ops":
            pm_action_exists = (
                attendance_db.query(WorkApproval)
                .filter(
                    WorkApproval.work_site_id == work_site_id,
                    WorkApproval.employee_id == employee_id,
                    WorkApproval.type_id == type_id,
                    WorkApproval.step == WorkApprovalStep.PM.value,
                )
                .first()
            )
            admin_action_exists = (
                attendance_db.query(WorkApproval)
                .filter(
                    WorkApproval.work_site_id == work_site_id,
                    WorkApproval.employee_id == employee_id,
                    WorkApproval.type_id == type_id,
                    WorkApproval.step == "ADMIN",
                )
                .first()
            )
            if not pm_action_exists:
                results.append(
                    ErrorResponse(
                        code=403,
                        message="OPS can only approve/reject after PM action.",
                        success=False,
                    ).dict()
                )
                continue
            if admin_action_exists:
                results.append(
                    ErrorResponse(
                        code=403,
                        message="OPS cannot approve/reject after Admin action.",
                        success=False,
                    ).dict()
                )
                continue
        # PM can approve/reject at any stage (including after OPS)
        elif user_role == "pm":
            pass
        else:
            results.append(
                ErrorResponse(
                    code=403,
                    message="You are not authorized to approve/reject a work.",
                    success=False,
                ).dict()
            )
            continue

        # Set step_value based on user role (not on current_step)
        if user_role == "admin":
            step_value = "ADMIN"
        elif user_role == "pm":
            step_value = WorkApprovalStep.PM.value
        elif user_role == "ops":
            step_value = WorkApprovalStep.OPS.value
        else:
            step_value = str(current_step)

        # Insert approval record for this work site, employee, and type
        approval = WorkApproval(
            id=generate_random_digit_id(employees_db),
            work_site_id=work_site_id,
            employee_id=employee_id,
            type_id=type_id,  # Store type_id directly
            step=step_value,
            approver_id=current_user["employee_id"],
            status=single_payload.status.value,
            approved_at=datetime.utcnow(),
            remarks=single_payload.remarks,
        )
        attendance_db.add(approval)
        attendance_db.commit()
        attendance_db.refresh(approval)

        # Notify employee about work approval
        if single_payload.status == WorkApprovalStatus.APPROVED:
            try:
                notify_employee(
                    employees_db,
                    employee_id,
                    "Work Approved",
                    "Your work has been approved.",
                    {"work_site_id": work_site_id},
                )
            except Exception:
                pass

        message = (
            "Work approved successfully."
            if single_payload.status == WorkApprovalStatus.APPROVED
            else "Work rejected successfully."
        )

        results.append(
            SuccessResponse(
                code=200,
                message=message,
                data=WorkApprovalResponse(
                    id=approval.id,
                    work_site_id=approval.work_site_id,
                    type_id=approval.type_id,  # Use type_id directly
                    employee_id=approval.employee_id,
                    step=approval.step,
                    approver_id=approval.approver_id,
                    status=approval.status,
                    approved_at=approval.approved_at,
                    remarks=approval.remarks,
                ),
                success=True,
            ).dict()
        )

    # If only one item, return as object for backward compatibility
    if len(results) == 1:
        return results[0]
    return SuccessResponse(
        code=200,
        message="Bulk work approval processed.",
        data=results,
        success=True,
    )


def get_work_approvals(
    *,
    work_site_id: int,
    employee_id: int,
    attendance_db: Session,
    employees_db: Session = None,
    roles_db: Session = None,
    current_user=None,
):
    # Fetch work site record
    work_site = (
        attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
    )
    if not work_site:
        return ErrorResponse(
            code=404,
            message="Work site not found.",
            success=False,
        )
    # If PM, ensure the employee is reporting to them
    if current_user and str(current_user.get("role", "")).lower() == "pm":
        from app.models.model import EmployeeJobDetail

        reporting_manager = None
        if employees_db:
            reporting_manager = (
                employees_db.query(EmployeeJobDetail.reporting_manager)
                .filter(EmployeeJobDetail.employee_id == employee_id)
                .scalar()
            )
        if reporting_manager != current_user["employee_id"]:
            return ErrorResponse(
                code=403,
                message="You are not authorized to view this work approval.",
                success=False,
            )

    # Fetch only the latest approval per user for this work_site_id and employee_id
    subquery = (
        attendance_db.query(
            WorkApproval.approver_id,
            WorkApproval.work_site_id,
            WorkApproval.employee_id,
            WorkApproval.step,
            WorkApproval.status,
            WorkApproval.remarks,
            WorkApproval.approved_at,
            WorkApproval.id,
        )
        .filter(
            WorkApproval.work_site_id == work_site_id,
            WorkApproval.employee_id == employee_id,
        )
        .order_by(WorkApproval.approver_id, WorkApproval.approved_at.desc())
        .distinct(WorkApproval.approver_id)
        .subquery()
    )

    latest_approvals = (
        attendance_db.query(WorkApproval)
        .join(subquery, WorkApproval.id == subquery.c.id)
        .all()
    )

    # Map step to approval object
    step_to_approval = {a.step: a for a in latest_approvals}

    # Define expected steps (adjust as per your flow)
    expected_steps = ["ADMIN", "OPS", "PM"]

    # Final data list
    data = []

    for step in expected_steps:
        approval = step_to_approval.get(step)
        if approval:
            data.append(
                WorkApprovalResponse(
                    id=approval.id,
                    work_site_id=approval.work_site_id,
                    type_id=approval.type_id,  # Use type_id directly
                    employee_id=approval.employee_id,
                    step=approval.step,
                    approver_id=approval.approver_id,
                    status=approval.status,
                    approved_at=approval.approved_at,
                    remarks=approval.remarks,
                )
            )
        else:
            # If no approval yet for this step
            data.append(
                WorkApprovalResponse(
                    id=None,
                    work_site_id=work_site_id,
                    type_id=None,
                    employee_id=employee_id,
                    step=step,
                    approver_id=None,
                    status=None,
                    approved_at=None,
                    remarks=None,
                )
            )

    return SuccessResponse(
        code=200,
        message="Work approvals fetched successfully.",
        data=data,
        success=True,
    )
