 
from app.utils.response import ErrorResponse, SuccessResponse
from collections import defaultdict
from datetime import datetime

from sqlalchemy import func, exists, select
from sqlalchemy.orm import Session

from app.models.model import (
    Activity,
    AssignWork,
    Circle,
    Employee,
    EmployeeJobDetail,
    Project,
    PurchaseOrder,
    Site,
    Type,
    WorkProgress,
    WorkSite,
    WorkSiteActivity,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter

from .helpers import (
    STATUSES,
    calculate_site_status_from_assignments,
    calculate_type_status_from_assignments,
    get_status_name,
)


def get_work_assignments(
    *,
    filters: dict,
    attendance_db: Session,
    employees_db: Session,
    projects_db: Session,
    current_user,
):
    """
    Fetch assigned work to employees with advanced filtering, pagination,
    and role-based access control.

    Supported filters include:
    - page, page_size, is_all, columns
    - from_date, to_date, date
    - employee_id, assigned_by
    - project_id, site_id, po_id
    - type_id, activity_id
    - status
    - circle_code (Circle.code, not id)
    - visit_no
    - search
    """

    from sqlalchemy import Date, cast
    from sqlalchemy.orm import aliased

    # Convert filters to dict for compatibility

    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)
    columns = filters.get("columns")

    # Set defaults if None
    if page is None or not isinstance(page, int) or page < 1:
        page = 1
    if page_size is None or not isinstance(page_size, int) or page_size < 1:
        page_size = 10

    from app.models.model import Employee, Project, Site, Circle
    from app.utils.utils import search_filter
    query = attendance_db.query(AssignWork)

    user_id = current_user["employee_id"]
    user_role = str(current_user.get("role", "")).lower()

    # --- Date range filter validation ---
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            data={},
        )
    if from_date is not None and to_date is not None:
        query = query.filter(cast(AssignWork.created_at, Date) >= from_date)
        query = query.filter(cast(AssignWork.created_at, Date) <= to_date)

    # exact date filter
    date = filters.get("date")
    if date is not None:
        query = query.filter(cast(AssignWork.created_at, Date) == date)

    query = csv_filter(
        query, AssignWork.employee_id, filters.get("employee_id"), func_lower=False
    )
    query = csv_filter(
        query, AssignWork.assigned_by, filters.get("assigned_by"), func_lower=False
    )

    # --- Search filter for /work/all ---
    search = filters.get("search")
    if search:
        # Get matching employee_ids from employees_db
        employee_search_query = employees_db.query(Employee.employee_id)
        employee_search_query = search_filter(employee_search_query, search, Employee.short_name, Employee.employee_code)
        matching_employee_ids = [row.employee_id for row in employee_search_query.all()]
        # Get matching project_ids from projects_db
        project_search_query = projects_db.query(Project.id)
        project_search_query = search_filter(project_search_query, search, Project.name)
        matching_project_ids = [row.id for row in project_search_query.all()]
        # Get matching site_ids from projects_db
        site_search_query = projects_db.query(Site.id)
        site_search_query = search_filter(site_search_query, search, Site.name)
        matching_site_ids = [row.id for row in site_search_query.all()]
        # Get matching circle_ids from projects_db
        circle_search_query = projects_db.query(Circle.id)
        circle_search_query = search_filter(circle_search_query, search, Circle.name)
        matching_circle_ids = [row.id for row in circle_search_query.all()]
        # Apply filters if any matches found
        if any([matching_employee_ids, matching_project_ids, matching_site_ids, matching_circle_ids]):
            # Join with WorkSite to filter by project, site, circle
            from sqlalchemy.orm import aliased
            WorkSiteAlias = aliased(WorkSite)
            query = query.join(WorkSiteAlias, AssignWork.work_site_id == WorkSiteAlias.id)
            query = query.filter(
                (
                    AssignWork.employee_id.in_(matching_employee_ids)
                    | WorkSiteAlias.project_id.in_(matching_project_ids)
                    | WorkSiteAlias.site_id.in_(matching_site_ids)
                    | WorkSiteAlias.circle_id.in_(matching_circle_ids)
                )
            )
        else:
            # No matches, return empty result as SuccessResponse
            return SuccessResponse(
                code=200,
                message="No records found for the given search.",
                data={
                    "records": [],
                    "total_count": 0,
                    "pending_count": 0,
                    "in_progress_count": 0,
                    "completed_count": 0,
                },
                success=True,
            )

    # --- Join WorkSite for project_id, site_id, and po_id (CSV support) ---
    WorkSiteAlias = aliased(WorkSite)
    project_id = filters.get("project_id")
    site_id = filters.get("site_id")
    po_id = filters.get("po_id")
    circle_code = filters.get("circle_code")
    visit_no_filter = filters.get("visit_no")  # Now uses numeric filter (JSON format)
    # Join WorkSite if any WorkSite-related filter is present
    if project_id is not None or site_id is not None or po_id is not None or circle_code is not None:
        query = query.join(WorkSiteAlias, AssignWork.work_site_id == WorkSiteAlias.id)
        query = csv_filter(
            query, WorkSiteAlias.project_id, project_id, func_lower=False
        )
        query = csv_filter(query, WorkSiteAlias.site_id, site_id, func_lower=False)
        query = csv_filter(
            query, WorkSiteAlias.purchase_order_id, po_id, func_lower=False
        )
        # Filter by circle_code using projects_db (Circle is in projects DB)
        if circle_code is not None:
            from app.models.model import Circle
            circle_ids = [row.id for row in projects_db.query(Circle.id).filter(Circle.code.ilike(f"%{circle_code}%")).all()]
            if circle_ids:
                query = query.filter(WorkSiteAlias.circle_id.in_(circle_ids))
            else:
                # No matching circles, return empty result
                return SuccessResponse(
                    code=200,
                    message="No records found for the given circle_code.",
                    data={
                        "records": [],
                        "total_count": 0,
                        "pending_count": 0,
                        "in_progress_count": 0,
                        "completed_count": 0,
                    },
                    success=True,
                )
    
    # Visit number filter - moved to post-query filtering (applied after records are built)
    # This allows for gt, lt, gte, lte, eq, between operators

    # --- Apply type_id/activity_id filter using subquery (CSV support) ---
    type_id = filters.get("type_id")
    activity_id = filters.get("activity_id")
    if type_id is not None or activity_id is not None:
        # New flow: filter WorkSiteActivity directly by type_id/activity_id
        wsa_query = attendance_db.query(WorkSiteActivity.id)
        if type_id is not None:
            wsa_query = csv_filter(
                wsa_query, WorkSiteActivity.type_id, type_id, func_lower=False
            )
        if activity_id is not None:
            wsa_query = csv_filter(
                wsa_query, WorkSiteActivity.activity_id, activity_id, func_lower=False
            )
        work_site_activity_ids = [row[0] for row in wsa_query.all()]
        if work_site_activity_ids:
            query = query.filter(AssignWork.work_id.in_(work_site_activity_ids))
        else:
            # Instead of returning early, continue to compute global counts and return empty records
            all_records = []
    # --- Apply all other filters except status ---
    for field, value in filters.items():
        if value is not None and field not in (
            "from_date",
            "to_date",
            "date",
            "status",
            "project_id",
            "site_id",
            "type_id",
            "activity_id",
            "employee_id",
            "assigned_by",
            "po_id",
            "circle_code",
        ):
            col = getattr(AssignWork, field, None)
            if col is not None:
                if field in ("started_at", "completed_at", "created_at") and value:
                    query = query.filter(cast(col, Date) == value)
                else:
                    query = query.filter(col == value)

    # --- Apply status filter (CSV support) ---
    status_filter = filters.get("status")
    if status_filter is not None:
        if isinstance(status_filter, str) and "," in status_filter:
            values = [v.strip().upper() for v in status_filter.split(",") if v.strip()]
            status_codes = []
            for v in values:
                try:
                    status_codes.append(int(v))
                except Exception:
                    code = STATUSES.get(v)
                    if code is not None:
                        status_codes.append(code)
            if status_codes:
                query = query.filter(AssignWork.status.in_(status_codes))
        else:
            try:
                status_code = int(status_filter)
                if status_code in STATUSES.values():
                    query = query.filter(AssignWork.status == status_code)
            except Exception:
                status_str = str(status_filter).upper()
                status_code = STATUSES.get(status_str)
                if status_code is not None:
                    query = query.filter(AssignWork.status == status_code)

    # --- Role-based access ---
    if user_role in ("ops", "admin", "hr"):
        pass
    elif user_role == "pm":
        reporting_employees = (
            employees_db.query(EmployeeJobDetail.employee_id)
            .filter(EmployeeJobDetail.reporting_manager == user_id)
            .all()
        )
        reporting_ids = [row.employee_id for row in reporting_employees]
        query = query.filter(AssignWork.employee_id.in_(reporting_ids))
    else:
        query = query.filter(AssignWork.employee_id == user_id)

    # Always order by latest assignment first
    query = query.order_by(AssignWork.created_at.desc())

    # Use the filtered query for counts
    filtered_query = query.with_entities(AssignWork.id)
    total_count = filtered_query.count()  # filtered, before grouping

    # --- Status counts (re-apply filters except status) ---
    # Remove any status filter from the original query for these counts
    base_status_query = attendance_db.query(AssignWork)
    # Re-apply all filters except status
    # ... Date range ...
    if from_date is not None and to_date is not None:
        base_status_query = base_status_query.filter(
            cast(AssignWork.created_at, Date) >= from_date
        )
        base_status_query = base_status_query.filter(
            cast(AssignWork.created_at, Date) <= to_date
        )
    if date is not None:
        base_status_query = base_status_query.filter(
            cast(AssignWork.created_at, Date) == date
        )
    base_status_query = csv_filter(
        base_status_query,
        AssignWork.employee_id,
        filters.get("employee_id"),
        func_lower=False,
    )
    base_status_query = csv_filter(
        base_status_query,
        AssignWork.assigned_by,
        filters.get("assigned_by"),
        func_lower=False,
    )
    # ... WorkSite join for project_id/site_id/po_id ...
    if project_id is not None or site_id is not None or po_id is not None:
        base_status_query = base_status_query.join(
            WorkSiteAlias, AssignWork.work_site_id == WorkSiteAlias.id
        )
        base_status_query = csv_filter(
            base_status_query, WorkSiteAlias.project_id, project_id, func_lower=False
        )
        base_status_query = csv_filter(
            base_status_query, WorkSiteAlias.site_id, site_id, func_lower=False
        )
        base_status_query = csv_filter(
            base_status_query, WorkSiteAlias.purchase_order_id, po_id, func_lower=False
        )
    # Visit number filter applied after records are built (see below)
    # ... type_id/activity_id subquery ...
    if type_id is not None or activity_id is not None:
        wsa_query = attendance_db.query(WorkSiteActivity.id)
        if type_id is not None:
            wsa_query = csv_filter(
                wsa_query, WorkSiteActivity.type_id, type_id, func_lower=False
            )
        if activity_id is not None:
            wsa_query = csv_filter(
                wsa_query, WorkSiteActivity.activity_id, activity_id, func_lower=False
            )
        work_site_activity_ids = [row[0] for row in wsa_query.all()]
        if work_site_activity_ids:
            base_status_query = base_status_query.filter(
                AssignWork.work_id.in_(work_site_activity_ids)
            )
        else:
            # No records for this filter, but still compute global counts below
            pass
    # ... all other filters except status ...
    for field, value in filters.items():
        if value is not None and field not in (
            "from_date",
            "to_date",
            "date",
            "status",
            "project_id",
            "site_id",
            "type_id",
            "activity_id",
            "employee_id",
            "assigned_by",
            "po_id",
        ):
            col = getattr(AssignWork, field, None)
            if col is not None:
                if field in ("started_at", "completed_at", "created_at") and value:
                    base_status_query = base_status_query.filter(
                        cast(col, Date) == value
                    )
                else:
                    base_status_query = base_status_query.filter(col == value)
    # ... role-based access ...
    if user_role in ("ops", "admin", "hr"):
        pass
    elif user_role == "pm":
        reporting_employees = (
            employees_db.query(EmployeeJobDetail.employee_id)
            .filter(EmployeeJobDetail.reporting_manager == user_id)
            .all()
        )
        reporting_ids = [row.employee_id for row in reporting_employees]
        base_status_query = base_status_query.filter(
            AssignWork.employee_id.in_(reporting_ids)
        )
    else:
        base_status_query = base_status_query.filter(AssignWork.employee_id == user_id)

    # Now, count by status
    pending_count = base_status_query.filter(
        AssignWork.status == STATUSES["OPEN"]
    ).count()
    in_progress_count = base_status_query.filter(
        AssignWork.status == STATUSES["WIP"]
    ).count()
    completed_count = base_status_query.filter(
        AssignWork.status == STATUSES["COMPLETED"]
    ).count()

    # --- Pagination logic with is_all ---
    # Fetch all filtered assignments for grouping/global counts
    if "all_records" not in locals():
        all_records = query.order_by(AssignWork.created_at.desc()).all()

    # --- Optimization: batch fetch all related objects ---
    work_site_activity_ids = set(rec.work_id for rec in all_records)
    work_site_ids = set(rec.work_site_id for rec in all_records)
    assign_by_ids = set(rec.assigned_by for rec in all_records)
    employee_ids = set(rec.employee_id for rec in all_records)

    # Prefetch WorkSiteActivities
    work_site_activities = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_site_activity_ids))
        .all()
    )
    work_site_activities_map = {wsa.id: wsa for wsa in work_site_activities}

    # Prefetch WorkSites
    work_sites = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(work_site_ids)).all()
    )
    work_sites_map = {ws.id: ws for ws in work_sites}

    # Prefetch Types and Activities
    type_ids = set(wsa.type_id for wsa in work_site_activities)
    activity_ids = set(wsa.activity_id for wsa in work_site_activities)
    types = projects_db.query(Type).filter(Type.id.in_(type_ids)).all()
    activities = projects_db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
    types_map = {t.id: t for t in types}
    activities_map = {a.id: a for a in activities}

    # Prefetch Projects, Sites, Circles
    project_ids = set(ws.project_id for ws in work_sites)
    site_ids = set(ws.site_id for ws in work_sites)
    circle_ids = set(ws.circle_id for ws in work_sites)
    projects = projects_db.query(Project).filter(Project.id.in_(project_ids)).all()
    sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    circles = projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    projects_map = {p.id: p for p in projects}
    sites_map = {s.id: s for s in sites}
    circles_map = {c.id: c for c in circles}

    # Prefetch Employees (assigned_by + employee_id)
    all_employee_ids = list(employee_ids | assign_by_ids)
    employees = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(all_employee_ids))
        .all()
    )
    employee_map = {emp.employee_id: emp for emp in employees}

    # --- Optimization: batch fetch PO objects ---
    po_ids = set(
        ws.purchase_order_id for ws in work_sites if ws and ws.purchase_order_id
    )
    po_objs = (
        projects_db.query(PurchaseOrder).filter(PurchaseOrder.id.in_(po_ids)).all()
    )
    po_map = {po.id: po for po in po_objs}

    # --- Optimization: batch fetch Attendance for all (employee_id, date) pairs ---
    from app.models.model import Attendance

    attendance_keys = set(
        (rec.employee_id, rec.created_at.date())
        for rec in all_records
        if rec.created_at
    )
    attendance_objs = (
        attendance_db.query(Attendance)
        .filter(
            Attendance.employee_id.in_(set(k[0] for k in attendance_keys)),
            func.date(Attendance.created_at).in_(set(k[1] for k in attendance_keys)),
        )
        .all()
    )
    attendance_map = {
        (att.employee_id, att.created_at.date()): att for att in attendance_objs
    }

    # --- Optimization: batch fetch WorkProgress for all (employee_id, work_site_id, date) ---
    workprogress_keys = set(
        (rec.employee_id, rec.work_site_id, rec.created_at.date())
        for rec in all_records
        if rec.created_at
    )
    workprogress_counts = defaultdict(int)
    if workprogress_keys:
        wp_query = (
            attendance_db.query(
                WorkProgress.employee_id,
                WorkProgress.work_site_id,
                func.date(WorkProgress.started_at).label("date"),
                func.count().label("cnt"),
            )
            .filter(
                WorkProgress.employee_id.in_(set(k[0] for k in workprogress_keys)),
                WorkProgress.work_site_id.in_(set(k[1] for k in workprogress_keys)),
                func.date(WorkProgress.started_at).in_(
                    set(k[2] for k in workprogress_keys)
                ),
            )
            .group_by(
                WorkProgress.employee_id,
                WorkProgress.work_site_id,
                func.date(WorkProgress.started_at),
            )
        )
        for row in wp_query:
            workprogress_counts[(row.employee_id, row.work_site_id, row.date)] = row.cnt

    # --- Column selection logic ---
    allowed_columns = {
        "id": "id",
        "employee": "employee",
        "project": "project",
        "site": "site",
        "type": "type",
        "circle": "circle",
        "status": "status",
        "assigned_by": "assigned_by",
        "progress": "progress",
        "created_at": "created_at",
        "updated_at": "updated_at",
        # add more if needed
    }
    columns_list = [
        "employee",
        "project",
        "site",
        "type",
        "status",
        "assigned_by",
        "progress",
        "created_at",
        "updated_at",
        "circle",
        "id",
    ]
    total_columns = len(columns_list)
    default_columns = ["employee", "project", "site", "type", "status"]

    # Parse columns from filters or argument
    columns_param = (
        filters.get("columns") if filters and "columns" in filters else columns
    )
    requested_columns = (
        [col.strip() for col in columns_param.split(",") if col.strip()]
        if columns_param
        else []
    )
    if requested_columns:
        if "id" not in requested_columns:
            requested_columns.insert(0, "id")
    else:
        requested_columns = []

    if requested_columns:
        user_requested = [col for col in requested_columns if col != "id"]
        invalid_columns = [col for col in user_requested if col not in allowed_columns]
        if invalid_columns:
            return ErrorResponse(
                code=400,
                message=f"Invalid columns requested: {', '.join(invalid_columns)}",
                success=False,
            )

    # Prepare status map for global response
    status_map = {str(v): k for k, v in STATUSES.items()}

    # --- Group by unique (employee_id, work_site_id) ---
    grouped = defaultdict(
        lambda: {
            "ids": [],
            "types": defaultdict(list),
            "employee": None,
            "po": None,
            "project": None,
            "site": None,
            "circle": None,
            "status": None,
            "assigned_by": None,
            "visit_no": 0,
            "created_at": None,
            "updated_at": None,
            "assignments": [],
        }
    )

    for rec in all_records:  # <-- use all_records for grouping, not paginated records
        wsa = work_site_activities_map.get(rec.work_id)
        ws = work_sites_map.get(rec.work_site_id)
        type_obj = types_map.get(wsa.type_id) if wsa else None
        site_obj = sites_map.get(ws.site_id) if ws else None
        project_obj = projects_map.get(ws.project_id) if ws else None
        circle_obj = circles_map.get(ws.circle_id) if ws else None
        assigned_by_emp = employee_map.get(rec.assigned_by)
        employee_obj = employee_map.get(rec.employee_id)

        # Fetch PO info
        po_obj = (
            po_map.get(ws.purchase_order_id) if ws and ws.purchase_order_id else None
        )
        po_number = getattr(po_obj, "po_number", "") if po_obj else ""

        # Fetch check-in/check-out from Attendance for this employee and date
        check_in = None
        check_out = None
        if rec.created_at and employee_obj:
            att = attendance_map.get((employee_obj.employee_id, rec.created_at.date()))
            if att:
                check_in = att.checkin_time
                check_out = att.checkout_time

        # Calculate visit_no: number of WorkProgress entries for this employee, site, and date
        visit_no = 0
        if ws and employee_obj and rec.created_at:
            visit_no = workprogress_counts.get(
                (employee_obj.employee_id, ws.id, rec.created_at.date()), 0
            )

        # Group by unique (employee_id, work_site_id)
        group_key = (
            rec.employee_id,
            rec.work_site_id,
        )
        group = grouped[group_key]
        group["ids"].append(rec.id)
        group["assignments"].append(rec)  # <-- collect all assignments for this group

        # Unique types per site
        if wsa and type_obj:
            group["types"][wsa.type_id].append(rec)

        # Only set these once per group (site)
        if not group["employee"]:
            group["employee"] = {
                "id": employee_obj.employee_id if employee_obj else None,
                "employee_code": employee_obj.employee_code if employee_obj else "",
                "name": employee_obj.short_name if employee_obj else "",
                "check_in": check_in,
                "check_out": check_out,
            }
        if not group["po"]:
            group["po"] = {
                "id": po_obj.id if po_obj else None,
                "po_number": po_number,
            }
        if not group["project"]:
            group["project"] = {
                "id": project_obj.id if project_obj else None,
                "client": project_obj.client_id if project_obj else "",
                "name": project_obj.name if project_obj else "",
            }
        if not group["site"]:
            group["site"] = {
                "id": site_obj.id if site_obj else None,
                "site_id": site_obj.site_id if site_obj else "",
                "name": site_obj.name if site_obj else "",
                "work_site_id": ws.id if ws else None,
            }
        if not group["circle"]:
            group["circle"] = {
                "id": circle_obj.id if circle_obj else None,
                "code": circle_obj.code if circle_obj else "",
                "name": circle_obj.name if circle_obj else "",
            }
        # For status, assigned_by, visit_no, created_at, updated_at, pick the latest (max created_at)
        if not group["status"] or (
            rec.created_at
            and (group["created_at"] is None or rec.created_at > group["created_at"])
        ):
            group["status"] = {
                "code": rec.status,
                "label": get_status_name(rec.status),
            }
            group["assigned_by"] = {
                "id": assigned_by_emp.employee_id if assigned_by_emp else None,
                "name": assigned_by_emp.short_name if assigned_by_emp else "",
            }
            group["visit_no"] = visit_no
            group["created_at"] = rec.created_at
            group["updated_at"] = rec.updated_at

    # --- Compose full grouped result (before pagination) ---
    full_result = []
    site_statuses = []
    unique_employee_site_pairs = set()
    for group_key, group in grouped.items():
        unique_employee_site_pairs.add(group_key)
        types_list = []
        type_id_to_assignments = group.get("types", {})
        work_id_to_type_id = {}
        for tid, assign_list in type_id_to_assignments.items():
            for a in assign_list:
                wsa = work_site_activities_map.get(a.work_id)
                if wsa:
                    work_id_to_type_id[a.work_id] = wsa.type_id
            type_status_code = calculate_type_status_from_assignments(
                assign_list, tid, work_id_to_type_id
            )
            type_obj = types_map.get(tid)
            types_list.append(
                {
                    "id": tid,
                    "name": type_obj.name if type_obj else "",
                    "status": {
                        "code": type_status_code,
                        "label": get_status_name(type_status_code),
                    },
                }
            )
        site_status_code = calculate_site_status_from_assignments(
            group["assignments"], types_map
        )

        record_data = {
            "id": group["ids"][0],
            "employee": group["employee"],
            "po": group["po"],
            "project": group["project"],
            "site": group["site"],
            "type": types_list,
            "circle": group["circle"],
            "status": group["status"],
            "assigned_by": group["assigned_by"],
            "visit_no": group["visit_no"],
            "created_at": group["created_at"],
            "updated_at": group["updated_at"],
        }
        full_result.append(record_data)
        site_statuses.append(site_status_code)

    # --- Apply visit_no numeric filter ---
    if visit_no_filter:
        from app.crud.work_done.filter_utils import parse_filter_json
        from app.utils.utils import apply_numeric_filters_to_records
        
        filter_params = parse_filter_json(visit_no_filter)
        if filter_params:
            full_result = apply_numeric_filters_to_records(
                full_result, "visit_no", filter_params
            )

    # --- Global counts (distinct employee-site pairs) using helper function ---
    open_count = 0
    in_progress_count = 0
    completed_count = 0

    employee_id_filter = filters.get("employee_id")

    for (emp_id, work_site_id), group in grouped.items():
        if employee_id_filter and str(emp_id) != str(employee_id_filter):
            continue  # Only count for the filtered employee

        # Fetch all assignments for this employee and site
        assignments = group["assignments"]
        work_ids = [a.work_id for a in assignments]
        work_site_activities = [
            work_site_activities_map[wid]
            for wid in work_ids
            if wid in work_site_activities_map
        ]
        work_id_to_type_id = {wsa.id: wsa.type_id for wsa in work_site_activities}
        site_status_code = calculate_site_status_from_assignments(
            assignments, work_id_to_type_id
        )

        if site_status_code == STATUSES["OPEN"]:
            open_count += 1
        elif site_status_code == STATUSES["WIP"]:
            in_progress_count += 1
        elif site_status_code == STATUSES["COMPLETED"]:
            completed_count += 1

    distinct_count = len(grouped)
    total_count = total_tasks = distinct_count

    total_records = len(full_result)
    total_pages = (total_records + page_size - 1) // page_size if page_size else 1

    # --- Pagination should be applied to grouped results ---
    if is_all:
        paginated_result = full_result
        page = 1
        page_size = len(full_result)
        total_pages = 1
    else:
        start = (page - 1) * page_size
        end = start + page_size
        paginated_result = full_result[start:end]

    return SuccessResponse(
        code=200,
        message="Work assignments fetched successfully",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,  # distinct (employee_id, work_site_id)
            "total_records": total_records,  # paginated
            "total_pages": total_pages,
            "total_tasks": total_tasks,  # distinct (employee_id, work_site_id)
            "open": open_count,  # distinct (employee_id, work_site_id) with OPEN status
            "in_progress": in_progress_count,  # distinct (employee_id, work_site_id) with WIP status
            "completed": completed_count,  # distinct (employee_id, work_site_id) with COMPLETED status
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "records": paginated_result,  # paginated
            "status_map": status_map,
        },
        success=True,
    )
