from calendar import monthrange
from datetime import date, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import Attendance, Circle, Employee, EmployeeJobDetail
from app.schemas.attendance import AttendanceCheckSchema, AttendanceMonthSchema
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import get_date_range_from_filter, search_filter  # Import the utility function
from app.crud.attendance.data_fetchers import fetch_all_work_data_for_employees
from app.crud.attendance.builders import (
    build_work_data_maps,
    build_work_info_for_employee,
)


def summarize_attendance_records(
    filters,
    attendance_db: Session,
    employees_db: Session,
    projects_db: Session,
    current_user: dict | None = None,
):
    """
    Summarizes attendance records for employees based on the provided filters.

    Args:
        filters: Filters for employee_id, year, month, date range, etc.
        attendance_db (Session): Database session for attendance-related queries.
        employees_db (Session): Database session for employee-related queries.
        projects_db (Session): Database session for project-related queries.
        current_user (dict | None): The authenticated user. Used to apply
            role-based scoping — a PM only sees employees who report to them,
            while HR / OPS / ADMIN see everyone (existing behaviour).

    Returns:
        dict: A dictionary containing summarized attendance data with pagination metadata.
    """
    # Extract filters
    employee_id = filters.employee_id
    from_date = filters.from_date
    to_date = filters.to_date
    page = filters.page
    page_size = filters.page_size
    is_all = filters.is_all
    is_export = filters.is_export
    specific_date = filters.date  # Renamed from `date`

    # Get the current year and month
    current_year = datetime.utcnow().year
    current_month = datetime.utcnow().month

    # Use get_date_range_from_filter to calculate date ranges if not provided
    if not from_date and not to_date and filters.date_filter:
        from_date, to_date = get_date_range_from_filter(filters.date_filter)

    # Default to current month's date range if no date range is provided
    if not from_date and not to_date:
        from_date = date(current_year, current_month, 1)
        _, last_day = monthrange(current_year, current_month)
        to_date = date(current_year, current_month, last_day)

    # Determine the current year and month for total working days calculation
    today = datetime.utcnow().day
    total_working_days = today  # Total working days till today's date
    

    # Fetch all employees who have at least one attendance record in the period (including status 7, even if no checkin_time)
    attendance_ids_query = attendance_db.query(Attendance.employee_id)
    if specific_date:
        attendance_ids_query = attendance_ids_query.filter(
            func.date(Attendance.created_at) == specific_date
        )
    elif from_date and to_date:
        attendance_ids_query = attendance_ids_query.filter(
            func.date(Attendance.created_at) >= from_date,
            func.date(Attendance.created_at) <= to_date,
        )
    attendance_ids_query = attendance_ids_query.group_by(Attendance.employee_id)
    attendance_employee_ids = [row.employee_id for row in attendance_ids_query.all()]

    if employee_id:
        attendance_employee_ids = [
            eid for eid in attendance_employee_ids if eid == int(employee_id)
        ]

    # Role-based scoping. PM → only employees whose reporting_manager is the
    # current user. HR / OPS / ADMIN → see everyone (no extra filter). Anything
    # else (e.g. a plain "employee" role that somehow has the View permission)
    # is restricted to their own row, mirroring how /claims/all behaves.
    pm_reporting_ids: set[int] | None = None
    if current_user:
        user_role = str(current_user.get("role", "")).lower()
        user_id = current_user.get("employee_id")
        if user_role == "pm" and user_id is not None:
            pm_reporting_ids = {
                row.employee_id
                for row in employees_db.query(EmployeeJobDetail.employee_id)
                .filter(EmployeeJobDetail.reporting_manager == user_id)
                .all()
            }
            attendance_employee_ids = [
                eid for eid in attendance_employee_ids if eid in pm_reporting_ids
            ]
        elif user_role not in ("hr", "admin", "ops", "pm") and user_id is not None:
            # Defensive: any other role with View permission only sees self.
            attendance_employee_ids = [
                eid for eid in attendance_employee_ids if eid == int(user_id)
            ]

    # Apply search filter across Employee (short_name, first_name, last_name)
    # and Circle (name, code) fields. Cross-DB safe by querying each DB separately.
    search_term = getattr(filters, "search", None)
    if search_term and search_term.strip() and attendance_employee_ids:
        # Match employees by name fields
        employee_search_query = employees_db.query(Employee.employee_id).filter(
            Employee.employee_id.in_(attendance_employee_ids)
        )
        employee_search_query = search_filter(
            employee_search_query,
            search_term,
            Employee.short_name,
            Employee.first_name,
            Employee.last_name,
        )
        matched_by_employee = {row.employee_id for row in employee_search_query.all()}

        # Match circles, then find employees in those circles via EmployeeJobDetail
        circle_search_query = search_filter(
            projects_db.query(Circle.id),
            search_term,
            Circle.name,
            Circle.code,
        )
        matched_circle_ids = {row.id for row in circle_search_query.all()}
        matched_by_circle = set()
        if matched_circle_ids:
            matched_by_circle = {
                row.employee_id
                for row in employees_db.query(EmployeeJobDetail.employee_id)
                .filter(
                    EmployeeJobDetail.employee_id.in_(attendance_employee_ids),
                    EmployeeJobDetail.circle_id.in_(matched_circle_ids),
                )
                .all()
            }

        matched_ids = matched_by_employee | matched_by_circle
        attendance_employee_ids = [
            eid for eid in attendance_employee_ids if eid in matched_ids
        ]

    # Fetch present days (all attendance records with checkin_time) and absent_na days (status == 7, any record) for each employee
    present_query = attendance_db.query(
        Attendance.employee_id, func.count(Attendance.id).label("marked_attendance")
    )
    absent_query = attendance_db.query(
        Attendance.employee_id, func.count(Attendance.id).label("absent_na_count")
    )
    # Apply filters
    if specific_date:
        present_query = present_query.filter(
            func.date(Attendance.checkin_time) == specific_date
        )
        absent_query = absent_query.filter(
            func.date(Attendance.created_at) == specific_date
        )
    elif from_date and to_date:
        present_query = present_query.filter(
            func.date(Attendance.checkin_time) >= from_date,
            func.date(Attendance.checkin_time) <= to_date,
        )
        absent_query = absent_query.filter(
            func.date(Attendance.created_at) >= from_date,
            func.date(Attendance.created_at) <= to_date,
        )
    present_query = present_query.filter(Attendance.checkin_time.isnot(None))
    absent_query = absent_query.filter(Attendance.status == 7)
    present_query = present_query.filter(
        Attendance.employee_id.in_(attendance_employee_ids)
    ).group_by(Attendance.employee_id)
    absent_query = absent_query.filter(
        Attendance.employee_id.in_(attendance_employee_ids)
    ).group_by(Attendance.employee_id)
    present_counts = present_query.all()
    absent_counts = absent_query.all()

    # Map employee_id to present and absent_na counts
    present_map = {
        record.employee_id: record.marked_attendance for record in present_counts
    }
    absent_map = {
        record.employee_id: record.absent_na_count for record in absent_counts
    }

    # Union of all employee_ids who have present or absent_na records
    all_employee_ids = set(present_map.keys()) | set(absent_map.keys())

    # Fetch absent attendance counts (status=7) for each employee
    absent_query = attendance_db.query(
        Attendance.employee_id, func.count(Attendance.id).label("absent_days")
    ).filter(
        Attendance.status == 7  # Only consider records with status=7
    )
    if employee_id:
        absent_query = absent_query.filter(Attendance.employee_id == employee_id)
    if specific_date:
        absent_query = absent_query.filter(
            func.date(Attendance.created_at) == specific_date
        )
    elif from_date and to_date:
        absent_query = absent_query.filter(
            func.date(Attendance.created_at) >= from_date,
            func.date(Attendance.created_at) <= to_date,
        )
    absent_query = absent_query.group_by(Attendance.employee_id)
    absent_counts = absent_query.all()

    absent_map = {record.employee_id: record.absent_days for record in absent_counts}

    # Fetch employee details
    employees = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(all_employee_ids))
        .all()
    )
    job_details = (
        employees_db.query(EmployeeJobDetail)
        .filter(EmployeeJobDetail.employee_id.in_(all_employee_ids))
        .all()
    )

    # Fetch circle details
    circle_ids = {j.circle_id for j in job_details}
    circles = projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    circle_map = {c.id: c.name for c in circles}

    # Fetch reporting manager details
    reporting_manager_ids = {
        j.reporting_manager for j in job_details if j.reporting_manager
    }
    reporting_managers = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(reporting_manager_ids))
        .all()
    )
    reporting_manager_map = {rm.employee_id: rm.short_name for rm in reporting_managers}

    # Map employee and job details
    employee_map = {e.employee_id: e for e in employees}
    job_detail_map = {j.employee_id: j for j in job_details}

    # Fetch work data for all employees using data fetchers
    fetched_data = fetch_all_work_data_for_employees(
        all_employee_ids, attendance_db, projects_db
    )
    
    # Build maps from fetched data
    work_data_maps = build_work_data_maps(fetched_data)

    # Summarize attendance data for employees with at least one attendance record
    summary = []
    high_absentees = 0  # Count of employees with status == 7 (ABSENT_NA)
    present_employees = 0  # Count of employees with status == 1 (P)
    for emp_id in all_employee_ids:
        days_present = present_map.get(emp_id, 0)
        days_absent = absent_map.get(emp_id, 0)
        employee = employee_map.get(emp_id)
        job_detail = job_detail_map.get(emp_id)

        # Get site, project, and activity info using helper function
        work_info = build_work_info_for_employee(emp_id, work_data_maps)

        # Find created_at: use earliest checkin_time if present, else earliest created_at
        attendance_record = (
            attendance_db.query(Attendance)
            .filter(Attendance.employee_id == emp_id)
            .order_by(Attendance.checkin_time.asc().nullslast(), Attendance.created_at.asc())
            .first()
        )
        if attendance_record and attendance_record.checkin_time:
            created_at_value = attendance_record.checkin_time
        elif attendance_record and attendance_record.created_at:
            created_at_value = attendance_record.created_at
        else:
            created_at_value = None

        # Calculate attendance percentage
        if total_working_days > 0:
            attendance_percentage = round((days_present / total_working_days) * 100, 2)
        else:
            attendance_percentage = 0.0
        # Check for high absentees (status == 7)
        high_absentee_count = attendance_db.query(func.count(Attendance.id)).filter(
            Attendance.employee_id == emp_id,
            Attendance.status == 7
        ).scalar() or 0
        if high_absentee_count > 0:
            high_absentees += 1

        # Check for present (status == 1)
        present_status_count = attendance_db.query(func.count(Attendance.id)).filter(
            Attendance.employee_id == emp_id,
            Attendance.status == 1
        ).scalar() or 0
        if present_status_count > 0:
            present_employees += 1

        summary.append(
            {
                "employee_id": emp_id,
                "employee_name": employee.short_name if employee else None,
                "circle": circle_map.get(job_detail.circle_id) if job_detail else None,
                "reporting_manager": {
                    "id": job_detail.reporting_manager if job_detail else None,
                    "name": (
                        reporting_manager_map.get(job_detail.reporting_manager)
                        if job_detail
                        and job_detail.reporting_manager in reporting_manager_map
                        else None
                    ),
                },
                "total_working_days": total_working_days,
                "days_present": days_present,
                "days_absent": days_absent,  # Count of status 7 (ABSENT_NA)
                "attendance_percentage": attendance_percentage,
                "site": work_info.site.model_dump() if work_info.site else None,
                "project": work_info.project.model_dump() if work_info.project else None,
                "activity": work_info.activity.model_dump() if work_info.activity else None,
                "activity_status": work_info.activity_status,
                "created_at": created_at_value,
            }
        )

    # Check if filters are applied dynamically using the schema
    filters_applied = any(
        getattr(filters, field) is not None
        for field in filters.model_fields.keys()
        if field
        not in {
            "page",
            "page_size",
            "is_all",
            "is_export",
        }  # Exclude pagination-related fields
    )

    # If no records are found and filters are applied, return a 404 response
    if not summary and filters_applied:
        return ErrorResponse(
            code=404,
            message="No records found for the applied filters.",
            success=False,
        )

    # If is_export is True, return all records without pagination
    if is_export:
        # For export, ensure each record includes 'created_at' (already present in summary)
        export_records = []
        for record in summary:
            export_record = {
                "employee_id": record["employee_id"],
                "employee_name": record["employee_name"],
                "circle": record["circle"],
                "reporting_manager": record["reporting_manager"],
                "total_working_days": record["total_working_days"],
                "days_present": record["days_present"],
                "days_absent": record["days_absent"],
                "attendance_percentage": record["attendance_percentage"],
                "site": record["site"],
                "project": record["project"],
                "activity": record["activity"],
                "activity_status": record["activity_status"],
                "created_at": record.get("created_at", None),
            }
            export_records.append(export_record)
        return {
            "code": 200,
            "message": "Attendance records fetched successfully.",
            "data": {
                "total_count": len(export_records),
                "total_records": len(export_records),
                "records": export_records,
            },
        }

    # Pagination logic for summarized data
    total_count = len(summary)
    if is_all:
        paginated_summary = summary
        total_pages = 1
        page = 1
        page_size = len(summary)
    else:
        total_pages = (total_count + page_size - 1) // page_size
        start_index = (page - 1) * page_size
        end_index = start_index + page_size
        paginated_summary = summary[start_index:end_index]

    # Calculate total employees as the count of all active employees (is_active=1) in the Employee table.
    # For PMs we restrict the universe to their reporting employees, otherwise
    # the dashboard card would show the company-wide head-count next to a
    # team-only "present" / "absent" count, which reads as misleading.
    total_employees_q = employees_db.query(func.count(Employee.employee_id)).filter(
        Employee.is_active == 1
    )
    if pm_reporting_ids is not None:
        if pm_reporting_ids:
            total_employees_q = total_employees_q.filter(
                Employee.employee_id.in_(pm_reporting_ids)
            )
        else:
            total_employees_q = total_employees_q.filter(False)
    total_employees = total_employees_q.scalar() or 0
    return {
        "code": 200,
        "message": "Attendance records summarized successfully.",
        "data": {
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": len(paginated_summary),
            "total_pages": total_pages,
            "total_employees": total_employees,
            "total_working_days": total_working_days,
            "high_absentees": high_absentees,
            "present": present_employees,
            "records": paginated_summary,
            
        },
    }


