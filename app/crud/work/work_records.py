from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session, aliased

from app.models.model import (
    Activity,
    AssignWork,
    Circle,
    Employee,
    EmployeeJobDetail,
    POType,
    POTypeActivity,
    Project,
    Site,
    Type,
    WorkProgress,
    WorkSite,
    WorkSiteActivity,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import search_filter

from .helpers import (
    STATUSES,
    calculate_site_status_from_assignments,
    calculate_type_status_from_assignments,
    compute_can_restart,
    get_started_today_sites,
    get_status_name,
)


def get_employee_work_records_by_date(
    attendance_db: Session,
    project_db: Session,
    employees_db: Session,
    employee_id: int,
    work_date: datetime.date,
):
    Manager = aliased(Employee)

    # Join Employee and EmployeeJobDetail (and reporting manager)
    employee_data = (
        employees_db.query(Employee, EmployeeJobDetail, Manager)
        .outerjoin(
            EmployeeJobDetail, Employee.employee_id == EmployeeJobDetail.employee_id
        )
        .outerjoin(Manager, EmployeeJobDetail.reporting_manager == Manager.employee_id)
        .filter(Employee.employee_id == employee_id)
        .first()
    )
    if not employee_data:
        return ErrorResponse(code=404, message="Employee not found")

    employee, job_detail, manager = employee_data

    # Prepare reporting manager info
    reporting_manager = None
    if manager:
        reporting_manager = {"id": manager.employee_id, "name": manager.short_name}

    # Query WorkProgress, WorkSite, and WorkSiteActivity from attendance DB
    work_progresses = (
        attendance_db.query(WorkProgress, WorkSite, WorkSiteActivity)
        .join(WorkSite, WorkProgress.work_site_id == WorkSite.id)
        .join(WorkSiteActivity, WorkSite.id == WorkSiteActivity.work_site_id)
        .filter(
            WorkProgress.employee_id == employee_id,
            func.date(WorkProgress.started_at) == work_date,
        )
        .all()
    )

    circle_code = ""
    if job_detail and getattr(job_detail, "circle_id", None):
        circle_obj = (
            project_db.query(Circle).filter(Circle.id == job_detail.circle_id).first()
        )
        if circle_obj:
            circle_code = circle_obj.code  # or use circle_obj.name if you want the name

    if not work_progresses:
        response = {
            "employee_id": employee.employee_id,
            "employee_name": employee.short_name,
            "phone": employee.phone,
            "circle": circle_code if circle_code else "",
            "designation": job_detail.designation if job_detail else "",
            "reported_to": reporting_manager,
            "site": [],
        }

        return SuccessResponse(
            code=200,
            message="No work records found for this employee on the given date.",
            data=response,
            success=True,
        )

    # Collect all IDs for batch queries
    site_ids = set()
    type_ids = set()
    activity_ids = set()
    project_ids = set()
    for _, work_site, work_site_activity in work_progresses:
        site_ids.add(work_site.site_id)
        type_ids.add(work_site_activity.type_id)
        activity_ids.add(work_site_activity.activity_id)
        project_ids.add(work_site.project_id)
    # Batch fetch Sites
    sites = {
        s.id: s for s in project_db.query(Site).filter(Site.id.in_(site_ids)).all()
    }
    # Batch fetch Types and Activities
    types = {
        t.id: t for t in project_db.query(Type).filter(Type.id.in_(type_ids)).all()
    }
    activities = {
        a.id: a
        for a in project_db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
    }
    # Batch fetch Projects
    projects = {
        p.id: p
        for p in project_db.query(Project).filter(Project.id.in_(project_ids)).all()
    }

    site_records = []
    for wp, work_site, work_site_activity in work_progresses:
        site = sites.get(work_site.site_id)
        project = projects.get(work_site.project_id)
        type_obj = types.get(work_site_activity.type_id) if work_site_activity else None
        activity = (
            activities.get(work_site_activity.activity_id)
            if work_site_activity
            else None
        )

        # Calculate total_working_hours from started_at and ended_at
        if wp.started_at and wp.ended_at:
            delta: timedelta = wp.ended_at - wp.started_at
            total_working_hours = round(delta.total_seconds() / 3600, 2)
        else:
            total_working_hours = 0

        site_records.append(
            {
                "work_site_id": wp.work_site_id,
                "started_at": wp.started_at,
                "ended_at": wp.ended_at,
                "status": get_status_name(wp.status),
                "remarks": wp.remarks,
                "total_working_hours": total_working_hours,
                "site_id": (
                    site.site_id
                    if site and hasattr(site, "site_id")
                    else (work_site.site_id if hasattr(work_site, "site_id") else "")
                ),
                "site_name": site.name if site and hasattr(site, "name") else "",
                "project_name": (
                    project.name if project and hasattr(project, "name") else ""
                ),
                "type": type_obj.name if type_obj else "",
                "activity": activity.name if activity else "",
            }
        )

    response = {
        "employee_id": employee.employee_id,
        "employee_name": employee.short_name,
        "phone": employee.phone,
        "circle": circle_code if circle_code else "",
        "designation": job_detail.designation if job_detail else "",
        "reported_to": reporting_manager,
        "site": site_records,
    }

    return SuccessResponse(
        code=200, message="Work records fetched successfully", data=response
    )


def get_work_by_id(
    *,
    work_id: int,
    attendance_db: Session,
    projects_db: Session,
    employees_db: Session,
    current_user,
):
    # Fetch work assignment record
    work_assignment = (
        attendance_db.query(AssignWork).filter(AssignWork.id == work_id).first()
    )
    if not work_assignment:
        return ErrorResponse(
            code=404, message="Work assignment not found", success=False
        )

    # Batch fetch related normalized objects
    wsa = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id == work_assignment.work_id)
        .first()
    )
    ws = (
        attendance_db.query(WorkSite)
        .filter(WorkSite.id == work_assignment.work_site_id)
        .first()
    )

    # --- Updated POType/POTypeActivity logic ---
    po_type_activity = None
    po_type = None
    type_obj = None
    activity_obj = None
    site_obj = None
    project_obj = None
    circle_obj = None
    if wsa and ws:
        po_type_activity = (
            projects_db.query(POTypeActivity)
            .filter(POTypeActivity.id == wsa.po_type_activity_id)
            .first()
        )
        if po_type_activity:
            po_type = (
                projects_db.query(POType)
                .filter(POType.id == po_type_activity.po_type_id)
                .first()
            )
            type_obj = (
                projects_db.query(Type).filter(Type.id == po_type.type_id).first()
                if po_type
                else None
            )
            activity_obj = (
                projects_db.query(Activity)
                .filter(Activity.id == po_type_activity.activity_id)
                .first()
            )
        site_obj = projects_db.query(Site).filter(Site.id == ws.site_id).first()
        project_obj = (
            projects_db.query(Project).filter(Project.id == ws.project_id).first()
        )
        circle_obj = projects_db.query(Circle).filter(Circle.id == ws.circle_id).first()

    # Batch fetch employees
    employee_ids = [work_assignment.employee_id, work_assignment.assigned_by]
    employees = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(employee_ids))
        .all()
    )
    employee_map = {emp.employee_id: emp for emp in employees}
    employee_obj = employee_map.get(work_assignment.employee_id)
    assigned_by_emp = employee_map.get(work_assignment.assigned_by)
    user_role = str(current_user.get("role", "")).lower()

    # Fetch all work progress records for this work_id
    work_progress_records = (
        attendance_db.query(WorkProgress)
        .filter(WorkProgress.work_id == work_id)
        .order_by(WorkProgress.started_at.asc())
        .all()
    )

    progress_list = [
        {
            "id": progress.id,
            "started_at": (
                progress.started_at
            ),
            "ended_at": progress.ended_at,
            "start_latitude": progress.start_latitude,
            "start_longitude": progress.start_longitude,
            "ended_latitude": progress.ended_latitude,
            "ended_longitude": progress.ended_longitude,
            "status": get_status_name(progress.status) if progress.status else "",
            "remarks": progress.remarks,
            "photo_path": progress.filepath,
        }
        for progress in work_progress_records
    ]
    if user_role == "employee":
        employee_info = None
    else:
        employee_info = {
            "id": employee_obj.employee_id if employee_obj else None,
            "name": employee_obj.short_name if employee_obj else "",
        }

    response = {
        "id": work_assignment.id,
        "employee": employee_info,
        "project": {
            "id": project_obj.id if project_obj else None,
            "client": project_obj.client_id if project_obj else "",
            "name": project_obj.name if project_obj else "",
        },
        "site": {
            "id": site_obj.id if site_obj else None,
            "name": site_obj.name if site_obj else "",
        },
        "type": (
            [
                {
                    "id": type_obj.id if type_obj else None,
                    "name": type_obj.name if type_obj else "",
                    "activity": (
                        [
                            {
                                "id": activity_obj.id if activity_obj else None,
                                "name": activity_obj.name if activity_obj else "",
                            }
                        ]
                        if activity_obj
                        else []
                    ),
                }
            ]
            if type_obj
            else []
        ),
        "circle": {
            "id": circle_obj.id if circle_obj else None,
            "name": circle_obj.name if circle_obj else None,
        },
        "status": get_status_name(work_assignment.status),
        "assigned_by": {
            "id": assigned_by_emp.employee_id if assigned_by_emp else None,
            "name": assigned_by_emp.short_name if assigned_by_emp else "",
        },
        "progress": progress_list,
        "created_at": (
            work_assignment.created_at
        ),
        "updated_at": (
            work_assignment.updated_at
        ),
    }

    return SuccessResponse(
        code=200,
        message="Work record fetched successfully",
        data=response,
        success=True,
    )


