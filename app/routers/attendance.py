from fastapi import Request
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, File, Form, Path, Query, UploadFile
from sqlalchemy import Date, cast, extract, func
from sqlalchemy.orm import Session

from app.crud.attendance.apply_leave import apply_leave
from app.crud.attendance.apply_onduty import apply_onduty
from app.crud.attendance.approvals import approve_attendance, get_attendance_approvals
from app.crud.attendance.attendance import (
    get_attendance_by_employee_id,
    get_employees_attendance_count,
    summarize_attendance_records,
)
from app.crud.attendance.data_fetchers import fetch_all_work_data_for_employees
from app.crud.attendance.builders import build_work_data_maps, build_work_info_for_employee
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
    get_roles_db,
)
from app.models.model import Attendance, Employee, EmployeeJobDetail, LeaveApplication
from app.schemas.attendance import (
    AttendanceApprovalRequest,
    AttendanceCheckSchema,
    AttendanceInput,
    AttendanceMonthFilters,
    AttendanceMonthSchema,
    AttendanceStatus,
)
from app.crud.attendance.bulk_attendance import (
    get_required_columns as get_attendance_bulk_required_columns,
    get_optional_columns as get_attendance_bulk_optional_columns,
    validate_attendance_uploaded_file,
    preview_bulk_attendance,
    import_bulk_attendance,
)

from app.schemas.work import WorkApprovalStatus
from app.utils.authentication import get_current_user
from app.utils.firebase import notify_employee
from app.utils.permissions import require_permission
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    csv_filter,
    generate_random_digit_id,
    get_date_range_from_filter,
)

router = APIRouter()

# --- Bulk Attendance Upload APIs (PO-style) ---

@router.get("/attendance-bulk/template")
def attendance_bulk_upload_columns(
    permission: None = Depends(require_permission("Attendance", "create")),
):
    all_columns = get_attendance_bulk_required_columns() + get_attendance_bulk_optional_columns()
    return SuccessResponse(
        code=200,
        message="Bulk upload columns fetched successfully.",
        data={"all_columns": all_columns},
        success=True,
    )

@router.post("/attendance-bulk/upload", response_model=SuccessResponse)
async def bulk_validate_attendance_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Attendance", "create")),
):
    if not current_user.data:
        return current_user
    return validate_attendance_uploaded_file(file=file, current_user=current_user.data)

from app.schemas.purchase_order import POBulkPreview

@router.post("/attendance-bulk/preview", response_model=SuccessResponse)
async def bulk_preview_attendance(
    payload: POBulkPreview,
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Attendance", "create")),
):
    if not current_user.data:
        return current_user
    return preview_bulk_attendance(
        payload=payload.dict() if hasattr(payload, "dict") else dict(payload),
        db=attendance_db,
        employee_db=employees_db,
        current_user=current_user.data,
    )

from app.schemas.purchase_order import POBulkImport

@router.post("/attendance-bulk/import", response_model=SuccessResponse)
async def bulk_import_attendance(
    payload: POBulkImport,
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Attendance", "create")),
):
    if not current_user.data:
        return current_user
    return import_bulk_attendance(
        file_id=payload.file_id,
        current_user=current_user.data,
        db=attendance_db,
        employee_db=employees_db,
    )





def can_hr_mark_attendance(
    *, employee_id: int, attendace_date: date, attendance_db: Session
) -> bool:
    """
    Returns True if all work sites in work_progress for the employee on the given date are approved.
    """
    from app.models.model import WorkApproval, WorkProgress

    # Fetch all work progress logs for the employee on the given date
    work_logs = (
        attendance_db.query(WorkProgress)
        .filter(
            WorkProgress.employee_id == employee_id,
            # Convert started_at to date for comparison
            cast(WorkProgress.started_at, Date) == attendace_date,
        )
        .all()
    )

    if not work_logs:
        # No work done, HR cannot mark attendance
        return False

    # For each work site in daily logs, check if there is an approved WorkApproval
    for log in work_logs:
        approved = (
            attendance_db.query(WorkApproval)
            .filter(
                WorkApproval.work_site_id == log.work_site_id,
                WorkApproval.employee_id == employee_id,
                WorkApproval.status == WorkApprovalStatus.APPROVED.value,
            )
            .first()
        )
        if not approved:
            return False
    return True


def has_employee_done_work_today(employee_id: int, db: Session) -> bool:
    """
    Returns True if the employee has at least one WorkProgress record for today.
    Allows for work either started or ended today (to support pending work completed today).
    """
    from app.models.model import WorkProgress
    import logging

    today = datetime.utcnow().date()
    try:
        # Check for work started today
        started_today = db.query(WorkProgress).filter(
            WorkProgress.employee_id == employee_id,
            WorkProgress.started_at.isnot(None),
            cast(WorkProgress.started_at, Date) == today,
        ).first()
        if started_today:
            return True
        # Check for work ended today (even if started earlier)
        ended_today = db.query(WorkProgress).filter(
            WorkProgress.employee_id == employee_id,
            WorkProgress.ended_at.isnot(None),
            cast(WorkProgress.ended_at, Date) == today,
        ).first()
        if ended_today:
            return True
        return False
    except Exception as e:
        # Log the error but do not block other logic
        import logging
        logging.error(f"Error in has_employee_done_work_today: {e}")
        return False
    # ---
    # The following logic was previously used to also allow work ended today:
    # try:
    #     started_today = db.query(WorkProgress).filter(
    #         WorkProgress.employee_id == employee_id,
    #         WorkProgress.started_at.isnot(None),
    #         cast(WorkProgress.started_at, Date) == today,
    #     ).first()
    #     if started_today:
    #         return True
    #     ended_today = db.query(WorkProgress).filter(
    #         WorkProgress.employee_id == employee_id,
    #         WorkProgress.ended_at.isnot(None),
    #         cast(WorkProgress.ended_at, Date) == today,
    #     ).first()
    #     if ended_today:
    #         return True
    #     return False
    # except Exception as e:
    #     logging.error(f"Error in has_employee_done_work_today: {e}")
    #     return False


def get_hr_id_from_roles_db(roles_db: Session) -> list:
    from app.models.model import EmployeeRole, Role

    # Join EmployeeRole and Role to get all HR employee_ids
    hr_roles = (
        roles_db.query(EmployeeRole.employee_id)
        .join(Role, EmployeeRole.role_id == Role.id)
        .filter(Role.role_name == "HR", EmployeeRole.is_active == 1)
        .all()
    )
    # .all() returns list of tuples, so flatten
    hr_ids = [eid[0] for eid in hr_roles]
    return hr_ids if hr_ids else []


