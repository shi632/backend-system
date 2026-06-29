from datetime import datetime

from sqlalchemy.orm import Session

from app.models.model import AssignWork, WorkProgress, WorkSiteActivity
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id

from .helpers import (
    STATUSES,
    calculate_site_status_from_assignments,
    calculate_type_status_from_assignments,
    get_status_name,
)


def start_work(
    *,
    payload,
    attendance_db: Session,
    employees_db: Session,
    project_db: Session,
    current_user,
    photo=None,  # Accept file
):
    work_site_id = getattr(payload, "work_site_id", None)
    if not work_site_id:
        return ErrorResponse(
            code=400,
            message="work_site_id is required.",
            success=False,
        )

    employee_id = current_user["employee_id"]

    # Get all assignments for this site/employee that are not completed or rejected
    works = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.work_site_id == work_site_id,
            AssignWork.employee_id == employee_id,
            AssignWork.status.in_(
                [STATUSES["ACCEPTED"], STATUSES["OPEN"], STATUSES["WIP"]]
            ),
        )
        .all()
    )
    if not works:
        return ErrorResponse(
            code=404,
            message="No active work assignments found for this work site and employee.",
            success=False,
        )

    # Insert WorkProgress records for each started assignment
    progress_ids = []
    photo_path = None
    if photo:
        import os
        from uuid import uuid4

        base_dir = os.path.dirname(os.path.abspath(__file__))
        photos_dir = os.path.join(
            base_dir,
            "..",
            "..",
            "static",
            "start_work_photos",
            str(employee_id),
            str(work_site_id),
        )
        os.makedirs(photos_dir, exist_ok=True)
        ext = (
            os.path.splitext(photo.filename)[1]
            if hasattr(photo, "filename")
            else ".jpg"
        )
        unique_name = f"{uuid4().hex}{ext}"
        photo_path = os.path.join(photos_dir, unique_name)
        with open(photo_path, "wb") as f:
            f.write(photo.file.read())
        backend_root = os.path.abspath(os.path.join(base_dir, ".."))
        rel_photo_path = os.path.relpath(photo_path, backend_root)

    now = datetime.utcnow()
    # Only update status and create progress for the selected (ACCEPTED) assignments
    for work in works:
        work.status = STATUSES["WIP"]
        work.started_at = now
        work.accepted_at = now
        work.rejected_at = None
        progress = WorkProgress(
            id=generate_random_digit_id(employees_db),
            work_id=work.id,
            work_site_id=work_site_id,
            employee_id=employee_id,
            started_at=now,
            start_latitude=getattr(payload, "latitude", None),
            start_longitude=getattr(payload, "longitude", None),
            status=STATUSES["WIP"],
            filepath=rel_photo_path if photo else None,
        )
        attendance_db.add(progress)
        attendance_db.flush()
        progress_ids.append(progress.id)

    attendance_db.commit()

    # Fetch related info from project_db
    from app.models.model import Circle, Project, Site, Type, WorkSite

    work_site_obj = (
        attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
    )
    site_obj = None
    project_obj = None
    circle_obj = None
    if work_site_obj:
        site_obj = (
            project_db.query(Site).filter(Site.id == work_site_obj.site_id).first()
        )
        project_obj = (
            project_db.query(Project)
            .filter(Project.id == work_site_obj.project_id)
            .first()
        )
        circle_obj = (
            project_db.query(Circle)
            .filter(Circle.id == work_site_obj.circle_id)
            .first()
        )

    # Prepare type/activity list for all assignments for this site/employee
    all_types = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.work_site_id == work_site_id,
            AssignWork.employee_id == employee_id,
        )
        .all()
    )

    # Fetch all related WorkSiteActivity records for these assignments
    work_ids = [aw.work_id for aw in all_types]
    work_site_activities = (
        attendance_db.query(
            WorkSiteActivity.id, WorkSiteActivity.type_id, WorkSiteActivity.activity_id
        )
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )

    work_id_to_type_id = {wsa.id: wsa.type_id for wsa in work_site_activities}
    type_id_to_assignments = {}
    for aw in all_types:
        type_id = work_id_to_type_id.get(aw.work_id)
        if type_id is not None:
            type_id_to_assignments.setdefault(type_id, []).append(aw)

    type_ids = list(type_id_to_assignments.keys())
    type_objs = project_db.query(Type).filter(Type.id.in_(type_ids)).all()
    type_id_to_name = {t.id: t.name for t in type_objs}

    type_list = []
    for type_id, assignments in type_id_to_assignments.items():
        type_status_code = calculate_type_status_from_assignments(
            assignments, type_id, work_id_to_type_id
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
                    assignments[0].created_at
                    if getattr(assignments[0], "created_at", None)
                    else None
                ),
            }
        )

    overall_status_code = calculate_site_status_from_assignments(
        all_types, work_id_to_type_id
    )

    response_data = {
        "id": getattr(site_obj, "id", None),
        "work_site_id": work_site_id,
        "site_id": getattr(site_obj, "site_id", None),
        "name": getattr(site_obj, "name", None),
        "project": (
            {
                "id": getattr(project_obj, "id", None),
                "name": getattr(project_obj, "name", None),
            }
            if project_obj
            else None
        ),
        "circle": (
            {
                "id": getattr(circle_obj, "id", None),
                "code": getattr(circle_obj, "code", None),
                "name": getattr(circle_obj, "name", None),
            }
            if circle_obj
            else None
        ),
        "status": {
            "code": overall_status_code,
            "label": get_status_name(overall_status_code),
        },
        "type": type_list,
    }

    return SuccessResponse(
        code=200,
        message="All work assignments for this site started successfully.",
        data=response_data,
        success=True,
    )


