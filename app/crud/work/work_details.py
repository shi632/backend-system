from datetime import date, datetime

from sqlalchemy import Date
from sqlalchemy.orm import Session

from app.crud.work.helpers import (
    calculate_site_status_from_assignments,
    calculate_type_status_from_assignments,
    compute_can_restart,
    get_started_today_sites,
    get_status_name,
)
from app.models.model import (
    AssignWork,
    Circle,
    Project,
    Site,
    Type,
    WorkProgress,
    WorkSite,
    WorkSiteActivity
)
from app.utils.response import ErrorResponse, SuccessResponse


def get_work_details_operation(
    *,
    date: str,
    attendance_db: Session,
    projects_db: Session,
    current_user: dict,
):
    employee_id = current_user["employee_id"]
    try:
        query_date = datetime.strptime(date, "%Y-%m-%d").date()
    except Exception:
        return ErrorResponse(code=400, message="Invalid date format. Use YYYY-MM-DD.")

    works = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.employee_id == employee_id,
            AssignWork.created_at >= datetime.combine(query_date, datetime.min.time()),
            AssignWork.created_at <= datetime.combine(query_date, datetime.max.time()),
        )
        .order_by(AssignWork.created_at.desc())
        .all()
    )
    if not works:
        return SuccessResponse(
            code=200,
            message="No work assignments found for this date.",
            data=[],
            success=True,
        )

    work_site_id_to_assignments = {}
    for w in works:
        work_site_id_to_assignments.setdefault(w.work_site_id, []).append(w)

    work_site_ids = list(work_site_id_to_assignments.keys())
    work_ids = [w.work_id for w in works]
    work_sites = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(work_site_ids)).all()
    )
    work_sites_map = {ws.id: ws for ws in work_sites}

    work_site_activities = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )
    work_site_activities_map = {wsa.id: wsa for wsa in work_site_activities}

    type_ids = [wsa.type_id for wsa in work_site_activities]
    types = projects_db.query(Type).filter(Type.id.in_(type_ids)).all()
    type_id_to_type = {t.id: t for t in types}

    project_ids = [ws.project_id for ws in work_sites]
    site_ids = [ws.site_id for ws in work_sites]
    circle_ids = [ws.circle_id for ws in work_sites]
    projects = projects_db.query(Project).filter(Project.id.in_(project_ids)).all()
    sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    circles = projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    projects_map = {p.id: p for p in projects}
    sites_map = {s.id: s for s in sites}
    circles_map = {c.id: c for c in circles}

    # Changed: Map work_site_id to AssignWork.id (not work_id)
    work_site_to_assign_work_ids = {}
    for w in works:
        work_site_to_assign_work_ids.setdefault(w.work_site_id, set()).add(w.id)
    
    started_today_sites = get_started_today_sites(
        attendance_db, employee_id, work_site_to_assign_work_ids
    )

    response = []
    for work_site_id, assignments in work_site_id_to_assignments.items():
        ws = work_sites_map.get(work_site_id)
        if not ws:
            continue
        site = sites_map.get(ws.site_id)
        project = projects_map.get(ws.project_id)
        circle = circles_map.get(ws.circle_id)

        type_id_to_assignments = {}
        work_id_to_type_id = {}
        for aw in assignments:
            wsa = work_site_activities_map.get(aw.work_id)
            if wsa:
                type_id = wsa.type_id
                type_id_to_assignments.setdefault(type_id, []).append(aw)
                work_id_to_type_id[aw.work_id] = type_id

        type_list = []
        for type_id, assign_list in type_id_to_assignments.items():
            type_obj = type_id_to_type.get(type_id)
            type_status_code = calculate_type_status_from_assignments(
                assign_list, type_id, work_id_to_type_id
            )
            type_list.append(
                {
                    "id": type_id,
                    "name": type_obj.name if type_obj else "",
                    "status": {
                        "code": type_status_code,
                        "label": get_status_name(type_status_code),
                    },
                }
            )

        overall_status_code = calculate_site_status_from_assignments(
            assignments, work_id_to_type_id
        )
        can_restart = compute_can_restart(
            work_site_id, overall_status_code, started_today_sites
        )

        response.append(
            {
                "id": ws.id,
                "site_id": getattr(site, "site_id", None),
                "work_site_id": ws.id,
                "name": getattr(site, "name", None),
                "project": (
                    {
                        "id": getattr(project, "id", None),
                        "name": getattr(project, "name", None),
                    }
                    if project
                    else None
                ),
                "circle": (
                    {
                        "id": getattr(circle, "id", None),
                        "code": getattr(circle, "code", None),
                        "name": getattr(circle, "name", None),
                    }
                    if circle
                    else None
                ),
                "status": {
                    "code": overall_status_code,
                    "label": get_status_name(overall_status_code),
                },
                "type": type_list,
                "can_restart": can_restart,
            }
        )

    return SuccessResponse(
        code=200,
        message="Work details fetched successfully.",
        data=response,
        success=True,
    )