@router.post("/checkin", response_model=SuccessResponse)
def checkin(
    data: AttendanceInput,
    employees_db: Session = Depends(get_employees_db),
    db: Session = Depends(get_attendance_db),
    roles_db: Session = Depends(get_roles_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    employee_id = current_user.data["employee_id"]

    today = datetime.utcnow().date()
    existing = (
        db.query(Attendance)
        .filter(
            Attendance.employee_id == employee_id,
            Attendance.checkin_time.isnot(None),
            Attendance.checkin_time >= datetime.combine(today, datetime.min.time()),
            Attendance.checkin_time <= datetime.combine(today, datetime.max.time()),
        )
        .first()
    )

    if existing:
        return ErrorResponse(
            code=400,
            message="Attendance is already marked for today. You don’t need to mark it again.",
        )

    attendance = Attendance(
        id=generate_random_digit_id(employees_db),
        employee_id=employee_id,
        checkin_time=datetime.utcnow(),
        checkin_latitude=data.latitude,
        checkin_longitude=data.longitude,
    )
    db.add(attendance)
    db.commit()
    db.refresh(attendance)

    # --- Wrap notification in try-except to handle Firebase errors ---
    try:
        notify_employee(
            db=employees_db,
            employee_id=employee_id,
            title="Attendance Marked",
            body="Your attendance has been marked successfully.",
            data={},  # <-- Always pass a dict
        )
    except Exception:
        # Optionally log the error here
        pass

    # After attendance is marked
    hr_id = get_hr_id_from_roles_db(roles_db)
    if hr_id:
        try:
            notify_employee(
                db=employees_db,
                employee_id=hr_id,
                title="Employee Started Day",
                body=f"Employee {employee_id} has checked in.",
                data={"employee_id": str(employee_id)},
            )
        except Exception:
            # Optionally log the error here
            pass

    return SuccessResponse(
        code=200, message="Attendance marked successfully for today."
    )


# this api is for employee checkout time
def has_work_assigned_today(employee_id: int, db: Session) -> bool:
    from app.models.model import AssignWork

    today = datetime.utcnow().date()
    work = (
        db.query(AssignWork)
        .filter(
            AssignWork.employee_id == employee_id,
            cast(AssignWork.created_at, Date) == today,
        )
        .first()
    )
    return bool(work)


@router.post("/checkout", response_model=SuccessResponse)
def checkout(
    data: AttendanceInput,
    db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    roles_db: Session = Depends(get_roles_db),
):
    if not current_user.data:
        return current_user
    employee_id = current_user.data["employee_id"]

    today = datetime.utcnow().date()
    # First, check if there is an attendance record for today
    attendance = (
        db.query(Attendance)
        .filter(
            Attendance.employee_id == employee_id,
            Attendance.checkin_time.isnot(None),
            Attendance.checkin_time >= datetime.combine(today, datetime.min.time()),
            Attendance.checkin_time <= datetime.combine(today, datetime.max.time()),
        )
        .first()
    )

    if not attendance:
        return ErrorResponse(
            code=404,
            message="No attendance found for today. Please mark your attendance first.",
            data={"day_progress": False},
        )

    # If already checked out, return a specific message
    if attendance.checkout_time is not None:
        return ErrorResponse(
            code=400,
            message="You have already checked out for today.",
            data={"day_progress": False},
        )

    # --- New logic: Prevent checkout if no activities assigned unless marked as IDLE ---
    # Only apply this restriction to employees, not to PM, Admin, HR, or other roles
    user_role = str(current_user.data.get("role", "")).lower()
    
    if user_role == "employee" and getattr(data, "day_progress", False):
        if not has_work_assigned_today(employee_id, db):
            # If work is completed today (ended_at today), allow checkout
            if has_employee_done_work_today(employee_id, db):
                pass  # Allow checkout
            elif attendance.status != 4:  # AttendanceStatus.IDLE
                return ErrorResponse(
                    code=3001,
                    message="No activities are assigned for today. Please mark your attendance as IDLE before checking out.",
                    data={
                        "day_progress": True,
                        "attendance_id": attendance.id,
                    },
                )
        else:
            
            # Activities are assigned, check if work is done
            if (
                not has_employee_done_work_today(employee_id, db)
                and attendance.status != 4
            ):
                return ErrorResponse(
                    code=3001,
                    message="You cannot checkout as assigned work has not been done today.",
                    data={
                        "day_progress": True,
                        "attendance_id": attendance.id,
                    },
                )

    # Otherwise, mark checkout
    attendance.checkout_time = datetime.utcnow()
    attendance.checkout_latitude = data.latitude
    attendance.checkout_longitude = data.longitude
    db.commit()

    # Notify HR about employee end day
    hr_id = get_hr_id_from_roles_db(roles_db)
    if hr_id:
        try:
            notify_employee(
                db=db,
                employee_id=hr_id,
                title="Employee Ended Day",
                body=f"Employee {employee_id} has checked out.",
                data={"employee_id": str(employee_id)},
            )
        except Exception:
            pass

    return SuccessResponse(
        code=200,
        message="Attendance check-out marked successfully.",
        data={"day_progress": False},
    )


# this api is for to check checkin status of attendance
@router.get("/checkin/status", response_model=SuccessResponse)
def checkin_status(
    db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    employee_id = current_user.data["employee_id"]
    today = datetime.utcnow().date()
    attendance = (
        db.query(Attendance)
        .filter(
            Attendance.employee_id == employee_id,
            Attendance.checkin_time.isnot(None),
            Attendance.checkin_time >= datetime.combine(today, datetime.min.time()),
            Attendance.checkin_time <= datetime.combine(today, datetime.max.time()),
        )
        .first()
    )
    if attendance:
        if attendance.checkout_time is not None:
            return SuccessResponse(
                code=400,
                message="Completed attendance for today.",
                data={
                    "checked_in": True,
                    "checked_out": True,
                    "checkin_time": attendance.checkin_time,
                    "checkout_time": attendance.checkout_time,
                    "attendance_id": attendance.id,
                },
                success=False,
            )
        return SuccessResponse(
            code=200,
            message="User has checked in.",
            data={
                "checked_in": True,
                "checked_out": False,
                "checkin_time": attendance.checkin_time,
                "checkout_time": None,
                "attendance_id": attendance.id,
            },
            success=True,
        )
    else:
        return SuccessResponse(
            code=200,
            message="User has not checked in.",
            data={
                "checked_in": False,
                "checked_out": False,
                "checkin_time": None,
                "checkout_time": None,
                "attendance_id": None,
            },
            success=True,
        )


# this api os to get details of attendance month wise and other filters wise
@router.get("/details", response_model=SuccessResponse)
def get_attendance_month(
    filters: AttendanceMonthFilters = Depends(),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Attendance", "View")),
):
    if not current_user.data:
        return current_user


    # Import Employee model at the top for use throughout the function
    from app.models.model import Employee
    # --- Date filter logic ---
    # 1. If date_filter is provided, override from_date/to_date
    if filters.date_filter:
        from_date, to_date = get_date_range_from_filter(filters.date_filter)
        filters.from_date = from_date
        filters.to_date = to_date

    # 2. If only one of from_date/to_date is provided, error
    if (filters.from_date and not filters.to_date) or (
        filters.to_date and not filters.from_date
    ):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            data={},
        )

    # 3. If date is provided, ignore from_date/to_date and filter for that date only
    # (Optional: You can decide if date should override range, or be combined)
    # Extract filters
    employee_id = filters.employee_id
    checkin_time = filters.checkin_time
    checkout_time = filters.checkout_time
    year = filters.year
    month = filters.month
    from_date = filters.from_date
    to_date = filters.to_date
    date = filters.date
    columns = filters.columns
    page = filters.page
    page_size = filters.page_size
    is_all = getattr(filters, "is_all", False)
    is_export = getattr(filters, "is_export", False)
    # New filters
    search = getattr(filters, "search", None)
    status_filter = getattr(filters, "status", None)
    approval_status_filter = getattr(filters, "approval_status", None)
    approved_by_filter = getattr(filters, "approved_by", None)
    reporting_manager_id = getattr(filters, "reporting_manager_id", None)
    work_hours_filter = getattr(filters, "work_hours_filter", None)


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


    # --- Query construction ---
    query = attendance_db.query(Attendance)

    # Employee filter (CSV support)
    query = csv_filter(query, Attendance.employee_id, employee_id, func_lower=False)

    # Employee search filter (by name, code, email, etc.)
    if search:
        from app.utils.utils import search_filter
        from app.models.model import Employee
        # Fetch matching employee_ids from employees_db (separate DB)
        employee_search_query = employees_db.query(Employee.employee_id)
        employee_search_query = search_filter(employee_search_query, search, Employee.short_name, Employee.employee_code, Employee.email)
        matching_employee_ids = [row.employee_id for row in employee_search_query.all()]
        # Filter attendance by these employee_ids
        if matching_employee_ids:
            query = query.filter(Attendance.employee_id.in_(matching_employee_ids))
        else:
            # No matches, return empty result
            return SuccessResponse(
                code=200,
                message="Attendance records fetched successfully.",
                data={
                    "page": page,
                    "page_size": page_size,
                    "total_count": 0,
                    "total_records": 0,
                    "total_pages": 1,
                    "columns": [],
                    "total_columns": 0,
                    "default_columns": [],
                    "records": [],
                    "approved_attendance_count": 0,
                    "absent_na_count": 0,
                },
                success=True,
            )

    # Status filter
    if status_filter is not None:
        query = query.filter(Attendance.status == status_filter)

    # Approval status filter (will be applied after fetching approval logs)

    # Year/month filter
    if filters.year is not None:
        query = query.filter(
            (
                (Attendance.checkin_time.isnot(None))
                & (extract("year", Attendance.checkin_time) == year)
            )
            | (
                (Attendance.checkin_time.is_(None))
                & (extract("year", Attendance.created_at) == year)
            )
        )
    if filters.month is not None:
        query = query.filter(
            (
                (Attendance.checkin_time.isnot(None))
                & (extract("month", Attendance.checkin_time) == month)
            )
            | (
                (Attendance.checkin_time.is_(None))
                & (extract("month", Attendance.created_at) == month)
            )
        )

    # Single date filter takes precedence over the range; fall back to created_at
    # for records with no checkin (absent/leave) so they are included for that day,
    # consistent with the range and year/month filters below.
    if filters.date is not None:
        query = query.filter(
            (
                (Attendance.checkin_time.isnot(None))
                & (cast(Attendance.checkin_time, Date) == date)
            )
            | (
                (Attendance.checkin_time.is_(None))
                & (cast(Attendance.created_at, Date) == date)
            )
        )
    # Date range filter (only when a single date is not supplied)
    elif filters.from_date and filters.to_date:
        query = query.filter(
            (
                (Attendance.checkin_time.isnot(None))
                & (cast(Attendance.checkin_time, Date) >= from_date)
                & (cast(Attendance.checkin_time, Date) <= to_date)
            )
            | (
                (Attendance.checkin_time.is_(None))
                & (cast(Attendance.created_at, Date) >= from_date)
                & (cast(Attendance.created_at, Date) <= to_date)
            )
        )

    # Checkin/checkout time filter (date-based; value is a YYYY-MM-DD string)
    if filters.checkin_time is not None:
        query = query.filter(cast(Attendance.checkin_time, Date) == checkin_time)
    if filters.checkout_time is not None:
        query = query.filter(cast(Attendance.checkout_time, Date) == checkout_time)

    # Work hours filter — JSON numeric filter, same shape as work_done_filter in
    # /wd/all, e.g. {"operator": "gte", "value": 8} or
    # {"operator": "between", "value": 8, "value_max": 10}.
    # work_hours = checkout_time - checkin_time (in hours); only records with both
    # checkin and checkout can match.
    if work_hours_filter:
        from app.crud.work_done.filter_utils import parse_filter_json
        from app.utils.utils import NumericFilterOperator

        wh_params = parse_filter_json(work_hours_filter)
        wh_operator = wh_params.get("operator") if wh_params else None
        wh_value = wh_params.get("value") if wh_params else None
        if wh_operator and wh_value is not None:
            try:
                wh_value = float(wh_value)
            except (TypeError, ValueError):
                wh_value = None
        if wh_operator and wh_value is not None:
            work_hours_expr = (
                extract("epoch", Attendance.checkout_time - Attendance.checkin_time)
                / 3600.0
            )
            query = query.filter(
                Attendance.checkin_time.isnot(None),
                Attendance.checkout_time.isnot(None),
            )
            if wh_operator == NumericFilterOperator.EQUALS.value:
                query = query.filter(work_hours_expr == wh_value)
            elif wh_operator == NumericFilterOperator.NOT_EQUALS.value:
                query = query.filter(work_hours_expr != wh_value)
            elif wh_operator == NumericFilterOperator.GREATER_THAN.value:
                query = query.filter(work_hours_expr > wh_value)
            elif wh_operator == NumericFilterOperator.GREATER_THAN_OR_EQUAL.value:
                query = query.filter(work_hours_expr >= wh_value)
            elif wh_operator == NumericFilterOperator.LESS_THAN.value:
                query = query.filter(work_hours_expr < wh_value)
            elif wh_operator == NumericFilterOperator.LESS_THAN_OR_EQUAL.value:
                query = query.filter(work_hours_expr <= wh_value)
            elif wh_operator == NumericFilterOperator.BETWEEN.value:
                wh_value_max = wh_params.get("value_max")
                if wh_value_max is not None:
                    try:
                        wh_value_max = float(wh_value_max)
                    except (TypeError, ValueError):
                        wh_value_max = None
                if wh_value_max is not None:
                    lo, hi = min(wh_value, wh_value_max), max(wh_value, wh_value_max)
                    query = query.filter(work_hours_expr >= lo, work_hours_expr <= hi)

    # Reporting manager filter — limit to employees whose reporting_manager is in
    # the given id(s). Key: reporting_manager_id (CSV supported).
    if reporting_manager_id:
        manager_ids = [
            m.strip() for m in str(reporting_manager_id).split(",") if m.strip()
        ]
        if manager_ids:
            reportee_rows = (
                employees_db.query(EmployeeJobDetail.employee_id)
                .filter(EmployeeJobDetail.reporting_manager.in_(manager_ids))
                .all()
            )
            reportee_ids = [row.employee_id for row in reportee_rows]
            query = query.filter(Attendance.employee_id.in_(reportee_ids))

    # Role-based access
    user_id = current_user.data["employee_id"]
    user_role = str(current_user.data.get("role", "")).lower()

    if user_role in ("admin", "hr", "ops"):
        pass  # Can see all
    elif user_role == "pm":
        reporting_employees = (
            employees_db.query(EmployeeJobDetail.employee_id)
            .filter(EmployeeJobDetail.reporting_manager == user_id)
            .all()
        )
        reporting_ids = [row.employee_id for row in reporting_employees]
        query = query.filter(Attendance.employee_id.in_(reporting_ids))
    elif user_role == "employee":
        query = query.filter(Attendance.employee_id == user_id)

    # Order by check-in time (latest first); fall back to created_at when the
    # record has no check-in (e.g., leave/absent rows) so the ordering matches
    # the "date" the UI shows for each record.
    query = query.order_by(
        func.coalesce(Attendance.checkin_time, Attendance.created_at).desc()
    )
    total_records = query.count()
    total_count = attendance_db.query(Attendance).count()

    # --- Count of approved attendance and ABSENT_NA ---
    # Fetch approval logs for all attendance records
    from app.models.model import AttendanceApproval
    attendance_ids = [a.id for a in query]
    approval_logs = (
        attendance_db.query(AttendanceApproval)
        .filter(AttendanceApproval.attendance_id.in_(attendance_ids))
        .all()
    )
    # --- Approval status filter (simple: any log with status == filter) ---
    if approval_status_filter is not None:
        # Get attendance IDs with any approval log matching the status
        matching_attendance_ids = set(log.attendance_id for log in approval_logs if getattr(log, "status", None) == approval_status_filter)
        query = query.filter(Attendance.id.in_(matching_attendance_ids))
        # Recompute attendance_ids and approval_logs after filtering
        attendance_ids = [a.id for a in query]
        approval_logs = (
            attendance_db.query(AttendanceApproval)
            .filter(AttendanceApproval.attendance_id.in_(attendance_ids))
            .all()
        )

    # --- Approved-by filter (latest approval step/role: PM, OPS, HR, ADMIN) ---
    if approved_by_filter:
        requested_steps = {
            s.strip().upper() for s in approved_by_filter.split(",") if s.strip()
        }
        # Determine the latest approval log (by approved_at) per attendance
        latest_step_by_attendance = {}
        for log in approval_logs:
            current = latest_step_by_attendance.get(log.attendance_id)
            if current is None or (log.approved_at or log.created_at) > (
                current.approved_at or current.created_at
            ):
                latest_step_by_attendance[log.attendance_id] = log
        matching_attendance_ids = {
            att_id
            for att_id, log in latest_step_by_attendance.items()
            if (log.step or "").upper() in requested_steps
        }
        query = query.filter(Attendance.id.in_(matching_attendance_ids))
        # Recompute attendance_ids and approval_logs after filtering
        attendance_ids = [a.id for a in query]
        approval_logs = (
            attendance_db.query(AttendanceApproval)
            .filter(AttendanceApproval.attendance_id.in_(attendance_ids))
            .all()
        )

    # Count of approved attendance (status == 1 or custom logic)
    approved_attendance_count = sum(1 for log in approval_logs if getattr(log, "status", None) == 1)
    # Count of ABSENT_NA status in Attendance
    absent_na_count = query.filter(Attendance.status == 7).count()

    # --- Handle is_export ---
    if is_export and filters_applied:
        attendances = query.all()
        total_records = len(attendances)
        page = 1
        page_size = total_records
        total_pages = 1

        # Fetch employee details for all attendance records
        employee_ids = set(a.employee_id for a in attendances)
        employees = (
            employees_db.query(Employee)
            .filter(Employee.employee_id.in_(employee_ids))
            .all()
        )
        employee_map = {emp.employee_id: emp for emp in employees}

        # Fetch reporting manager details from EmployeeJobDetail (employees DB)
        job_details_export = (
            employees_db.query(EmployeeJobDetail)
            .filter(EmployeeJobDetail.employee_id.in_(employee_ids))
            .all()
        )
        manager_ids_export = {
            j.reporting_manager for j in job_details_export if j.reporting_manager
        }
        managers_export = (
            employees_db.query(Employee)
            .filter(Employee.employee_id.in_(manager_ids_export))
            .all()
            if manager_ids_export
            else []
        )
        manager_name_map_export = {
            m.employee_id: m.short_name for m in managers_export
        }
        reporting_manager_for_employee_export = {
            j.employee_id: {
                "id": j.reporting_manager,
                "name": manager_name_map_export.get(j.reporting_manager),
            }
            for j in job_details_export
        }

        # Fetch approval logs for all attendance records
        from app.models.model import AttendanceApproval

        approval_logs = (
            attendance_db.query(AttendanceApproval)
            .filter(AttendanceApproval.attendance_id.in_([a.id for a in attendances]))
            .all()
        )
        approval_map = {}
        for log in approval_logs:
            if log.attendance_id not in approval_map:
                approval_map[log.attendance_id] = []
            approval_map[log.attendance_id].append(
                {
                    "step": log.step,
                    "status": log.status,
                    "remarks": log.remarks,
                    "approved_at": log.approved_at,
                    "created_at": log.created_at,
                }
            )

        # Fetch work data using fetchers and builders
        fetched_data = fetch_all_work_data_for_employees(
            employee_ids, attendance_db, projects_db
        )
        work_data_maps = build_work_data_maps(fetched_data)

        # Construct the response dynamically
        result = []
        for attendance in attendances:
            checkin = AttendanceCheckSchema(
                time=attendance.checkin_time,
                latitude=(
                    attendance.checkin_latitude if attendance.checkin_latitude else 0
                ),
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
                    attendance.checkout_longitude
                    if attendance.checkout_longitude
                    else 0
                ),
            )
            work_hours = ""
            if attendance.checkin_time and attendance.checkout_time:
                delta = attendance.checkout_time - attendance.checkin_time
                total_minutes = int(delta.total_seconds() // 60)
                hours = total_minutes // 60
                minutes = total_minutes % 60
                work_hours = f"{hours:02d}:{minutes:02d}"

            # Fetch employee details dynamically
            employee_obj = employee_map.get(attendance.employee_id)
            employee_info = {
                "id": employee_obj.employee_id if employee_obj else None,
                "name": employee_obj.short_name if employee_obj else "",
                "code": employee_obj.employee_code if employee_obj else "",
                "reporting_manager": reporting_manager_for_employee_export.get(
                    attendance.employee_id, {"id": None, "name": None}
                ),
            }

            # Fetch logs for the current attendance
            logs = approval_map.get(attendance.id, [])

            # Filter logs to include only the latest log for each step
            latest_logs = {}
            for log in logs:
                step = log["step"]
                if (
                    step not in latest_logs
                    or log["approved_at"] > latest_logs[step]["approved_at"]
                ):
                    latest_logs[step] = log
            latest_logs = list(latest_logs.values())

            # Sort the latest logs by `approved_at` or `created_at` in descending order
            latest_logs = sorted(
                latest_logs,
                key=lambda x: x["approved_at"] or x["created_at"],
                reverse=True,
            )

            # Determine dynamic action based on the most recent log
            action = "Submitted"
            if latest_logs:
                most_recent_log = latest_logs[
                    0
                ]  # The first log after sorting is the most recent
                action = f"Approved by {most_recent_log['step']}"

            # Fetch the latest approval status from the most recent log
            approval_status = most_recent_log["status"] if latest_logs else None

            # Construct dynamic logs structure
            dynamic_logs = {}
            for log in latest_logs:
                step = log["step"]
                dynamic_logs[step] = {
                    "is_approved": log["status"]
                    is not None,  # True if any action is taken
                    "status": log["status"],
                    "remarks": log["remarks"],
                }

            # Get work info using builder function
            work_info = build_work_info_for_employee(attendance.employee_id, work_data_maps)

            result.append(
                {
                    "id": attendance.id,
                    "employee": employee_info,
                    "checkin": {
                        "time": attendance.checkin_time,
                        "latitude": attendance.checkin_latitude,
                        "logitude": attendance.checkin_longitude,
                    },
                    "checkout": {
                        "time": attendance.checkout_time,
                        "latitude": attendance.checkout_latitude,
                        "logitude": attendance.checkout_longitude,
                    },
                    "status": attendance.status,
                    "work_hours": work_hours,
                    "created_at": (
                        attendance.checkin_time
                        or attendance.created_at
                    ),
                    "employee_remarks": attendance.employee_remarks,
                    "can_hr_mark_attendance": False,  # Replace with actual logic if needed
                    "action": action,
                    "approval_status": approval_status,
                    "logs": dynamic_logs,
                    "site": work_info.site.model_dump() if work_info.site else None,
                    "project": work_info.project.model_dump() if work_info.project else None,
                    "circle": work_info.circle.model_dump() if work_info.circle else None,
                    "activity": work_info.activity.model_dump() if work_info.activity else None,
                    "activity_status": work_info.activity_status,
                }
            )

        return SuccessResponse(
            code=200,
            message="Attendance records fetched successfully.",
            data={
                "page": page,
                "page_size": page_size,
                "total_count": total_records,
                "total_records": total_records,
                "total_pages": total_pages,
                "records": result,
            },
        )

    # --- Pagination logic with is_all ---
    if is_all:
        attendances = query.all()
        total_pages = 1
        page = 1
        page_size = len(attendances)
    else:
        # Update total_records after approval_status filter
        total_records = query.count()
        total_pages = (total_records + page_size - 1) // page_size
        query = query.offset((page - 1) * page_size).limit(page_size)
        attendances = query.all()

    # --- Approval status filter (simple: any log with status == filter) ---
    if approval_status_filter is not None:
        # Get attendance IDs with any approval log matching the status
        matching_attendance_ids = set(log.attendance_id for log in approval_logs if getattr(log, "status", None) == approval_status_filter)
        attendances = [a for a in attendances if a.id in matching_attendance_ids]

    # Batch fetch employees for this page
    employee_ids = set(a.employee_id for a in attendances)
    employees = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(employee_ids))
        .all()
    )
    employee_map = {emp.employee_id: emp for emp in employees}

    # Fetch reporting manager details from EmployeeJobDetail (employees DB)
    job_details_page = (
        employees_db.query(EmployeeJobDetail)
        .filter(EmployeeJobDetail.employee_id.in_(employee_ids))
        .all()
    )
    manager_ids_page = {
        j.reporting_manager for j in job_details_page if j.reporting_manager
    }
    managers_page = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(manager_ids_page))
        .all()
        if manager_ids_page
        else []
    )
    manager_name_map_page = {m.employee_id: m.short_name for m in managers_page}
    reporting_manager_for_employee_page = {
        j.employee_id: {
            "id": j.reporting_manager,
            "name": manager_name_map_page.get(j.reporting_manager),
        }
        for j in job_details_page
    }

    # Fetch work data using fetchers and builders
    fetched_data = fetch_all_work_data_for_employees(
        employee_ids, attendance_db, projects_db
    )
    work_data_maps = build_work_data_maps(fetched_data)

    # --- Column selection logic ---
    allowed_columns = {
        "id": "id",
        "employee": "employee",
        "date": "created_at",
        "checkin": "checkin",
        "checkout": "checkout",
        "status": "status",
        "work_hours": "work_hours",
        "employee_remarks": "employee_remarks",
        "action": "action",
        "approval_status": "approval_status",
        "logs": "logs",
        "site": "site",
        "project": "project",
        "activity": "activity",
        "activity_status": "activity_status",
    }
    columns_list = list(allowed_columns.keys())
    total_columns = len(columns_list)
    default_columns = columns_list  # Default to all columns if none are specified

    # Parse requested columns
    requested_columns = (
        [col.strip() for col in (filters.columns or "").split(",") if col.strip()]
        if filters.columns
        else default_columns
    )

    # Validate requested columns
    invalid_columns = [col for col in requested_columns if col not in allowed_columns]
    if invalid_columns:
        return ErrorResponse(
            code=400,
            message=f"Invalid columns requested: {', '.join(invalid_columns)}",
            success=False,
        )

    # Ensure "id" is always included
    if "id" not in requested_columns:
        requested_columns.insert(0, "id")

    # Fetch approval logs for all attendance records
    from app.models.model import AttendanceApproval

    approval_logs = (
        attendance_db.query(AttendanceApproval)
        .filter(AttendanceApproval.attendance_id.in_([a.id for a in attendances]))
        .all()
    )
    approval_map = {}
    for log in approval_logs:
        if log.attendance_id not in approval_map:
            approval_map[log.attendance_id] = []
        approval_map[log.attendance_id].append(
            {
                "step": log.step,
                "status": log.status,
                "remarks": log.remarks,
                "approved_at": log.approved_at,
                "created_at": log.created_at,
            }
        )

    # Expand leave records for paginated attendances
    expanded_result = []
    for attendance in attendances:
        if attendance.leave_id:
            leave = (
                attendance_db.query(LeaveApplication)
                .filter(LeaveApplication.id == attendance.leave_id)
                .first()
            )
            if leave:
                # Iterate from latest date to earliest so per-leave rows are
                # emitted in descending date order, matching the SQL sort.
                current_date = leave.to_date
                while current_date >= leave.from_date:
                    checkin = AttendanceCheckSchema(time=None, latitude=0, logitude=0)
                    checkout = AttendanceCheckSchema(time=None, latitude=0, logitude=0)
                    employee_obj = employee_map.get(attendance.employee_id)
                    employee_info = {
                        "id": employee_obj.employee_id if employee_obj else None,
                        "name": employee_obj.short_name if employee_obj else "",
                        "code": employee_obj.employee_code if employee_obj else "",
                        "reporting_manager": reporting_manager_for_employee_page.get(
                            attendance.employee_id, {"id": None, "name": None}
                        ),
                    }
                    can_mark = False
                    status_code = attendance.status
                    try:
                        status_label = AttendanceStatus(status_code).name
                    except ValueError:
                        # Handle unknown status codes gracefully
                        status_label = f"UNKNOWN_{status_code}"

                    dt = datetime.combine(
                        current_date, datetime.min.time(), tzinfo=timezone.utc
                    )

                    attendance_record = AttendanceMonthSchema(
                        id=attendance.id,
                        employee=employee_info,
                        checkin=checkin,
                        checkout=checkout,
                        status=None,
                        work_hours="",
                        created_at=dt,
                    ).model_dump()
                    attendance_record["status"] = {
                        "code": status_code,
                        "label": status_label,
                    }
                    attendance_record["employee_remarks"] = getattr(
                        attendance, "employee_remarks", None
                    )
                    attendance_record["can_hr_mark_attendance"] = can_mark
                    attendance_record["action"] = "Applied for leave"
                    attendance_record["approval_status"] = status_code
                    attendance_record["logs"] = {}
                    attendance_record["site"] = None
                    attendance_record["project"] = None
                    attendance_record["circle"] = None
                    attendance_record["activity"] = None
                    attendance_record["activity_status"] = None
                    expanded_result.append(attendance_record)
                    current_date -= timedelta(days=1)
            else:
                # fallback: add a single record for the attendance
                checkin = AttendanceCheckSchema(time=None, latitude=0, logitude=0)
                checkout = AttendanceCheckSchema(time=None, latitude=0, logitude=0)
                employee_obj = employee_map.get(attendance.employee_id)
                employee_info = {
                    "id": employee_obj.employee_id if employee_obj else None,
                    "name": employee_obj.short_name if employee_obj else "",
                    "code": employee_obj.employee_code if employee_obj else "",
                    "reporting_manager": reporting_manager_for_employee_page.get(
                        attendance.employee_id, {"id": None, "name": None}
                    ),
                }
                can_mark = False
                status_code = attendance.status
                try:
                    status_label = AttendanceStatus(status_code).name
                except ValueError:
                    # Handle unknown status codes gracefully
                    status_label = f"UNKNOWN_{status_code}"
                created_at_value = attendance.created_at
                attendance_record = AttendanceMonthSchema(
                    id=attendance.id,
                    employee=employee_info,
                    checkin=checkin,
                    checkout=checkout,
                    status=None,
                    work_hours="",
                    created_at=created_at_value,
                    # created_at=str(attendance.created_at),
                ).model_dump()
                attendance_record["status"] = {
                    "code": status_code,
                    "label": status_label,
                }
                attendance_record["employee_remarks"] = getattr(
                    attendance, "employee_remarks", None
                )
                attendance_record["can_hr_mark_attendance"] = can_mark
                attendance_record["action"] = "Applied for leave"
                attendance_record["approval_status"] = status_code
                attendance_record["logs"] = {}
                attendance_record["site"] = None
                attendance_record["project"] = None
                attendance_record["circle"] = None
                attendance_record["activity"] = None
                attendance_record["activity_status"] = None
                expanded_result.append(attendance_record)
        else:
            checkin = AttendanceCheckSchema(
                time=attendance.checkin_time,
                latitude=(
                    attendance.checkin_latitude if attendance.checkin_latitude else 0
                ),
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
                    attendance.checkout_longitude
                    if attendance.checkout_longitude
                    else 0
                ),
            )
            work_hours = ""
            if attendance.checkin_time and attendance.checkout_time:
                delta = attendance.checkout_time - attendance.checkin_time
                total_minutes = int(delta.total_seconds() // 60)
                hours = total_minutes // 60
                minutes = total_minutes % 60
                work_hours = f"{hours:02d}:{minutes:02d}"
            employee_obj = employee_map.get(attendance.employee_id)
            employee_info = {
                "id": employee_obj.employee_id if employee_obj else None,
                "name": employee_obj.short_name if employee_obj else "",
                "code": employee_obj.employee_code if employee_obj else "",
                "reporting_manager": reporting_manager_for_employee_page.get(
                    attendance.employee_id, {"id": None, "name": None}
                ),
            }
            can_mark = can_hr_mark_attendance(
                employee_id=attendance.employee_id,
                attendace_date=(
                    attendance.checkin_time.date() if attendance.checkin_time else None
                ),
                attendance_db=attendance_db,
            )
            status_code = attendance.status
            try:
                status_label = AttendanceStatus(status_code).name
            except ValueError:
                # Handle unknown status codes gracefully
                status_label = f"UNKNOWN_{status_code}"
            created_at_value = (
                attendance.checkin_time
                or attendance.created_at
            )
            attendance_record = AttendanceMonthSchema(
                id=attendance.id,
                employee=employee_info,
                checkin=checkin,
                checkout=checkout,
                status=None,
                work_hours=work_hours,
                created_at=created_at_value,
                # created_at=str(attendance.created_at),
            ).model_dump()
            attendance_record["status"] = {"code": status_code, "label": status_label}
            attendance_record["employee_remarks"] = getattr(
                attendance, "employee_remarks", None
            )
            attendance_record["can_hr_mark_attendance"] = can_mark
            logs = approval_map.get(attendance.id, [])
            latest_logs = {}
            for log in logs:
                step = log["step"]
                if (
                    step not in latest_logs
                    or log["approved_at"] > latest_logs[step]["approved_at"]
                ):
                    latest_logs[step] = log
            latest_logs = list(latest_logs.values())
            latest_logs = sorted(
                latest_logs,
                key=lambda x: x["approved_at"] or x["created_at"],
                reverse=True,
            )
            action = "Submitted by employee"
            most_recent_log = None
            if latest_logs:
                most_recent_log = latest_logs[0]
                action = f"Approved by {most_recent_log['step']}"
            # Approval status must come from the latest approval log,
            # NOT from attendance.status (that field is the employee-marked
            # status and represents what the employee originally submitted).
            approval_status = most_recent_log["status"] if most_recent_log else None
            dynamic_logs = {}
            for log in latest_logs:
                step = log["step"]
                dynamic_logs[step] = {
                    "is_approved": log["status"] is not None,
                    "status": log["status"],
                    "remarks": log["remarks"],
                }
            attendance_record["action"] = action
            attendance_record["approval_status"] = approval_status
            attendance_record["logs"] = dynamic_logs
            
            # Add site, project, circle, and activity info using builder function
            work_info = build_work_info_for_employee(attendance.employee_id, work_data_maps)
            
            attendance_record["site"] = work_info.site.model_dump() if work_info.site else None
            attendance_record["project"] = work_info.project.model_dump() if work_info.project else None
            attendance_record["circle"] = work_info.circle.model_dump() if work_info.circle else None
            attendance_record["activity"] = work_info.activity.model_dump() if work_info.activity else None
            attendance_record["activity_status"] = work_info.activity_status
            expanded_result.append(attendance_record)

    # --- After expansion, trim result to page_size if needed ---
    # Re-sort by the displayed date (desc) because leave rows expand into
    # multiple per-day rows whose dates can fall outside the original SQL
    # sort key (the attendance row's checkin_time/created_at).
    def _sort_key(rec):
        ts = rec.get("created_at")
        # Records without a usable timestamp sink to the bottom of desc order.
        if ts is None:
            return (0, datetime.min.replace(tzinfo=timezone.utc), rec.get("id") or 0)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (1, ts, rec.get("id") or 0)

    expanded_result.sort(key=_sort_key, reverse=True)

    if not is_all:
        paginated_result = expanded_result[:page_size]
    else:
        paginated_result = result
        page = 1
        page_size = len(result)
        total_pages = 1

    # --- Add new keys to response: approved_attendance_count, absent_na_count ---
    return SuccessResponse(
        code=200,
        message="Attendance records fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "pending_count": total_count-approved_attendance_count,
            "approved_attendance_count": approved_attendance_count,  # Count of approved attendance
            "absent_na_count": absent_na_count,  # Count of ABSENT_NA status
            "total_count": total_count,
            "total_records": len(paginated_result),
            "total_pages": total_pages,
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "records": paginated_result,
        },
        success=True,
    )


