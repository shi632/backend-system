from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.work.helpers import STATUSES
from app.models.model import (
    AssignWork,
    Employee,
    EmployeeJobDetail,
    Type,
    WorkSite,
    WorkSiteActivity,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def reassign_work(
    *,
    payload: dict,
    employee_db: Session,
    attendance_db: Session,
    projects_db: Session,
    current_user,
):
    """
    Reassign work from one employee to another for specified types at a work site.
    """
    old_employee_id = payload.old_employee_id
    new_employee_id = payload.new_employee_id
    work_site_id = payload.work_site_id
    type_list = payload.type_id
    assigner_id = current_user["employee_id"]

    # Validate work site
    work_site = (
        attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
    )
    if not work_site:
        return ErrorResponse(code=404, message="Work site not found.")

    # Validate employees
    # employees = employee_db.query(Employee).filter(Employee.employee_id.in_([old_employee_id, new_employee_id])).all()
    employees = (
        employee_db.query(Employee.employee_id, EmployeeJobDetail.reporting_manager)
        .join(EmployeeJobDetail, Employee.employee_id == EmployeeJobDetail.employee_id)
        .filter(
            Employee.employee_id.in_([old_employee_id, new_employee_id]),
            EmployeeJobDetail.reporting_manager == assigner_id,
        )
        .all()
    )
    emp_map = {e.employee_id: e for e in employees}
    old_emp = emp_map.get(old_employee_id)

    new_emp = emp_map.get(new_employee_id)
    if not old_emp:
        return ErrorResponse(code=404, message="Old employee not found.")
    if not new_emp:
        return ErrorResponse(code=404, message="New employee not found.")

    # Validate reporting manager
    # Only reporting manager of old_employee or new_employee can reassign
    if (
        old_emp.reporting_manager != assigner_id
        and new_emp.reporting_manager != assigner_id
    ):
        return ErrorResponse(
            code=403,
            message="You are not the reporting manager of the old or new employee.",
        )

    # Validate type(s)
    type_ids = [t.id for t in type_list]
    types = projects_db.query(Type).filter(Type.id.in_(type_ids)).all()

    not_found_types = []
    found_type_ids = []
    # --- Reassignment Logic ---
    for t in type_list:
        type_id = t.id
        type_name = getattr(t, "name", None)
        # Find all assignments for old_employee for this work_site and type
        # Need to join AssignWork and WorkSiteActivity to get type_id
        work_activities = (
            attendance_db.query(WorkSiteActivity)
            .filter(
                WorkSiteActivity.work_site_id == work_site_id,
                WorkSiteActivity.type_id == type_id,
            )
            .all()
        )
        if not work_activities:
            not_found_types.append({"id": type_id, "name": type_name})
            continue

        work_activity_ids = [wa.id for wa in work_activities]
        assignments = (
            attendance_db.query(AssignWork)
            .filter(
                AssignWork.employee_id == old_employee_id,
                AssignWork.work_site_id == work_site_id,
                AssignWork.work_id.in_(work_activity_ids),
                AssignWork.status != STATUSES["REASSIGNED"],
            )
            .all()
        )
        if not assignments:
            not_found_types.append({"id": type_id, "name": type_name})
            continue

        found_type_ids.append(type_id)
        # Update old assignments to REASSIGNED
        for a in assignments:
            a.status = STATUSES["REASSIGNED"]
            attendance_db.add(a)

        # --- Begin: Determine status based on existing WIP for this work_site_id ---
        wip_exists = (
            attendance_db.query(AssignWork)
            .filter(
                AssignWork.work_site_id == work_site_id,
                AssignWork.status == STATUSES["WIP"],
            )
            .first()
        )
        if wip_exists:
            assign_status = STATUSES["WIP"]
        else:
            assign_status = STATUSES["OPEN"]
        # --- End: Determine status based on existing WIP for this work_site_id ---

        # Create new assignments for new employee for each activity
        for wa in work_activities:
            new_assignment = AssignWork(
                id=generate_random_digit_id(employee_db),
                employee_id=new_employee_id,
                work_site_id=work_site_id,
                work_id=wa.id,
                status=assign_status,
                assigned_by=assigner_id,
                created_at=wa.created_at,  # or datetime.utcnow() if you want new timestamp
            )
            attendance_db.add(new_assignment)

    attendance_db.commit()

    # Build a unified type list with message and success per type
    type_status_map = {t.id: t.name for t in types}
    type_response = []
    for t in type_list:
        if t.id in found_type_ids:
            type_response.append(
                {
                    "id": t.id,
                    "name": type_status_map.get(t.id, t.name),
                    "message": "Work reassigned successfully.",
                    "success": True,
                }
            )
        else:
            type_response.append(
                {
                    "id": t.id,
                    "name": type_status_map.get(t.id, t.name),
                    "message": "No assignments found for this type.",
                    "success": False,
                }
            )

    if not found_type_ids:
        code = 404
        message = "No assignments found for given type(s)."
        success = False
    elif not_found_types:
        code = 200
        missing_names = [t["name"] for t in not_found_types]
        message = (
            "Work reassigned for available types."
            f"No assignments found for type(s): {', '.join(missing_names)}."
        )
        success = True
    else:
        code = 200
        # Simplify message if only one type and all succeeded
        if len(type_response) == 1 and type_response[0]["success"]:
            message = "Work reassigned successfully."
        else:
            message = "Work reassigned successfully for all types."
        success = True

    response_cls = SuccessResponse if success else ErrorResponse
    return response_cls(
        code=code,
        message=message,
        data={
            "old_employee_id": old_employee_id,
            "new_employee_id": new_employee_id,
            "work_site_id": work_site_id,
            "type": type_response,
        },
        success=success,
    )


def cancel_work(
    *,
    payload: dict,
    employee_db: Session,
    attendance_db: Session,
    projects_db: Session,
    current_user,
):
    """
    Cancel assigned work for specified types at a work site.
    """
    employee_id = payload.employee_id
    work_site_id = payload.work_site_id
    type_list = payload.type_id
    canceller_id = current_user["employee_id"]

    cancel_status = STATUSES["CANCELLED"]
    if cancel_status is None:
        return ErrorResponse(code=400, message="CANCELLED status is not configured.")

    work_site = (
        attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
    )
    if not work_site:
        return ErrorResponse(code=404, message="Work site not found.")

    employee = (
        employee_db.query(Employee.employee_id, EmployeeJobDetail.reporting_manager)
        .join(EmployeeJobDetail, Employee.employee_id == EmployeeJobDetail.employee_id)
        .filter(Employee.employee_id == employee_id)
        .first()
    )
    if not employee:
        return ErrorResponse(code=404, message="Employee not found.")

    user_role = str(current_user.get("role", "")).lower()

    # PM can only cancel work of employees reporting to them
    if user_role == "pm":
        if employee.reporting_manager != canceller_id:
            return ErrorResponse(
                code=403, message="You are not the reporting manager of this employee."
            )

    type_ids = [t.id for t in type_list]
    types = projects_db.query(Type).filter(Type.id.in_(type_ids)).all()

    not_found_types = []
    found_type_ids = []

    for t in type_list:
        type_id = t.id
        type_name = getattr(t, "name", None)

        work_activities = (
            attendance_db.query(WorkSiteActivity)
            .filter(
                WorkSiteActivity.work_site_id == work_site_id,
                WorkSiteActivity.type_id == type_id,
            )
            .all()
        )
        if not work_activities:
            not_found_types.append({"id": type_id, "name": type_name})
            continue

        work_activity_ids = [wa.id for wa in work_activities]
        assignments = (
            attendance_db.query(AssignWork)
            .filter(
                AssignWork.employee_id == employee_id,
                AssignWork.work_site_id == work_site_id,
                AssignWork.work_id.in_(work_activity_ids),
                AssignWork.status.notin_(
                    [STATUSES["CANCELLED"], STATUSES["COMPLETED"]]
                ),
            )
            .all()
        )
        if not assignments:
            not_found_types.append({"id": type_id, "name": type_name})
            continue

        found_type_ids.append(type_id)
        for a in assignments:
            a.status = cancel_status
            a.cancelled_by = canceller_id
            a.cancelled_at = func.now()

    attendance_db.commit()

    type_status_map = {t.id: t.name for t in types}
    type_response = []
    for t in type_list:
        if t.id in found_type_ids:
            type_response.append(
                {
                    "id": t.id,
                    "name": type_status_map.get(t.id, t.name),
                    "message": "Work cancelled successfully.",
                    "success": True,
                }
            )
        else:
            type_response.append(
                {
                    "id": t.id,
                    "name": type_status_map.get(t.id, t.name),
                    "message": "No assignments found for this type.",
                    "success": False,
                }
            )

    if not found_type_ids:
        code = 404
        message = "No assignments found for given type(s)."
        success = False
    elif not_found_types:
        code = 200
        missing_names = [t["name"] for t in not_found_types]
        message = (
            "Work cancelled for available types."
            f"No assignments found for type(s): {', '.join(missing_names)}."
        )
        success = True
    else:
        code = 200
        if len(type_response) == 1 and type_response[0]["success"]:
            message = "Work cancelled successfully."
        else:
            message = "Work cancelled successfully for all types."
        success = True

    response_cls = SuccessResponse if success else ErrorResponse
    return response_cls(
        code=code,
        message=message,
        data={
            "employee_id": employee_id,
            "work_site_id": work_site_id,
            "type": type_response,
        },
        success=success,
    )