def get_attendance_by_employee_id(
    employee_id: int,
    page: int,
    page_size: int,
    attendance_db: Session,
    employees_db: Session,
    projects_db: Session,
    current_user: dict,
    date_filter: str = None,
    from_date: date = None,
    to_date: date = None,
    date: date = None,
):
    if not current_user.data:
        return current_user

    # --- Resolve effective date range ---
    # Priority: single `date` > explicit from/to > date_filter shortcut > current month fallback
    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            success=False,
        )
    if date_filter and not (from_date and to_date) and not date:
        from_date, to_date = get_date_range_from_filter(date_filter)
    if not date and not (from_date and to_date):
        # Default: 1st of current month → today (not last day of the month).
        # This matches /attendance/summarize so percentages line up.
        today = datetime.utcnow().date()
        from_date = today.replace(day=1)
        to_date = today

    # Query attendance records for the given employee ID
    query = attendance_db.query(Attendance).filter(
        Attendance.employee_id == employee_id
    )

    # Apply date filter to the records query
    if date:
        query = query.filter(
            (
                Attendance.checkin_time.isnot(None)
                & (func.date(Attendance.checkin_time) == date)
            )
            | (
                Attendance.checkin_time.is_(None)
                & (func.date(Attendance.created_at) == date)
            )
        )
    elif from_date and to_date:
        query = query.filter(
            (
                Attendance.checkin_time.isnot(None)
                & (func.date(Attendance.checkin_time) >= from_date)
                & (func.date(Attendance.checkin_time) <= to_date)
            )
            | (
                Attendance.checkin_time.is_(None)
                & (func.date(Attendance.created_at) >= from_date)
                & (func.date(Attendance.created_at) <= to_date)
            )
        )

    # Fetch all attendance records for the employee
    total_records = query.count()
    if total_records == 0:
        return ErrorResponse(code=404, message="No records found.", success=False)
    total_pages = (total_records + page_size - 1) // page_size
    attendances = query.offset((page - 1) * page_size).limit(page_size).all()

    # Fetch employee details
    employee = (
        employees_db.query(Employee)
        .filter(Employee.employee_id == employee_id, Employee.is_active == 1)
        .first()
    )
    if not employee:
        return ErrorResponse(code=404, message="Employee not found.", success=False)

    # Fetch work data using data fetchers and builders
    fetched_data = fetch_all_work_data_for_employees(
        {employee_id}, attendance_db, projects_db
    )
    work_data_maps = build_work_data_maps(fetched_data)
    work_info = build_work_info_for_employee(employee_id, work_data_maps)

    # --- Compute stats over the same effective range as the records query ---
    if date:
        stats_from, stats_to = date, date
    else:
        stats_from, stats_to = from_date, to_date

    # Total working days = days elapsed in the window, capped at today so that
    # future days in the range don't inflate the denominator and shrink the
    # percentage. (E.g. on June 9 with a June 1–30 window, we count 9 days,
    # not 30 — same convention as /attendance/summarize.)
    today = datetime.utcnow().date()
    effective_stats_to = min(stats_to, today) if stats_to else today
    if effective_stats_to < stats_from:
        total_working_days = 0
    else:
        total_working_days = (effective_stats_to - stats_from).days + 1

    stats_base = attendance_db.query(func.count(Attendance.id)).filter(
        Attendance.employee_id == employee_id,
        (
            Attendance.checkin_time.isnot(None)
            & (func.date(Attendance.checkin_time) >= stats_from)
            & (func.date(Attendance.checkin_time) <= stats_to)
        )
        | (
            Attendance.checkin_time.is_(None)
            & (func.date(Attendance.created_at) >= stats_from)
            & (func.date(Attendance.created_at) <= stats_to)
        ),
    )
    # "Present" = any record with a check-in. This matches /attendance/summarize
    # and /attendance/employees/attendance-count. (Status == 0 here was wrong —
    # 0 is SUBMITTED in AttendanceStatus, not Present.)
    present_count = (
        stats_base.filter(Attendance.checkin_time.isnot(None)).scalar() or 0
    )
    absent_count = stats_base.filter(Attendance.status == 7).scalar() or 0

    # --- Calculate attendance percentage (standard: present/total_working_days*100) ---
    if total_working_days > 0:
        attendance_percentage = (present_count / total_working_days) * 100
        attendance_percentage = round(attendance_percentage, 2)
    else:
        attendance_percentage = 0.0

    # Prepare response
    result = []
    from app.schemas.attendance import AttendanceStatus

    for attendance in attendances:
        checkin = AttendanceCheckSchema(
            time=attendance.checkin_time,
            latitude=attendance.checkin_latitude if attendance.checkin_latitude else 0,
            logitude=(
                attendance.checkin_longitude if attendance.checkin_longitude else 0
            ),
        )
        checkout = AttendanceCheckSchema(
            time=attendance.checkout_time,
            latitude=(
                attendance.checkout_latitude if attendance.checkout_latitude else 0
            ),
            logitude=(
                attendance.checkout_longitude if attendance.checkout_longitude else 0
            ),
        )
        work_hours = ""
        if attendance.checkin_time and attendance.checkout_time:
            delta = attendance.checkout_time - attendance.checkin_time
            total_minutes = int(delta.total_seconds() // 60)
            hours = total_minutes // 60
            minutes = total_minutes % 60
            work_hours = f"{hours:02d}:{minutes:02d}"
        employee_info = {
            "id": employee.employee_id if employee else None,
            "name": employee.short_name if employee else "",
            "code": employee.employee_code if employee else "",
        }
        # Set created_at: use checkin_time for regular attendance, created_at for leave records
        if attendance.checkin_time:
            created_at_value = attendance.checkin_time
        else:
            created_at_value = attendance.created_at
        # Add status label (no try/except)
        status_code = attendance.status
        status_label = (
            AttendanceStatus(status_code).name
            if status_code in AttendanceStatus._value2member_map_
            else str(status_code)
        )
        # Set action key
        if getattr(attendance, "leave_id", None):
            action_value = "Applied for leave"
        else:
            action_value = "Submitted"
        record = AttendanceMonthSchema(
            id=attendance.id,
            employee=employee_info,
            checkin=checkin,
            checkout=checkout,
            status=None,  # Will set below as object
            work_hours=work_hours,
            created_at=created_at_value,
        ).model_dump()
        record["status"] = {"code": status_code, "label": status_label}
        record["employee_remarks"] = getattr(attendance, "employee_remarks", None)
        record["action"] = action_value
        record["site"] = work_info.site.model_dump() if work_info.site else None
        record["project"] = work_info.project.model_dump() if work_info.project else None
        record["circle"] = work_info.circle.model_dump() if work_info.circle else None
        record["activity"] = work_info.activity.model_dump() if work_info.activity else None
        record["activity_status"] = work_info.activity_status
        result.append(record)

    return SuccessResponse(
        code=200,
        message="Attendance records fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "total_working_days": total_working_days,
            "days_present": present_count,
            "days_absent": absent_count,
            "attendance_percentage": attendance_percentage,
            "records": result,
            
        },
        success=True,
    )