def end_work(
    *,
    payload,
    attendance_db: Session,
    employees_db: Session,
    project_db: Session,
    current_user,
):
    employee_id = current_user["employee_id"]
    work_site_id = getattr(payload, "work_site_id", None)
    latitude = getattr(payload, "latitude", None)
    longitude = getattr(payload, "longitude", None)
    types = getattr(payload, "types", [])
    items_used = getattr(payload, "items_used", None) or []

    if not work_site_id or not types:
        return ErrorResponse(
            code=400,
            message="work_site_id and types are required.",
            success=False,
        )

    from app.models.model import Type, WorkSiteActivity, WorkSite

    # ── Pre-validate inventory consumption (BEFORE we touch any state) ──
    # Resolve site_id + project_id from the work_site row so the consumption
    # helper can validate each item against the assigned project.
    consumption_site_id = None
    consumption_project_id = None
    if items_used:
        ws = (
            attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
        )
        if not ws:
            return ErrorResponse(
                code=404,
                message=f"Work site {work_site_id} not found.",
                success=False,
            )
        consumption_site_id = ws.site_id
        consumption_project_id = ws.project_id

        # ── Team-level material guard ─────────────────────────────────
        # For team assignments (work_assignments grouped by team_id), only
        # ONE member is allowed to submit material per work_site. If a
        # teammate has already recorded an OUT movement at this site,
        # reject this submission so the same material isn't double-counted.
        # The caller can re-send the end-work request without `items_used`.
        team_ids_for_this_site = [
            t
            for (t,) in attendance_db.query(AssignWork.team_id)
            .filter(
                AssignWork.work_site_id == work_site_id,
                AssignWork.employee_id == employee_id,
                AssignWork.team_id.isnot(None),
            )
            .distinct()
            .all()
            if t is not None
        ]
        if team_ids_for_this_site:
            teammate_emp_ids = {
                eid
                for (eid,) in attendance_db.query(AssignWork.employee_id)
                .filter(
                    AssignWork.work_site_id == work_site_id,
                    AssignWork.team_id.in_(team_ids_for_this_site),
                    AssignWork.employee_id != employee_id,
                )
                .distinct()
                .all()
            }
            if teammate_emp_ids:
                from app.crud.inventory.constants import ItemMovementType
                from app.models.model import Employee, InventoryItemMovement

                prior = (
                    project_db.query(InventoryItemMovement)
                    .filter(
                        InventoryItemMovement.site_id == ws.site_id,
                        InventoryItemMovement.movement_type
                        == ItemMovementType.OUT,
                        InventoryItemMovement.employee_id.in_(teammate_emp_ids),
                    )
                    .order_by(InventoryItemMovement.created_at.asc())
                    .first()
                )
                if prior is not None:
                    consumer = (
                        employees_db.query(Employee)
                        .filter(Employee.employee_id == prior.employee_id)
                        .first()
                    )
                    consumer_name = (
                        consumer.short_name
                        if consumer
                        else f"employee {prior.employee_id}"
                    )
                    return ErrorResponse(
                        code=400,
                        message=(
                            f"Material for this team's task at this site has "
                            f"already been submitted by {consumer_name}. Only "
                            f"one team member can submit material — re-send "
                            f"this request without the items field to end "
                            f"your work."
                        ),
                        success=False,
                    )

    ended_types_map = {}
    error_details = []
    not_found_type_names = []
    assignment_found = False  # Track if any assignment exists for any type

    datetime.utcnow().date()
    for entry in types:
        type_id = entry.type_id
        status = entry.status
        remarks = entry.remarks

        work_assignments = (
            attendance_db.query(AssignWork)
            .join(WorkSiteActivity, AssignWork.work_id == WorkSiteActivity.id)
            .filter(
                AssignWork.work_site_id == work_site_id,
                AssignWork.employee_id == employee_id,
                WorkSiteActivity.type_id == type_id,
            )
            .all()
        )

        if not work_assignments:
            type_obj = project_db.query(Type).filter(Type.id == type_id).first()
            not_found_type_names.append(type_obj.name if type_obj else str(type_id))
            error_details.append(
                {
                    "type_id": type_id,
                    "type_name": type_obj.name if type_obj else str(type_id),
                    "error": "Assignment not found",
                }
            )
            continue

        assignment_found = True
        found_progress = False
        for work in work_assignments:
            progress = (
                attendance_db.query(WorkProgress)
                .filter(
                    WorkProgress.work_id == work.id,
                    WorkProgress.work_site_id == work_site_id,
                    WorkProgress.employee_id == employee_id,
                    WorkProgress.status == STATUSES["WIP"],
                    WorkProgress.ended_at is None,
                    # Old restriction: only allow if started today
                    # WorkProgress.started_at >= datetime.combine(today, datetime.min.time()),
                    # WorkProgress.started_at <= datetime.combine(today, datetime.max.time()),
                )
                .first()
            )
            if not progress:
                # Create end-only progress when no start exists
                progress = WorkProgress(
                    id=generate_random_digit_id(employees_db),
                    work_id=work.id,
                    work_site_id=work_site_id,
                    employee_id=employee_id,
                    started_at=None,
                    start_latitude=None,
                    start_longitude=None,
                    status=status,  # use payload status
                )
                attendance_db.add(progress)
                attendance_db.flush()

            found_progress = True
            progress.ended_at = datetime.utcnow()
            progress.ended_latitude = latitude
            progress.ended_longitude = longitude
            progress.status = status
            progress.remarks = remarks

            if status == STATUSES["COMPLETED"]:
                work.status = STATUSES["COMPLETED"]
                work.completed_at = progress.ended_at

            attendance_db.flush()

            wsa = (
                attendance_db.query(WorkSiteActivity)
                .filter(WorkSiteActivity.id == work.work_id)
                .first()
            )
            type_obj = (
                project_db.query(Type).filter(Type.id == wsa.type_id).first()
                if wsa
                else None
            )

            if type_id not in ended_types_map:
                ended_types_map[type_id] = {
                    "id": wsa.type_id if wsa else None,
                    "name": type_obj.name if type_obj else "",
                    "status": {
                        "code": progress.status,
                        "label": get_status_name(progress.status),
                    },
                    "ended_at": progress.ended_at,
                    "ended_latitude": progress.ended_latitude,
                    "ended_longitude": progress.ended_longitude,
                    "remarks": progress.remarks,
                    "assigned_at": (
                        work.created_at
                        if getattr(work, "created_at", None)
                        else None
                    ),
                }
        if not found_progress and work_assignments:
            # Old restriction: block ending without a same-day start
            # type_obj = project_db.query(Type).filter(Type.id == type_id).first()
            # error_details.append({
            #     "type_id": type_id,
            #     "type_name": type_obj.name if type_obj else str(type_id),
            #     "error": "Work not started today or already ended"
            # })
            pass

    # ── Inventory consumption — validate + queue OUT movements ──
    # Runs BEFORE the attendance commit. If validation fails the helper
    # returns an ErrorResponse; we rollback attendance_db and surface it
    # so nothing about this end-work persists (atomic with the work side).
    if items_used:
        from app.crud.inventory.movement_logs.record_consumption import (
            record_item_consumption,
        )

        consumption_error = record_item_consumption(
            items_used=items_used,
            project_id=consumption_project_id,
            site_id=consumption_site_id,
            employee_id=employee_id,
            vendor_id=None,
            projects_db=project_db,
            employees_db=employees_db,
            current_user=current_user,
        )
        if consumption_error is not None:
            attendance_db.rollback()
            project_db.rollback()
            return consumption_error

    attendance_db.commit()
    if items_used:
        project_db.commit()

    # Fetch related info for response
    from app.models.model import Circle, Project, Site, Type, WorkSite

    work_site_obj = (
        attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
    )
    site_obj = None
    project_obj = None
    circle_obj = None
    if work_site_obj:
        site_obj = (
            project_db.query(Site).filter(Site.id == work_site_obj.site_id).first()
        )
        project_obj = (
            project_db.query(Project)
            .filter(Project.id == work_site_obj.project_id)
            .first()
        )
        circle_obj = (
            project_db.query(Circle)
            .filter(Circle.id == work_site_obj.circle_id)
            .first()
        )

    # Prepare all assignments for this site/employee for status calculation
    all_types = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.work_site_id == work_site_id,
            AssignWork.employee_id == employee_id,
        )
        .all()
    )

    # Fetch all related WorkSiteActivity records for these assignments
    work_ids = [aw.work_id for aw in all_types]
    work_site_activities = (
        attendance_db.query(
            WorkSiteActivity.id, WorkSiteActivity.type_id, WorkSiteActivity.activity_id
        )
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )

    work_id_to_type_id = {wsa.id: wsa.type_id for wsa in work_site_activities}
    type_id_to_assignments = {}
    for aw in all_types:
        type_id = work_id_to_type_id.get(aw.work_id)
        if type_id is not None:
            type_id_to_assignments.setdefault(type_id, []).append(aw)

    # Calculate overall status
    overall_status_code = calculate_site_status_from_assignments(
        all_types, work_id_to_type_id
    )

    # If no assignments found for any type, return 404
    if not assignment_found:
        return ErrorResponse(
            code=404,
            message=f"No work assignments found for the provided types: {', '.join(not_found_type_names)}",
            success=False,
        )

    # Prepare type list for response (only those ended in this call)
    type_list = []
    for type_id, type_info in ended_types_map.items():
        # Fill missing fields for response consistency
        type_list.append(
            {
                "id": type_info.get("id"),
                "name": type_info.get("name"),
                "ended_at": type_info.get("ended_at"),
                "ended_latitude": type_info.get("ended_latitude"),
                "ended_longitude": type_info.get("ended_longitude"),
                "status": type_info.get("status"),
                "assigned_at": type_info.get("assigned_at"),
            }
        )

    # If no progress ended for any type, but assignments exist, return 206 with error details
    # if not ended_types_map:
    #     response_data = {
    #         "id": getattr(site_obj, "id", None),
    #         "site_id": getattr(site_obj, "site_id", None),
    #         "work_site_id": work_site_id,
    #         "name": getattr(site_obj, "name", None),
    #         "project": {
    #             "id": getattr(project_obj, "id", None),
    #             "name": getattr(project_obj, "name", None)
    #         } if project_obj else None,
    #         "circle": {
    #             "id": getattr(circle_obj, "id", None),
    #             "code": getattr(circle_obj, "code", None),
    #             "name": getattr(circle_obj, "name", None)
    #         } if circle_obj else None,
    #         "status": {
    #             "code": overall_status_code,
    #             "label": get_status_name(overall_status_code)
    #         },
    #         "type": [],
    #         "errors": error_details,
    #     }
    #     return SuccessResponse(
    #         code=206,
    #         message="No work progress could be ended for the provided types. See errors for details.",
    #         data=response_data,
    #         success=True,
    #     )

    # Partial success
    if error_details:
        response_data = {
            "id": getattr(site_obj, "id", None),
            "site_id": getattr(site_obj, "site_id", None),
            "work_site_id": work_site_id,
            "name": getattr(site_obj, "name", None),
            "project": (
                {
                    "id": getattr(project_obj, "id", None),
                    "name": getattr(project_obj, "name", None),
                }
                if project_obj
                else None
            ),
            "circle": (
                {
                    "id": getattr(circle_obj, "id", None),
                    "code": getattr(circle_obj, "code", None),
                    "name": getattr(circle_obj, "name", None),
                }
                if circle_obj
                else None
            ),
            "status": {
                "code": overall_status_code,
                "label": get_status_name(overall_status_code),
            },
            "type": type_list,
            "errors": error_details,
        }
        return SuccessResponse(
            code=206,
            message="Work ended for available types. Some types could not be ended at this time.",
            data=response_data,
            success=True,
        )

    # All succeeded
    response_data = {
        "id": getattr(site_obj, "id", None),
        "site_id": getattr(site_obj, "site_id", None),
        "work_site_id": work_site_id,
        "name": getattr(site_obj, "name", None),
        "project": (
            {
                "id": getattr(project_obj, "id", None),
                "name": getattr(project_obj, "name", None),
            }
            if project_obj
            else None
        ),
        "circle": (
            {
                "id": getattr(circle_obj, "id", None),
                "code": getattr(circle_obj, "code", None),
                "name": getattr(circle_obj, "name", None),
            }
            if circle_obj
            else None
        ),
        "status": {
            "code": overall_status_code,
            "label": get_status_name(overall_status_code),
        },
        "type": type_list,
        "errors": [],
    }
    return SuccessResponse(
        code=200,
        message="Work end recorded successfully.",
        data=response_data,
        success=True,
    )


