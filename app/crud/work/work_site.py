from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import (
    Activity,
    AssignWork,
    Circle,
    Employee,
    EmployeeJobDetail,
    Project,
    Site,
    Type,
    WorkApproval,
    WorkProgress,
    WorkSite,
    WorkSiteActivity,
)
from app.schemas.work import WorkApprovalStatus
from app.utils.response import ErrorResponse, SuccessResponse

from .helpers import calculate_site_status_from_assignments, get_status_name


def get_work_site_details(
    *,
    employee_id: int,
    date: str,
    attendance_db: Session,
    projects_db: Session,
    employees_db: Session,
    current_user,
):
    """
    Fetch work site details for a given employee and date, including start and end times
    for each site based on created_at field.
    """
    # Parse the date filter
    try:
        date_filter = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        return ErrorResponse(
            code=400, message="Invalid date format. Use YYYY-MM-DD.", success=False
        )

    # Fetch employee details with job details in a single query
    employee_data = (
        employees_db.query(
            Employee.employee_id,
            Employee.short_name,
            Employee.phone,
            EmployeeJobDetail.designation,
            EmployeeJobDetail.date_of_joining,
            EmployeeJobDetail.reporting_manager.label("reporting_manager_id"),
            EmployeeJobDetail.circle_id.label("circle_id"),
        )
        .join(EmployeeJobDetail, Employee.employee_id == EmployeeJobDetail.employee_id)
        .filter(Employee.employee_id == employee_id, Employee.is_active == 1)
        .first()
    )

    if not employee_data:
        return ErrorResponse(code=404, message="Employee not found", success=False)

    # Fetch signin and signout time from Attendance table for the given employee and date
    from app.models.model import (  # Ensure AttendanceApproval is imported
        Attendance,
        AttendanceApproval,
    )

    attendance_record = (
        attendance_db.query(Attendance)
        .filter(
            Attendance.employee_id == employee_id,
            func.date(Attendance.created_at) == date_filter,
        )
        .order_by(Attendance.updated_at.desc())
        .first()
    )
    signin_time = (
        attendance_record.checkin_time
        if attendance_record and attendance_record.checkin_time
        else None
    )
    signout_time = (
        attendance_record.checkout_time
        if attendance_record and attendance_record.checkout_time
        else None
    )

    # --- Add global action and approval_status based on attendance approval logs ---
    from app.schemas.attendance import AttendanceStatus

    action = "Submitted"
    approval_status = None
    if attendance_record:
        approval_logs = (
            attendance_db.query(AttendanceApproval)
            .filter(AttendanceApproval.attendance_id == attendance_record.id)
            .order_by(
                AttendanceApproval.approved_at.desc(),
                AttendanceApproval.created_at.desc(),
            )
            .all()
        )
        latest_log = approval_logs[0] if approval_logs else None
        if latest_log:
            action = (
                f"Approved by {latest_log.step}" if latest_log.step else "Submitted"
            )
        # Set approval_status as an object with code and label
        status_code = attendance_record.status
        status_label = (
            AttendanceStatus(status_code).name if status_code is not None else None
        )
        approval_status = {"code": status_code, "label": status_label}

    # Fetch the first site (start time) and last site (end time) using asc and desc order
    # --- Fix SAWarning: pass select() explicitly ---
    from sqlalchemy import select

    work_site_id_subquery = select(WorkProgress.work_site_id).where(
        WorkProgress.employee_id == employee_id,
        func.date(WorkProgress.created_at) == date_filter,
    )

    first_site = (
        attendance_db.query(WorkSite)
        .filter(WorkSite.id.in_(work_site_id_subquery))
        .order_by(WorkSite.created_at.asc())
        .first()
    )

    last_site = (
        attendance_db.query(WorkSite)
        .filter(WorkSite.id.in_(work_site_id_subquery))
        .order_by(WorkSite.created_at.desc())
        .first()
    )

    # Determine start_time and end_time
    start_time = first_site.created_at if first_site else None
    end_time = last_site.created_at if last_site else None

    # Fetch all work sites for the given employee and date
    work_sites = (
        attendance_db.query(
            WorkSite.id.label("work_site_id"),
            WorkSite.project_id,
            WorkSite.circle_id,
            WorkSite.site_id,
            WorkSite.created_at,
            WorkSite.status.label("site_status"),
        )
        .filter(WorkSite.id.in_(work_site_id_subquery))
        .order_by(WorkSite.created_at.asc())
        .all()
    )

    # Fetch related details from projects_db
    site_ids = {work_site.site_id for work_site in work_sites}
    project_ids = {work_site.project_id for work_site in work_sites}
    circle_ids = {work_site.circle_id for work_site in work_sites}

    sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    projects = projects_db.query(Project).filter(Project.id.in_(project_ids)).all()
    circles = projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()

    # Map the fetched details for easy lookup
    sites_map = {site.id: site for site in sites}
    projects_map = {project.id: project for project in projects}
    circles_map = {circle.id: circle for circle in circles}

    # --- Fetch WorkProgress for all work_sites for the employee ---
    progress_records = (
        attendance_db.query(
            WorkProgress.work_site_id,
            WorkProgress.start_latitude,
            WorkProgress.start_longitude,
            WorkProgress.created_at,
        )
        .filter(
            WorkProgress.employee_id == employee_id,
            WorkProgress.work_site_id.in_([ws.work_site_id for ws in work_sites]),
        )
        .order_by(WorkProgress.created_at.asc())
        .all()
    )
    # Map: work_site_id -> list of progress records (sorted by created_at)
    progress_map = {}
    for rec in progress_records:
        progress_map.setdefault(rec.work_site_id, []).append(rec)

    # For each work_site, determine the visit_number for the current date
    visit_number_map = {}
    for ws in work_sites:
        ws_id = ws.work_site_id
        # Get all progress records for this work_site_id
        records = progress_map.get(ws_id, [])

        # The visit_number is the index (1-based) of the first progress record for this date
        visit_number = None
        emp_marked_latitude = None
        emp_marked_longitude = None
        for idx, rec in enumerate(records, 1):
            if rec.created_at.date() == date_filter:
                visit_number = idx
                emp_marked_latitude = rec.start_latitude
                emp_marked_longitude = rec.start_longitude
                break
        visit_number_map[ws_id] = {
            "visit_number": visit_number if visit_number is not None else 1,
            "emp_marked_latitude": emp_marked_latitude,
            "emp_marked_longitude": emp_marked_longitude,
        }

    # Fetch circle and reporting manager names
    circle_name = None
    if employee_data.circle_id:
        circle_obj = (
            projects_db.query(Circle)
            .filter(Circle.id == employee_data.circle_id)
            .first()
        )
        circle_name = circle_obj.name if circle_obj else None

    reporting_manager_name = None
    if employee_data.reporting_manager_id:
        manager_obj = (
            employees_db.query(Employee)
            .filter(Employee.employee_id == employee_data.reporting_manager_id)
            .first()
        )
        reporting_manager_name = manager_obj.short_name if manager_obj else None

    # Calculate total working hours (in seconds or formatted string)
    total_working_hours = None
    if signin_time and signout_time:
        signin_dt = (datetime.fromisoformat(signin_time)
                     if isinstance(signin_time, str) else signin_time)
        signout_dt = (datetime.fromisoformat(signout_time)
                      if isinstance(signout_time, str) else signout_time)
        total_seconds = (signout_dt - signin_dt).total_seconds()
        # Format as HH:MM:SS
        hours = int(total_seconds // 3600)
        minutes = int((total_seconds % 3600) // 60)
        seconds = int(total_seconds % 60)
        total_working_hours = f"{hours:02}:{minutes:02}:{seconds:02}"

    # Format the employee object with additional details
    employee_details = {
        "id": employee_data.employee_id,
        "name": employee_data.short_name,
        "phone": employee_data.phone,
        "designation": employee_data.designation,
        "circle": {
            "id": employee_data.circle_id,
            "name": circle_name,
        },
        "reporting_manager": {
            "id": employee_data.reporting_manager_id,
            "name": reporting_manager_name,
        },
        "attendance_id": attendance_record.id if attendance_record else None,
        "signin_time": signin_time,
        "signout_time": signout_time,
        "total_working_hours": total_working_hours,
        "date_of_joining": (
            employee_data.date_of_joining
            if employee_data.date_of_joining
            else None
        ),
    }

    # Use WorkApprovalStatus enum from schemas for status mapping
    approval_status_dict = {
        WorkApprovalStatus.PENDING.value: WorkApprovalStatus.PENDING.name,
        WorkApprovalStatus.APPROVED.value: WorkApprovalStatus.APPROVED.name,
        WorkApprovalStatus.REJECTED.value: WorkApprovalStatus.REJECTED.name,
    }

    attendance_logs = {
        "action": action,
        "status": approval_status,
    }

    if not work_sites:
        response = {
            "employee": employee_details,
            "work_sites": [],
            "approval_status_obj": approval_status_dict,
            "attendance_logs": attendance_logs,
        }
        return SuccessResponse(
            code=200,
            message="No work site details found for the given employee and date.",
            data=response,
            success=True,
        )

    # Format work site details
    work_site_list = []
    for work_site in work_sites:
        site = sites_map.get(work_site.site_id)
        project = projects_map.get(work_site.project_id)
        circle = circles_map.get(work_site.circle_id)

        # --- Get emp_marked_latitude/longitude and visit_number from visit_number_map ---
        visit_info = visit_number_map.get(work_site.work_site_id, {})
        emp_marked_latitude = visit_info.get("emp_marked_latitude")
        emp_marked_longitude = visit_info.get("emp_marked_longitude")
        visit_number = visit_info.get("visit_number", 1)

        # --- Calculate site status using assignments ---
        # Fetch all assignments for this work_site and employee

        assignments = (
            attendance_db.query(AssignWork)
            .filter(
                AssignWork.work_site_id == work_site.work_site_id,
                AssignWork.employee_id == employee_id,
            )
            .all()
        )
        # Map work_id to type_id for status calculation
        work_ids = [a.work_id for a in assignments]
        work_site_activities = (
            attendance_db.query(WorkSiteActivity)
            .filter(WorkSiteActivity.id.in_(work_ids))
            .all()
        )
        work_id_to_type_id = {wsa.id: wsa.type_id for wsa in work_site_activities}
        site_status_code = calculate_site_status_from_assignments(
            assignments, work_id_to_type_id
        )
        site_status_label = get_status_name(site_status_code)

        # Fetch approval status and remarks for PM and OPS for this work_site
        approvals = (
            attendance_db.query(WorkApproval)
            .filter(
                WorkApproval.work_site_id == work_site.work_site_id,
                WorkApproval.step.in_(["PM", "OPS", "pm", "ops"]),
            )
            .all()
        )
        # Prepare PM and OPS approval objects with status only
        pm_status = None
        ops_status = None
        for a in approvals:
            step = a.step.lower() if a.step else ""
            if step == "pm":
                pm_status = a.status
                a.remarks
            elif step == "ops":
                ops_status = a.status
                a.remarks

        # Set status to 0 (pending) if no record exists for PM/OPS
        if pm_status is None:
            pm_status = WorkApprovalStatus.PENDING.value
        if ops_status is None:
            ops_status = WorkApprovalStatus.PENDING.value

        # Fetch approval logs for this work_site and group by step
        logs_by_step = {"pm": [], "ops": []}
        approval_logs = []
        if hasattr(AttendanceApproval, "work_site_id"):
            approval_logs = (
                attendance_db.query(AttendanceApproval)
                .filter(
                    AttendanceApproval.work_site_id == work_site.work_site_id,
                    AttendanceApproval.approver_id == current_user["employee_id"],
                )
                .order_by(AttendanceApproval.approved_at.asc())
                .all()
            )
        elif hasattr(AttendanceApproval, "attendance_id"):
            approval_logs = []
        for log in approval_logs:
            step = log.step.lower() if hasattr(log, "step") and log.step else ""
            if step in logs_by_step:
                logs_by_step[step].append(
                    {
                        "id": log.id,
                        "employee_id": log.employee_id,
                        "approved_by": log.approver_id,
                        "status": log.status,
                        "remarks": log.remarks,
                        "created_at": (
                            log.approved_at if log.approved_at else None
                        ),
                    }
                )

        work_site_list.append(
            {
                "id": work_site.work_site_id,
                "start_time": start_time if start_time else None,
                "end_time": end_time if end_time else None,
                "emp_marked_latitude": emp_marked_latitude,
                "emp_marked_longitude": emp_marked_longitude,
                "visit_number": visit_number,
                "site": {
                    "id": site.id if site else None,
                    "site_id": site.site_id if site else None,
                    "name": site.name if site else None,
                    "latitude": site.latitude if site else None,
                    "longitude": site.longitude if site else None,
                },
                "project": {
                    "id": project.id if project else None,
                    "name": project.name if project else None,
                },
                "circle": {
                    "id": circle.id if circle else None,
                    "name": circle.name if circle else None,
                },
                "status": {
                    "code": site_status_code,
                    "label": site_status_label,
                },
                # Remove "pm" and "ops" logs from here
            }
        )

    # Format the response
    response = {
        "employee": employee_details,
        "work_sites": work_site_list,
        "approval_status_obj": approval_status_dict,
        "attendance_logs": attendance_logs,
    }

    return SuccessResponse(
        code=200,
        message="Work site details fetched successfully",
        data=response,
        success=True,
    )


def get_work_site_activities_and_progress(
    *,
    work_site_id: int,
    employee_id: int,
    date: str,
    attendance_db: Session,
    projects_db: Session,
    current_user,
):
    """
    Fetch all activities and their associated progress records for a given work_site_id,
    employee_id, and date, grouped by type, including names of type, activity, project, and circle.
    Also includes approval status for PM, OPS, and ADMIN.
    """
    from app.models.model import WorkApproval  # Ensure this import is present

    # Parse and validate the date
    try:
        date_filter = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        return ErrorResponse(
            code=400, message="Invalid date format. Use YYYY-MM-DD.", success=False
        )

    # Fetch WorkSiteActivity details for the given work_site_id and employee_id
    work_site_activities = (
        attendance_db.query(
            WorkSiteActivity.id.label("work_site_activity_id"),
            WorkSiteActivity.work_site_id,
            WorkSiteActivity.type_id,
            WorkSiteActivity.activity_id,
            WorkSiteActivity.status,
        )
        .join(AssignWork, AssignWork.work_id == WorkSiteActivity.id)
        .filter(
            WorkSiteActivity.work_site_id == work_site_id,
            AssignWork.employee_id == employee_id,
        )
        .all()
    )

    if not work_site_activities:
        return ErrorResponse(
            code=404,
            message="No activities found for the given work site and employee.",
            success=False,
        )

    type_ids = [activity.type_id for activity in work_site_activities]
    activity_ids = [activity.activity_id for activity in work_site_activities]
    types = projects_db.query(Type).filter(Type.id.in_(type_ids)).all()
    activities = projects_db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
    types_map = {t.id: t for t in types}
    activities_map = {a.id: a for a in activities}

    # Fetch WorkProgress records for the given work_site_id, employee_id, and date
    work_progress_records = (
        attendance_db.query(
            WorkProgress.id.label("progress_id"),
            WorkProgress.work_site_id,
            AssignWork.work_id.label("work_site_activity_id"),
            WorkProgress.started_at,
            WorkProgress.ended_at,
            WorkProgress.start_latitude,
            WorkProgress.start_longitude,
            WorkProgress.ended_latitude,
            WorkProgress.ended_longitude,
            WorkProgress.status,
            WorkProgress.remarks,
            WorkProgress.filepath,
        )
        .join(AssignWork, AssignWork.id == WorkProgress.work_id)
        .filter(
            WorkProgress.work_site_id == work_site_id,
            WorkProgress.employee_id == employee_id,
            func.date(WorkProgress.started_at) == date_filter,
        )
        .order_by(WorkProgress.started_at.asc())
        .all()
    )

    # Remove early return for empty work_progress_records

    # Fetch WorkSite details for the given work_site_id
    work_site = (
        attendance_db.query(
            WorkSite.id.label("work_site_id"),
            WorkSite.project_id,
            WorkSite.circle_id,
            WorkSite.site_id,
            WorkSite.status.label("site_status"),
        )
        .filter(WorkSite.id == work_site_id)
        .first()
    )

    if not work_site:
        return ErrorResponse(code=404, message="Work site not found.", success=False)

    # Fetch Project, Circle, and Site details
    project = (
        projects_db.query(Project).filter(Project.id == work_site.project_id).first()
    )
    circle = projects_db.query(Circle).filter(Circle.id == work_site.circle_id).first()
    site = projects_db.query(Site).filter(Site.id == work_site.site_id).first()

    # Prepare site object for response
    # Calculate site status using assignments, same as get_work_site_details
    assignments = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.work_site_id == work_site_id,
            AssignWork.employee_id == employee_id,
        )
        .all()
    )
    work_ids = [a.work_id for a in assignments]
    work_site_activities = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )
    work_id_to_type_id = {wsa.id: wsa.type_id for wsa in work_site_activities}
    site_status_code = calculate_site_status_from_assignments(
        assignments, work_id_to_type_id
    )
    site_status_label = get_status_name(site_status_code)
    site_obj = {
        "id": site.id if site else None,
        "site_id": site.site_id if site else None,
        "name": site.name if site else None,
        "status": {
            "code": site_status_code,
            "label": site_status_label,
        },
    }

    # Fetch approval status for PM, OPS, ADMIN for this work_site
    approvals = (
        attendance_db.query(WorkApproval)
        .filter(
            WorkApproval.work_site_id == work_site_id,
            WorkApproval.step.in_(["PM", "OPS", "ADMIN", "pm", "ops", "admin"]),
        )
        .all()
    )
    pm_status = pm_remarks = ops_status = ops_remarks = admin_status = admin_remarks = (
        None
    )
    pm_approved_at = ops_approved_at = admin_approved_at = None
    for a in approvals:
        step = a.step.lower() if a.step else ""
        if step == "pm":
            pm_status = a.status
            pm_remarks = a.remarks
            pm_approved_at = a.approved_at
        elif step == "ops":
            ops_status = a.status
            ops_remarks = a.remarks
            ops_approved_at = a.approved_at
        elif step == "admin":
            admin_status = a.status
            admin_remarks = a.remarks
            admin_approved_at = a.approved_at

    # Set status to 0 (pending) if no record exists for PM/OPS/ADMIN
    if pm_status is None:
        pm_status = WorkApprovalStatus.PENDING.value
    if ops_status is None:
        ops_status = WorkApprovalStatus.PENDING.value
    if admin_status is None:
        admin_status = WorkApprovalStatus.PENDING.value

    approval_status_dict = {
        WorkApprovalStatus.PENDING.value: WorkApprovalStatus.PENDING.name,
        WorkApprovalStatus.APPROVED.value: WorkApprovalStatus.APPROVED.name,
        WorkApprovalStatus.REJECTED.value: WorkApprovalStatus.REJECTED.name,
    }

    # Group activities by type
    type_activity_map = {}
    for activity in work_site_activities:
        type_obj = types_map.get(activity.type_id)
        activity_obj = activities_map.get(activity.activity_id)
        if not type_obj or not activity_obj:
            continue

        type_id = type_obj.id

        # --- Fetch approval status for this type (per type, not per work_site) ---
        type_approvals = (
            attendance_db.query(WorkApproval)
            .filter(
                WorkApproval.work_site_id == work_site_id,
                WorkApproval.type_id == type_id,
                WorkApproval.step.in_(["PM", "OPS", "ADMIN", "pm", "ops", "admin"]),
            )
            .all()
        )
        pm_status = pm_remarks = ops_status = ops_remarks = admin_status = (
            admin_remarks
        ) = None
        pm_approved_at = ops_approved_at = admin_approved_at = None
        for a in type_approvals:
            step = a.step.lower() if a.step else ""
            if step == "pm":
                pm_status = a.status
                pm_remarks = a.remarks
                pm_approved_at = a.approved_at
            elif step == "ops":
                ops_status = a.status
                ops_remarks = a.remarks
                ops_approved_at = a.approved_at
            elif step == "admin":
                admin_status = a.status
                admin_remarks = a.remarks
                admin_approved_at = a.approved_at

        # Set status to 0 (pending) if no record exists for PM/OPS/ADMIN
        if pm_status is None:
            pm_status = WorkApprovalStatus.PENDING.value
        if ops_status is None:
            ops_status = WorkApprovalStatus.PENDING.value
        if admin_status is None:
            admin_status = WorkApprovalStatus.PENDING.value

        if type_id not in type_activity_map:
            type_activity_map[type_id] = {
                "id": type_obj.id,
                "name": type_obj.name,
                "activities": [],
                "status": None,  # default to None, will update below
                "employee_remarks": None,
                "work_started_at": None,
                "work_ended_at": None,
                "pm": {
                    "status": pm_status,
                    "remarks": pm_remarks,
                    "approved_at": (
                        pm_approved_at if pm_approved_at else None
                    ),
                },
                "ops": {
                    "status": ops_status,
                    "remarks": ops_remarks,
                    "approved_at": (
                        ops_approved_at if ops_approved_at else None
                    ),
                },
                "admin": {
                    "status": admin_status,
                    "remarks": admin_remarks,
                    "approved_at": (
                        admin_approved_at if admin_approved_at else None
                    ),
                },
            }
        # Add activity to the type's activities list
        type_activity_map[type_id]["activities"].append(
            {
                "id": activity_obj.id,
                "name": activity_obj.name,
            }
        )
        # Find the latest WorkProgress record for this activity on the given date
        related_progress = [
            wp
            for wp in work_progress_records
            if wp.work_site_activity_id == activity.id
        ]
        if related_progress:
            last_progress = related_progress[-1]
            status_code = (
                last_progress.status if last_progress.status is not None else None
            )
            type_activity_map[type_id]["status"] = {
                "code": status_code,
                "label": (
                    get_status_name(status_code) if status_code is not None else None
                ),
            }
            type_activity_map[type_id]["employee_remarks"] = last_progress.remarks

            # work_started_at: first started_at for the day
            type_activity_map[type_id]["work_started_at"] = (
                related_progress[0].started_at
                if related_progress[0].started_at
                else None
            )
            # work_ended_at: ended_at where status is completed (status == 5), else None
            completed_progress = [
                wp
                for wp in related_progress
                if getattr(wp, "status", None) == 5 and wp.ended_at
            ]
            if completed_progress:
                type_activity_map[type_id]["work_ended_at"] = completed_progress[
                    0
                ].ended_at
            else:
                type_activity_map[type_id]["work_ended_at"] = None

    work_progress = list(type_activity_map.values())

    response = {
        "work_site_id": work_site_id,
        "project": {
            "id": project.id if project else None,
            "name": project.name if project else None,
        },
        "circle": {
            "id": circle.id if circle else None,
            "name": circle.name if circle else None,
        },
        "site": site_obj,
        "work_type": work_progress,
        "approval_status_obj": approval_status_dict,
    }

    return SuccessResponse(
        code=200,
        message="Work site activities and progress fetched successfully.",
        data=response,
        success=True,
    )