def get_employees_attendance_count(
    filters,
    attendance_db: Session,
    employees_db: Session,
    current_user: dict,
):
    """
    Fetch all employees with their attendance count for a specific date range, role-based.

    Args:
        filters: Filters for date_filter, employee_id, etc.
        attendance_db (Session): Database session for attendance-related queries.
        employees_db (Session): Database session for employee-related queries.
        current_user (dict): Current authenticated user.

    Returns:
        SuccessResponse: Response containing employee attendance counts.
    """
    # Extract filters
    date_filter = filters.date_filter
    employee_id = filters.employee_id

    # Role-based filtering
    user_role = str(current_user.get("role", "")).lower()
    user_id = current_user.get("employee_id")

    if user_role in ("admin", "hr", "ops"):
        # Admin, HR, and Ops can see all active employees
        employee_query = employees_db.query(Employee.employee_id).filter(
            Employee.is_active == 1
        )
    elif user_role == "pm":
        # PM can only see active employees they manage
        employee_query = (
            employees_db.query(EmployeeJobDetail.employee_id)
            .join(Employee, EmployeeJobDetail.employee_id == Employee.employee_id)
            .filter(
                EmployeeJobDetail.reporting_manager == user_id, Employee.is_active == 1
            )
        )
    else:
        # Other roles are not allowed to access this data
        return ErrorResponse(
            code=403,
            message="You do not have permission to view this data.",
            success=False,
        )

    # Fetch employee IDs based on the role
    employee_ids = [row.employee_id for row in employee_query.all()]

    # Get the date range using the date_filter or default to the current month
    if not date_filter:
        from_date, to_date = get_date_range_from_filter("this_month")
    else:
        from_date, to_date = get_date_range_from_filter(date_filter)

    if not from_date or not to_date:
        return ErrorResponse(
            code=400,
            message="Invalid date filter provided.",
            success=False,
        )

    # Calculate total working days
    if (
        from_date.month == datetime.utcnow().month
        and from_date.year == datetime.utcnow().year
    ):
        # If the date range is in the current month, calculate up to the current day
        total_working_days = (datetime.utcnow().date() - from_date).days + 1
    else:
        # Otherwise, calculate the total days in the provided range
        total_working_days = (to_date - from_date).days + 1

    # Query to fetch marked attendance records for the given date range
    attendance_query = attendance_db.query(
        Attendance.employee_id, func.count(Attendance.id).label("marked_attendance")
    ).filter(
        Attendance.employee_id.in_(employee_ids),
        Attendance.checkin_time.isnot(None),
        func.date(Attendance.checkin_time) >= from_date,
        func.date(Attendance.checkin_time) <= to_date,
    )
    if employee_id:
        attendance_query = attendance_query.filter(
            Attendance.employee_id == employee_id
        )
    attendance_query = attendance_query.group_by(Attendance.employee_id)
    attendance_counts = attendance_query.all()

    # Fetch employee details for the attendance records
    employee_ids = [record.employee_id for record in attendance_counts]
    employees = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(employee_ids))
        .all()
    )
    employee_map = {emp.employee_id: emp for emp in employees}

    # Prepare the response
    result = []
    for record in attendance_counts:
        employee = employee_map.get(record.employee_id)
        result.append(
            {
                "employee_id": record.employee_id,
                "employee_name": employee.short_name if employee else None,
                "attendance_count": record.marked_attendance,
                "total_working_days": total_working_days,
            }
        )

    # If no records are found and filters are applied, return a 404 response
    filters_applied = any(
        getattr(filters, field) is not None
        for field in filters.model_fields.keys()
        if field not in {"page", "page_size", "is_all", "is_export"}
    )
    if not attendance_counts and filters_applied:
        return ErrorResponse(
            code=404,
            message="No records found for the applied filters.",
            success=False,
        )

    return SuccessResponse(
        code=200,
        message="Employee attendance counts fetched successfully.",
        data=result,
    )