def get_work_site_types_operation(
    *,
    work_site_id: int,
    attendance_db: Session,
    projects_db: Session,
    current_user,
):
    # Get WorkSite
    work_site = (
        attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
    )
    if not work_site:
        return ErrorResponse(code=404, message="Work site not found.")

    # Get Site, Project, Circle
    site = projects_db.query(Site).filter(Site.id == work_site.site_id).first()
    project = (
        projects_db.query(Project).filter(Project.id == work_site.project_id).first()
    )
    circle = projects_db.query(Circle).filter(Circle.id == work_site.circle_id).first()

    employee_id = current_user["employee_id"]
    # Get all assignments for this work_site
    assignments = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.work_site_id == work_site_id,
            AssignWork.employee_id == employee_id,
        )
        .all()
    )
    if not assignments:
        return ErrorResponse(
            code=404, message="No assignments found for this work site."
        )

    # Changed: Use AssignWork.id instead of work_id
    assign_work_ids = [a.id for a in assignments]
    work_ids = [a.work_id for a in assignments]
    
    work_activities = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )
    work_id_to_type_id = {wa.id: wa.type_id for wa in work_activities}

    # Group assignments by type_id
    type_id_to_assignments = {}
    for a in assignments:
        type_id = work_id_to_type_id.get(a.work_id)
        if type_id is not None:
            type_id_to_assignments.setdefault(type_id, []).append(a)

    # Get type names
    type_ids = list(type_id_to_assignments.keys())
    type_objs = projects_db.query(Type).filter(Type.id.in_(type_ids)).all()
    type_id_to_name = {t.id: t.name for t in type_objs}

    # Prepare type list
    type_list = []
    for type_id, assign_list in type_id_to_assignments.items():
        type_status_code = calculate_type_status_from_assignments(
            assign_list, type_id, work_id_to_type_id
        )
        # Get all AssignWork IDs for this type for the current user at this work_site
        assignwork_ids = [a.id for a in assign_list]
        # Find if user ended work today for this type (WorkProgress.work_id matches AssignWork.id)
        ended_today = bool(
            attendance_db.query(WorkProgress)
            .filter(
                WorkProgress.employee_id == employee_id,
                WorkProgress.work_id.in_(assignwork_ids),
                WorkProgress.ended_at is not None,
                WorkProgress.ended_at.cast(Date) == date.today(),
            )
            .first()
        )

        type_list.append(
            {
                "id": type_id,
                "name": type_id_to_name.get(type_id, ""),
                "status": {
                    "code": type_status_code,
                    "label": get_status_name(type_status_code),
                },
                "assigned_at": (
                    assign_list[0].created_at
                    if getattr(assign_list[0], "created_at", None)
                    else None
                ),
                "ended_today": ended_today,
            }
        )

    # Overall status
    overall_status_code = calculate_site_status_from_assignments(
        assignments, work_id_to_type_id
    )

    # Compute can_restart using same logic as get_work_details_operation
    # Changed: Map work_site_id to AssignWork.id
    work_site_to_assign_work_ids = {work_site_id: set(assign_work_ids)}
    started_today_sites = get_started_today_sites(
        attendance_db, employee_id, work_site_to_assign_work_ids
    )
    can_restart = compute_can_restart(
        work_site_id, overall_status_code, started_today_sites
    )

    response = {
        "id": work_site.id,
        "site_id": getattr(site, "site_id", None),
        "work_site_id": work_site_id,
        "name": getattr(site, "name", None),
        "project": (
            {"id": getattr(project, "id", None), "name": getattr(project, "name", None)}
            if project
            else None
        ),
        "circle": (
            {
                "id": getattr(circle, "id", None),
                "code": getattr(circle, "code", None),
                "name": getattr(circle, "name", None),
            }
            if circle
            else None
        ),
        "status": {
            "code": overall_status_code,
            "label": get_status_name(overall_status_code),
        },
        "type": type_list,
        "can_restart": can_restart,
    }

    return SuccessResponse(
        code=200,
        message="Work site types fetched successfully.",
        data=response,
        success=True,
    )