def _parse_status_filter(raw):
    """Parse a ``status`` query param into a set of numeric STATUS codes.

    Mirrors the parsing used by ``/work/all`` so the two endpoints accept
    the same vocabulary:

    * CSV or single value.
    * Each token is either an integer code (``3``) or a status name
      (``WIP``, case-insensitive). Unknown tokens are silently dropped
      so a typo doesn't crash the request.

    Returns an empty set when nothing valid was supplied, which the
    caller treats as "no filter".
    """
    if raw is None:
        return set()
    tokens = [t.strip() for t in str(raw).split(",") if t.strip()]
    codes: set[int] = set()
    valid_codes = set(STATUSES.values())
    for token in tokens:
        try:
            code = int(token)
            if code in valid_codes:
                codes.add(code)
            continue
        except ValueError:
            pass
        mapped = STATUSES.get(token.upper())
        if mapped is not None:
            codes.add(mapped)
    return codes


def get_assigned_work_sites_and_types(
    *,
    attendance_db: Session,
    projects_db: Session,
    current_user: dict,
    filters,
):
    """Fetch assigned work sites and their types for the current employee.

    ``filters`` is an :class:`AssignedWorkSitesFilters` instance and
    carries pagination plus two optional narrowers:

    * ``search`` -- case-insensitive partial match on site name /
      project name (resolved through ``projects_db`` then narrowed via
      the in-memory ``work_sites`` lookup -- no cross-DB join).
    * ``status`` -- CSV of status codes or names, applied to the
      *rolled-up* site status returned in the response.
    """
    # Get all assigned work assignments for the employee
    employee_id = current_user["employee_id"]
    assigned_works = (
        attendance_db.query(AssignWork)
        .filter(AssignWork.employee_id == employee_id)
        .order_by(AssignWork.created_at.desc())
        .all()
    )
    if not assigned_works:
        return ErrorResponse(
            code=404,
            message="No assigned work sites found.",
            success=False,
        )

    work_site_ids = {aw.work_site_id for aw in assigned_works}
    # work_ids are WorkSiteActivity IDs (AssignWork.work_id) - used for fetching activities
    work_ids = {aw.work_id for aw in assigned_works}

    # CORRECT: Map work_site_id to AssignWork.id for can_restart logic
    # These are the IDs that WorkProgress.work_id references
    work_site_to_assign_work_ids = {}
    for aw in assigned_works:
        work_site_to_assign_work_ids.setdefault(aw.work_site_id, set()).add(aw.id)  # aw.id is AssignWork.id

    # Pass AssignWork.id values to check if work was started today
    started_today_sites = get_started_today_sites(
        attendance_db, employee_id, work_site_to_assign_work_ids
    )

    work_sites = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(work_site_ids)).all()
    )
    work_sites_map = {ws.id: ws for ws in work_sites}

    # ── Search filter (site name / project name) ──
    # Resolve matching ids in projects_db first (same pattern as
    # /work/all), then narrow the in-memory work_sites list. We do this
    # BEFORE the activity/type fetches so the downstream IN-clauses stay
    # tight.
    search_term = getattr(filters, "search", None)
    if search_term and search_term.strip():
        matching_site_ids = {
            row.id
            for row in search_filter(
                projects_db.query(Site.id), search_term, Site.name
            ).all()
        }
        matching_project_ids = {
            row.id
            for row in search_filter(
                projects_db.query(Project.id), search_term, Project.name
            ).all()
        }
        if not matching_site_ids and not matching_project_ids:
            # Nothing matched -- short-circuit with an empty paginated
            # response (the success contract, not a 404).
            page = getattr(filters, "page", 1) or 1
            page_size = getattr(filters, "page_size", 30) or 30
            return SuccessResponse(
                code=200,
                message="Assigned work sites and types fetched successfully.",
                data={
                    "page": page,
                    "page_size": page_size,
                    "total_count": 0,
                    "total_records": 0,
                    "total_pages": 0,
                    "results": [],
                },
                success=True,
            )

        work_sites = [
            ws
            for ws in work_sites
            if ws.site_id in matching_site_ids
            or ws.project_id in matching_project_ids
        ]
        work_sites_map = {ws.id: ws for ws in work_sites}
        # Reduce assignments + work_ids so we don't fetch activities for
        # sites we just filtered out.
        kept_work_site_ids = set(work_sites_map.keys())
        assigned_works = [
            aw for aw in assigned_works if aw.work_site_id in kept_work_site_ids
        ]
        work_ids = {aw.work_id for aw in assigned_works}

    # Fixed: Query by work_ids (WorkSiteActivity IDs), not AssignWork IDs
    work_site_activities = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )
    work_site_activities_map = {wsa.id: wsa for wsa in work_site_activities}

    # Directly collect type_ids and activity_ids from WorkSiteActivity
    type_ids = [wsa.type_id for wsa in work_site_activities]
    activity_ids = [wsa.activity_id for wsa in work_site_activities]
    types = projects_db.query(Type).filter(Type.id.in_(type_ids)).all()
    types_map = {t.id: t for t in types}
    activities = projects_db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
    activities_map = {a.id: a for a in activities}

    site_ids = [ws.site_id for ws in work_sites]
    sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    sites_map = {s.id: s for s in sites}

    # Batch fetch project and circle details for sites
    project_ids = [ws.project_id for ws in work_sites]
    circle_ids = [ws.circle_id for ws in work_sites]
    projects = projects_db.query(Project).filter(Project.id.in_(project_ids)).all()
    circles = projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    projects_map = {p.id: p for p in projects}
    circles_map = {c.id: c for c in circles}

    site_type_map = {}

    # site_types_activities structure: {site_id: {type_id: {"type_obj": ..., "activities": [..]}, "work_site_id": ...}}
    site_types_activities = {}

    # Build mapping for type status calculation
    work_id_to_type_id = {}

    for aw in assigned_works:
        ws = work_sites_map.get(aw.work_site_id)
        if not ws:
            continue
        site_obj = sites_map.get(ws.site_id)
        if not site_obj:
            continue
        wsa = work_site_activities_map.get(aw.work_id)
        if not wsa:
            continue
        type_obj = types_map.get(wsa.type_id) if wsa.type_id else None
        activity_obj = activities_map.get(wsa.activity_id) if wsa.activity_id else None
        if not type_obj or not activity_obj:
            continue

        status_code = aw.status  # Use assignment status for aggregation
        get_status_name(status_code) if status_code is not None else ""

        # Get project and circle details
        project = projects_map.get(ws.project_id)
        circle = circles_map.get(ws.circle_id)

        # Build mapping for helpers
        work_id_to_type_id[aw.work_id] = wsa.type_id

        # Initialize site in map if not present
        if site_obj.id not in site_types_activities:
            site_types_activities[site_obj.id] = {
                "site_obj": site_obj,
                "project": project,
                "circle": circle,
                "types": {},
                "work_site_id": aw.work_site_id,
            }
        # Initialize type in site if not present
        if type_obj.id not in site_types_activities[site_obj.id]["types"]:
            site_types_activities[site_obj.id]["types"][type_obj.id] = {
                "type_obj": type_obj,
                "assignments": [],
            }
        # Add assignment to type
        site_types_activities[site_obj.id]["types"][type_obj.id]["assignments"].append(
            aw
        )

    site_type_map = {}

    for site_id, site_data in site_types_activities.items():
        site_obj = site_data["site_obj"]
        project = site_data["project"]
        circle = site_data["circle"]
        type_list = []
        work_site_id = site_data.get("work_site_id")
        type_assignments = site_data["types"]

        # Calculate type status using helper
        for type_id, type_data in type_assignments.items():
            assignments = type_data["assignments"]
            type_status_code = calculate_type_status_from_assignments(
                assignments, type_id, work_id_to_type_id
            )
            type_list.append(
                {
                    "id": type_id,
                    "name": type_data["type_obj"].name,
                    "status": {
                        "code": type_status_code,
                        "label": get_status_name(type_status_code),
                    },
                }
            )

        # Calculate site status using helper
        all_assignments = []
        for type_data in type_assignments.values():
            all_assignments.extend(type_data["assignments"])
        site_status_code = calculate_site_status_from_assignments(
            all_assignments, work_id_to_type_id
        )
        can_restart = compute_can_restart(
            work_site_id, site_status_code, started_today_sites
        )

        site_type_map[site_obj.id] = {
            "site": {
                "id": site_obj.id,
                "site_id": site_obj.site_id,
                "work_site_id": work_site_id,
                "name": site_obj.name,
                "project": {
                    "id": project.id if project else None,
                    "name": project.name if project else "",
                },
                "circle": {
                    "id": circle.id if circle else None,
                    "code": circle.code if circle else "",
                    "name": circle.name if circle else "",
                },
                "status": {
                    "code": site_status_code,
                    "label": get_status_name(site_status_code),
                },
                "type": type_list,
                "can_restart": can_restart,
            }
        }

    data = [v["site"] for v in site_type_map.values()]

    # ── Status filter (rolled-up site status) ──
    # Applied AFTER rollup so users filter on the same status chip they
    # see in the response, not the raw per-assignment status.
    status_codes = _parse_status_filter(getattr(filters, "status", None))
    if status_codes:
        data = [row for row in data if row["status"]["code"] in status_codes]

    total_count = len(data)
    page = getattr(filters, "page", 1) or 1
    page_size = getattr(filters, "page_size", 30) or 30
    total_pages = (total_count + page_size - 1) // page_size if page_size else 1

    # Pagination logic
    start = (page - 1) * page_size
    end = start + page_size
    paginated_data = data[start:end]

    response = {
        "page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_records": len(paginated_data),
        "total_pages": total_pages,
        "results": paginated_data,
    }

    return SuccessResponse(
        code=200,
        message="Assigned work sites and types fetched successfully.",
        data=response,
        success=True,
    )