def accept_work(
    *,
    work_site_id: int,
    attendance_db: Session,
    project_db: Session,
    current_user,
):
    employee_id = current_user["employee_id"]

    # Get all assignments for this employee and work_site that are OPEN
    works = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.work_site_id == work_site_id,
            AssignWork.employee_id == employee_id,
            AssignWork.status == STATUSES["OPEN"],
        )
        .all()
    )
    if not works:
        return ErrorResponse(
            code=404, message="No open work assignments found for this site."
        )

    # Accept all open assignments
    now = datetime.utcnow()
    for work in works:
        work.status = STATUSES["ACCEPTED"]
        work.accepted_at = now
        work.rejected_at = None

    attendance_db.commit()

    # Import models and session for Project DB
    from app.models.model import Circle, Project, Site, WorkSite

    # Get WorkSite object
    work_site_obj = (
        attendance_db.query(WorkSite).filter(WorkSite.id == work_site_id).first()
    )
    site_obj = None
    project_obj = None
    circle_obj = None
    if work_site_obj:
        site_obj = (
            project_db.query(Site).filter(Site.id == work_site_obj.site_id).first()
        )
        project_obj = (
            project_db.query(Project)
            .filter(Project.id == work_site_obj.project_id)
            .first()
        )
        circle_obj = (
            project_db.query(Circle)
            .filter(Circle.id == work_site_obj.circle_id)
            .first()
        )

    # Prepare type/activity list for all assignments for this site/employee
    all_types = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.work_site_id == work_site_id,
            AssignWork.employee_id == employee_id,
        )
        .all()
    )

    # Fetch all related WorkSiteActivity records for these assignments
    work_ids = [aw.work_id for aw in all_types]
    work_site_activities = (
        attendance_db.query(
            # Only fetch needed fields for efficiency
            WorkSiteActivity.id,
            WorkSiteActivity.type_id,
            WorkSiteActivity.activity_id,
        )
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )

    # Map work_id to type_id
    work_id_to_type_id = {wsa.id: wsa.type_id for wsa in work_site_activities}
    type_id_to_assignments = {}
    for aw in all_types:
        type_id = work_id_to_type_id.get(aw.work_id)
        if type_id is not None:
            type_id_to_assignments.setdefault(type_id, []).append(aw)

    # Fetch type names from project_db
    type_ids = list(type_id_to_assignments.keys())

    from app.models.model import Type

    type_objs = project_db.query(Type).filter(Type.id.in_(type_ids)).all()
    type_id_to_name = {t.id: t.name for t in type_objs}

    type_list = []
    for type_id, assignments in type_id_to_assignments.items():
        type_status_code = calculate_type_status_from_assignments(
            assignments, type_id, work_id_to_type_id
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
                    assignments[0].created_at
                    if getattr(assignments[0], "created_at", None)
                    else None
                ),
            }
        )

    overall_status_code = calculate_site_status_from_assignments(
        all_types, work_id_to_type_id
    )

    response_data = {
        "id": work_site_id,
        "site_id": getattr(site_obj, "site_id", None),
        "work_site_id": work_site_id,
        "name": getattr(site_obj, "name", None),
        "project": (
            {
                "id": getattr(project_obj, "id", None),
                "name": getattr(project_obj, "name", None),
            }
            if project_obj
            else None
        ),
        "circle": (
            {
                "id": getattr(circle_obj, "id", None),
                "code": getattr(circle_obj, "code", None),
                "name": getattr(circle_obj, "name", None),
            }
            if circle_obj
            else None
        ),
        "status": {
            "code": overall_status_code,
            "label": get_status_name(overall_status_code),
        },
        "type": type_list,
    }

    return SuccessResponse(
        code=200,
        message="All open work assignments for this site accepted successfully.",
        data=response_data,
        success=True,
    )


def reject_work(
    *,
    work_id: int,
    attendance_db: Session,
    current_user,
):
    work = attendance_db.query(AssignWork).filter(AssignWork.id == work_id).first()
    if not work:
        return ErrorResponse(code=404, message="Work assignment not found.")

    if work.employee_id != current_user["employee_id"]:
        return ErrorResponse(code=403, message="You are not assigned to this work.")

    if work.accepted_at is not None:
        return ErrorResponse(
            code=400, message="You cannot reject work that has already been accepted."
        )

    # Only allow reject if status is OPEN and work not started
    if work.status != STATUSES["OPEN"]:
        return ErrorResponse(
            code=400, message="You can only reject work that is OPEN and not started."
        )

    work.rejected_at = datetime.utcnow()
    work.accepted_at = None
    work.status = STATUSES["REJECTED"]
    attendance_db.commit()
    return SuccessResponse(
        code=200,
        message="Task rejected successfully.",
        data={"work_id": work.id, "status": "REJECTED"},
        success=True,
    )