# this api is for approving attendance of the employee
@router.post("/approve/{attendance_id}", response_model=SuccessResponse)
def approve_attendance_route(
    payload: AttendanceApprovalRequest,
    attendance_id: int = Path(..., description="Attendance ID"),
    employees_db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Attendance", "Approve")),
):
    if not current_user.data:
        return current_user
    return approve_attendance(
        attendance_id=attendance_id,
        payload=payload,
        employees_db=employees_db,
        roles_db=roles_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


# this api is to get attendance approvals details
@router.get("/approvals/{attendance_id}", response_model=SuccessResponse)
def get_attendance_approvals_route(
    attendance_id: int = Path(..., description="Attendance ID"),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Attendance", "View")),
):
    if not current_user.data:
        return current_user
    return get_attendance_approvals(
        attendance_id=attendance_id,
        attendance_db=attendance_db,
        employees_db=employees_db,
        roles_db=roles_db,  # <-- Pass this to the function
        current_user=current_user.data,
    )


def get_all_attendance_statuses():
    status_list = [
        {"code": status.value, "name": status.name} for status in AttendanceStatus
    ]
    return SuccessResponse(
        code=200,
        message="Attendance statuses fetched successfully.",
        data=status_list,
        success=True,
    )


@router.get("/statuses", response_model=SuccessResponse)
def get_all_attendance_statuses_route(
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user
    return get_all_attendance_statuses()


# this api is for marking attendance status as idle
@router.post("/emp/remarks/{attendance_id}", response_model=SuccessResponse)
def mark_attendance_idle(
    attendance_id: int = Path(..., description="Attendance ID"),
    remarks: Optional[str] = Body(None, embed=True),
    db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
):
    attendance = db.query(Attendance).filter(Attendance.id == attendance_id).first()
    if not attendance:
        return ErrorResponse(code=404, message="Attendance record not found.")

    # --- Prevent marking as IDLE more than once ---
    if attendance.status == 4:  # AttendanceStatus.IDLE
        return ErrorResponse(
            code=400,
            message="Attendance is already marked as IDLE.",
        )

    employee_id = attendance.employee_id
    # attendance_date = (
    #     attendance.checkin_time.date() if attendance.checkin_time else None
    # )

    # Check if any work is assigned for this employee on this date

    # work_assigned = (
    #     db.query(AssignWork)
    #     .filter(
    #         AssignWork.employee_id == employee_id,
    #         cast(AssignWork.created_at, Date) == attendance_date,
    #     )
    #     .first()
    # )
    # if work_assigned:
    #     return ErrorResponse(
    #         code=400,
    #         message="Cannot mark as IDLE: work is assigned to this employee for this day.",
    #     )

    user_role = str(current_user.data.get("role", "")).lower()
    current_user_id = current_user.data["employee_id"]

    # Only allow employees to mark their own attendance as IDLE
    # HR/Admin can mark anyone's attendance as IDLE
    if user_role == "employee" and employee_id != current_user_id:
        return ErrorResponse(
            code=403,
            message="Employees can only mark their own attendance as IDLE.",
        )

    allowed_roles = {"hr", "admin", "employee"}
    if user_role not in allowed_roles:
        return ErrorResponse(
            code=403,
            message="You do not have permission to mark attendance as IDLE.",
        )

    attendance.status = 4  # AttendanceStatus.IDLE
    attendance.employee_remarks = remarks
    db.commit()

    return SuccessResponse(
        code=200,
        message="Attendance marked as IDLE successfully.",
        data={
            "attendance_id": attendance_id,
            "status": attendance.status,
            "employee_remarks": attendance.employee_remarks,
        },
    )


@router.get("/summarize", response_model=SuccessResponse)
def get_summarized_attendance(
    filters: AttendanceMonthFilters = Depends(),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),  # Ensure authentication
    permission: None = Depends(require_permission("Attendance", "View")),
):
    if not current_user.data:  # Check if the user is authenticated
        return current_user

    # Pass the date filter to the summarize_attendance_records function
    return summarize_attendance_records(
        filters=filters,
        attendance_db=attendance_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.get("/details/{employee_id}", response_model=SuccessResponse)
def get_attendance_by_employee_id_route(
    employee_id: int = Path(..., description="Employee ID"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(10, ge=1, le=100, description="Number of records per page"),
    date_filter: Optional[str] = Query(
        None, description="Date filter shortcut (e.g. this_month, last_7_days)"
    ),
    from_date: Optional[date] = Query(None),
    to_date: Optional[date] = Query(None),
    date: Optional[date] = Query(None, description="ISO format date (YYYY-MM-DD)"),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),  # Ensure authentication
    permission: None = Depends(require_permission("Attendance", "View")),
):

    if not current_user.data:  # Check if the user is authenticated
        return current_user

    return get_attendance_by_employee_id(
        employee_id=employee_id,
        page=page,
        page_size=page_size,
        date_filter=date_filter,
        from_date=from_date,
        to_date=to_date,
        date=date,
        attendance_db=attendance_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user,  # Pass the authenticated user
    )


@router.get("/employees/attendance-count", response_model=SuccessResponse)
def get_employees_attendance_count_route(
    filters: AttendanceMonthFilters = Depends(),  # Use filters for dynamic filtering
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),  # Ensure authentication
    permission: None = Depends(require_permission("Attendance", "View")),
):
    if not current_user.data:  # Check if the user is authenticated
        return current_user

    # Pass the filters to the `get_employees_attendance_count` function
    return get_employees_attendance_count(
        filters=filters,
        attendance_db=attendance_db,
        employees_db=employees_db,
        current_user=current_user.data,  # Pass the authenticated user
    )


@router.post("/apply-leave", response_model=SuccessResponse)
def apply_leave_route(
    leave_type: str = Form(..., description="Type of leave (Sick, Casual)"),
    from_date: str = Form(..., description="Start date of the leave (YYYY-MM-DD)"),
    to_date: str = Form(..., description="End date of the leave (YYYY-MM-DD)"),
    reason: Optional[str] = Form(None, description="Reason for leave (optional)"),
    attachment: Optional[UploadFile] = File(
        None, description="Attachment file for the leave (optional)"
    ),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user

    # Validate leave_type
    allowed_leave_types = {
        "sick leave",
        "casual leave",
        "paid leave",
        "unpaid leave",
        "emergency leave",
    }
    if leave_type.lower() not in allowed_leave_types:
        return ErrorResponse(
            code=400,
            message=f"Invalid leave type. Allowed values are: {', '.join(allowed_leave_types)}.",
        )

    # Validate and convert dates
    try:
        from_date_obj = date.fromisoformat(from_date)
        to_date_obj = date.fromisoformat(to_date)
    except ValueError:
        return ErrorResponse(code=400, message="Invalid date format. Use YYYY-MM-DD.")


    # Ensure `to_date` is not earlier than `from_date`
    if to_date_obj < from_date_obj:
        return ErrorResponse(
            code=400, message="to_date cannot be earlier than from_date."
        )

    # Handle attachment: If selected but no file is provided, set it to None
    if attachment and not attachment.filename:
        attachment = None

    # Validate attachment file type if a file is provided
    if attachment:
        allowed_exts = (".jpg", ".jpeg", ".png", ".pdf", ".doc", ".docx")
        filename = attachment.filename.lower()
        if not any(filename.endswith(ext) for ext in allowed_exts):
            return ErrorResponse(
                code=400,
                message="attachment must be a valid file (jpg, jpeg, png, pdf, doc, docx).",
            )

    # Call the `apply_leave` function
    return apply_leave(
        leave_type=leave_type,
        from_date=from_date_obj,
        to_date=to_date_obj,
        reason=reason,
        attachment=attachment,
        attendance_db=attendance_db,
        employees_db=employees_db,
        current_user=current_user.data,  # Pass the authenticated user
    )


# --- On Duty Route ---
from app.schemas.attendance import OnDutyRequest

@router.post("/apply-onduty", response_model=SuccessResponse)
def apply_onduty_route(
    payload: OnDutyRequest,
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
):
    if not current_user.data:
        return current_user

    # Validate and convert dates
    try:
        from_date_obj = date.fromisoformat(payload.from_date)
        to_date_obj = date.fromisoformat(payload.to_date)
    except ValueError:
        return ErrorResponse(code=400, message="Invalid date format. Use YYYY-MM-DD.")

    # Ensure `to_date` is not earlier than `from_date`
    if to_date_obj < from_date_obj:
        return ErrorResponse(
            code=400, message="to_date cannot be earlier than from_date."
        )

    if not payload.location or not payload.location.strip():
        return ErrorResponse(code=400, message="Outstation location is required.")

    return apply_onduty(
        payload=payload,
        attendance_db=attendance_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )
