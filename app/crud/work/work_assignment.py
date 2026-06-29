from datetime import datetime
from typing import List  # Add this import for List type hint

from sqlalchemy.orm import Session

from app.models.model import (
    Activity,
    AssignWork,
    Circle,
    Client,
    Employee,
    Project,
    ProjectCircle,
    ProjectSite,
    PurchaseOrder,
    Site,
    Type,
    WorkSite,
    WorkSiteActivity,
)
from app.schemas.work import (
    ActivityResponse,
    AssignWorkRequest,
    CircleResponse,
    ClientResponse,
    EmployeeResponse,
    ProjectResponse,
    SiteResponse,
    TypeResponse,
)
from app.utils.firebase import notify_employee
from app.utils.response import AddedByResponse, ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id

from .helpers import STATUSES, generate_team_id, get_status_name


def create_result(
    po=None, client=None, project=None, circle=None, message="", details=None, **kwargs
):
    """Helper function to create standardized result dict."""
    return {
        "po": po,
        "client": client,
        "project": project,
        "circle": circle,
        "message": message,
        "details": details,
        **kwargs,  # For additional keys like employee_id, etc.
    }


def assign_work(
    *,
    payload: List[AssignWorkRequest],  # Changed to list of AssignWorkRequest
    employees_db: Session,
    projects_db: Session,
    attendance_db: Session,
    current_user,
    default_status=None,
):
    # Collect all unique IDs across all requests for batch fetches
    all_employee_ids = []
    all_site_ids = set()
    all_type_ids = set()
    all_activity_ids = set()
    for req in payload:
        for emp_block in req.employee:
            all_employee_ids.extend(emp_block.employee_ids)
        all_site_ids.update(
            site.id for emp_block in req.employee for site in emp_block.site
        )
        all_type_ids.update(
            type.id for emp_block in req.employee for type in emp_block.type
        )
        all_activity_ids.update(
            act.id
            for emp_block in req.employee
            for type in emp_block.type
            for act in type.activity
        )
    employee_ids = list(set(all_employee_ids))  # Unique employee IDs
    site_ids = all_site_ids
    type_ids = all_type_ids
    activity_ids = all_activity_ids

    # Batch fetch all required objects (shared across requests)
    employees_map = {
        e.employee_id: e
        for e in employees_db.query(Employee)
        .filter(Employee.employee_id.in_(employee_ids), Employee.is_active == 1)
        .all()
    }
    sites_map = {
        s.id: s
        for s in projects_db.query(Site)
        .filter(Site.id.in_(site_ids), Site.is_active == 1)
        .all()
    }
    types_map = {
        t.id: t
        for t in projects_db.query(Type)
        .filter(Type.id.in_(type_ids), Type.is_active == 1)
        .all()
    }
    activities_map = {
        a.id: a
        for a in projects_db.query(Activity)
        .filter(Activity.id.in_(activity_ids), Activity.is_active == 1)
        .all()
    }

    results = []
    success_count = 0
    error_count = 0

    # Loop over each request in the payload
    for req in payload:
        # Validate client, project, circle for this request
        client = (
            projects_db.query(Client)
            .filter(Client.id == req.client_id, Client.is_active == 1)
            .first()
        )
        if not client:
            results.append(
                create_result(
                    po={"id": req.po_id, "po_number": ""},
                    message="Client with the given ID does not exist.",
                    details=None,
                )
            )
            error_count += 1
            continue
        project = (
            projects_db.query(Project)
            .filter(Project.id == req.project_id, Project.is_active == 1)
            .first()
        )
        if not project:
            results.append(
                create_result(
                    po={"id": req.po_id, "po_number": ""},
                    message="Project with the given ID does not exist.",
                    details=None,
                )
            )
            error_count += 1
            continue
        circle = (
            projects_db.query(Circle)
            .filter(Circle.id == req.circle_id, Circle.is_active == 1)
            .first()
        )
        if not circle:
            results.append(
                create_result(
                    po={"id": req.po_id, "po_number": ""},
                    message="Circle with the given ID does not exist.",
                    details=None,
                )
            )
            error_count += 1
            continue

        # Validate PO exists for project and client.
        # First check if a row exists by id+project (regardless of kind) so we
        # can give a precise error when the user picked a vendor PO by mistake
        # or sent a wrong client_id.
        po_row = (
            projects_db.query(PurchaseOrder)
            .filter(
                PurchaseOrder.id == req.po_id,
                PurchaseOrder.project_id == req.project_id,
            )
            .first()
        )
        if po_row and po_row.is_active != 1:
            results.append(
                create_result(
                    po={"id": req.po_id, "po_number": po_row.po_number},
                    message="This PO has been deactivated and cannot accept new assignments.",
                    details=None,
                )
            )
            error_count += 1
            continue
        if po_row and po_row.client_id is None and po_row.vendor_id is not None:
            results.append(
                create_result(
                    po={"id": req.po_id, "po_number": po_row.po_number},
                    message=(
                        "This is a vendor PO. Employees can only be assigned "
                        "against client POs. Pick a client PO and retry."
                    ),
                    details=None,
                )
            )
            error_count += 1
            continue
        if po_row and po_row.client_id is not None and po_row.client_id != req.client_id:
            results.append(
                create_result(
                    po={"id": req.po_id, "po_number": po_row.po_number},
                    message=(
                        f"PO belongs to client {po_row.client_id} but you sent "
                        f"client_id {req.client_id}. Use the client returned by "
                        f"/po/rec for this PO."
                    ),
                    details={
                        "po_client_id": po_row.client_id,
                        "sent_client_id": req.client_id,
                    },
                )
            )
            error_count += 1
            continue

        po = (
            projects_db.query(PurchaseOrder)
            .filter(
                PurchaseOrder.id == req.po_id,
                PurchaseOrder.project_id == req.project_id,
                PurchaseOrder.client_id == req.client_id,
                PurchaseOrder.is_active == 1,
            )
            .first()
        )
        if not po:
            results.append(
                create_result(
                    po={"id": req.po_id, "po_number": ""},
                    message=(
                        f"PO {req.po_id} not found under project "
                        f"{req.project_id} for client {req.client_id}."
                    ),
                    details=None,
                )
            )
            error_count += 1
            continue

        # Validate PO quantity (max number of unique sites that can be assigned under this PO).
        # quantity == number of sites allowed. Existing unique sites already assigned
        # under this PO + new unique sites in this request must not exceed po.quantity.
        if po.quantity is not None:
            existing_po_site_ids = {
                row.site_id
                for row in attendance_db.query(WorkSite.site_id)
                .filter(WorkSite.purchase_order_id == req.po_id)
                .all()
            }
            requested_site_ids = {
                site.id for emp_block in req.employee for site in emp_block.site
            }
            combined_site_ids = existing_po_site_ids | requested_site_ids
            if len(combined_site_ids) > po.quantity:
                new_site_ids = requested_site_ids - existing_po_site_ids
                results.append(
                    create_result(
                        po={"id": req.po_id, "po_number": po.po_number},
                        client=ClientResponse(id=po.client_id, name=client.company_name),
                        project=ProjectResponse(id=po.project_id, name=project.name),
                        circle=CircleResponse(id=req.circle_id, name=circle.name),
                        message=(
                            f"PO {po.po_number} allows assignment on {po.quantity} "
                            f"unique site(s). Already assigned: {len(existing_po_site_ids)}, "
                            f"new sites in request: {len(new_site_ids)}, "
                            f"which exceeds the allowed quantity."
                        ),
                        details={
                            "po_quantity": po.quantity,
                            "existing_site_count": len(existing_po_site_ids),
                            "existing_site_ids": list(existing_po_site_ids),
                            "new_site_ids": list(new_site_ids),
                        },
                    )
                )
                error_count += 1
                continue

        # Preload associations for validation (per request, but shared maps)
        project_circle_ids = set(
            row.circle_id
            for row in projects_db.query(ProjectCircle)
            .filter(
                ProjectCircle.project_id == req.project_id, ProjectCircle.is_active == 1
            )
            .all()
        )
        project_site_ids = set(
            row.site_id
            for row in projects_db.query(ProjectSite)
            .filter(
                ProjectSite.project_id == req.project_id, ProjectSite.is_active == 1
            )
            .all()
        )

        # Validate circle association
        if req.circle_id not in project_circle_ids:
            results.append(
                create_result(
                    po={"id": req.po_id, "po_number": po.po_number},
                    client=ClientResponse(id=po.client_id, name=client.company_name),
                    project=ProjectResponse(id=po.project_id, name=project.name),
                    circle=CircleResponse(id=req.circle_id, name=circle.name),
                    message=f"Circle {req.circle_id} is not associated with the project.",
                    details=None,
                )
            )
            error_count += 1
            continue

        # Validate site association
        for emp_block in req.employee:
            if not any(eid in employees_map for eid in emp_block.employee_ids):
                continue
            for site in emp_block.site:
                site_db = sites_map.get(site.id)
                if not site_db:
                    continue
                if site.id not in project_site_ids:
                    results.append(
                        create_result(
                            po={"id": req.po_id, "po_number": po.po_number},
                            client=ClientResponse(
                                id=po.client_id, name=client.company_name
                            ),
                            project=ProjectResponse(
                                id=po.project_id, name=project.name
                            ),
                            circle=CircleResponse(id=req.circle_id, name=circle.name),
                            message=f"Site {site.id} is not associated with the project.",
                            details=None,
                        )
                    )
                    error_count += 1
                    continue

        # Validate type and activity
        for emp_block in req.employee:
            if not any(eid in employees_map for eid in emp_block.employee_ids):
                continue
            for type in emp_block.type:
                type_db = types_map.get(type.id)
                if not type_db:
                    continue
                for activity in type.activity:
                    activity_db = activities_map.get(activity.id)
                    if not activity_db:
                        continue

        # Preload existing WorkSites for this PO
        existing_work_sites = {
            (ws.purchase_order_id, ws.site_id): ws
            for ws in attendance_db.query(WorkSite)
            .filter(
                WorkSite.purchase_order_id == req.po_id, WorkSite.site_id.in_(site_ids)
            )
            .all()
        }

        # Preload existing WorkSiteActivities for this PO
        existing_work_site_activities = {
            (wsa.work_site_id, wsa.type_id, wsa.activity_id): wsa
            for wsa in attendance_db.query(WorkSiteActivity)
            .filter(
                WorkSiteActivity.work_site_id.in_(
                    [ws.id for ws in existing_work_sites.values()]
                ),
            )
            .all()
        }

        # Preload existing AssignWork for this PO
        existing_assign_work = {
            (aw.employee_id, aw.work_id, aw.work_site_id): aw
            for aw in attendance_db.query(AssignWork)
            .filter(
                AssignWork.employee_id.in_(employee_ids),
                AssignWork.work_site_id.in_(
                    [ws.id for ws in existing_work_sites.values()]
                ),
            )
            .all()
        }

        # Preload all ACTIVE AssignWork for this PO's worksite-activities (any employee).
        # An assignment is "active" if it has not been freed via cancel or reassign.
        # While an active assignment exists for a (work_site_id, type_id, activity_id),
        # it cannot be assigned to a different employee until the existing assignee's
        # task is cancelled or reassigned.
        FREED_STATUSES = (STATUSES["CANCELLED"], STATUSES["REASSIGNED"])
        active_assignments_by_activity = {}
        # Site-level ownership map: work_site_id -> set of employee_ids who
        # currently hold an active assignment at that site. Enforces the rule
        # that a site (under a PO) is exclusive to a single employee — work_done
        # for a site must not be double-counted across employees.
        active_employees_by_site = {}
        if existing_work_site_activities:
            active_rows = (
                attendance_db.query(AssignWork, WorkSiteActivity)
                .join(
                    WorkSiteActivity, AssignWork.work_id == WorkSiteActivity.id
                )
                .filter(
                    AssignWork.work_site_id.in_(
                        [ws.id for ws in existing_work_sites.values()]
                    ),
                    ~AssignWork.status.in_(FREED_STATUSES),
                )
                .all()
            )
            for aw_row, wsa_row in active_rows:
                key = (
                    aw_row.work_site_id,
                    wsa_row.type_id,
                    wsa_row.activity_id,
                )
                active_assignments_by_activity.setdefault(key, []).append(aw_row)
                active_employees_by_site.setdefault(
                    aw_row.work_site_id, set()
                ).add(aw_row.employee_id)

        # Expand each EmployeeInput block into per-member units that share
        # a server-generated team_id when the block represents a team
        # (id supplied as a list of >=2 employee IDs). Individual blocks
        # produce a single unit with team_id=None.
        expanded_units = []
        for emp_block in req.employee:
            team_id = (
                generate_team_id()
                if emp_block.is_team
                else None
            )
            block_emp_ids = frozenset(emp_block.employee_ids)
            for emp_id in emp_block.employee_ids:
                expanded_units.append(
                    (emp_id, emp_block, team_id, block_emp_ids)
                )

        # Process assignments for this request
        for emp_id, emp_block, team_id, block_emp_ids in expanded_units:
            employee = employees_map.get(emp_id)
            if not employee:
                results.append(
                    create_result(
                        po={"id": req.po_id, "po_number": po.po_number},
                        client=ClientResponse(
                            id=po.client_id, name=client.company_name
                        ),
                        project=ProjectResponse(id=po.project_id, name=project.name),
                        circle=CircleResponse(id=req.circle_id, name=circle.name),
                        message=f"Employee with ID {emp_id} does not exist.",
                        details=None,
                        employee_id=emp_id,
                    )
                )
                error_count += 1
                continue

            for site in emp_block.site:
                site_db = sites_map.get(site.id)
                if not site_db:
                    results.append(
                        create_result(
                            po={"id": req.po_id, "po_number": po.po_number},
                            client=ClientResponse(
                                id=po.client_id, name=client.company_name
                            ),
                            project=ProjectResponse(
                                id=po.project_id, name=project.name
                            ),
                            circle=CircleResponse(id=req.circle_id, name=circle.name),
                            message=f"Site with ID {site.id} does not exist.",
                            details=None,
                            employee_id=emp_id,
                            site_id=site.id,
                        )
                    )
                    error_count += 1
                    continue

                # Ensure unique WorkSite for PO and Site
                work_site = existing_work_sites.get((req.po_id, site.id))
                if not work_site:
                    work_site_id = generate_random_digit_id(employees_db)
                    work_site = WorkSite(
                        id=work_site_id,
                        purchase_order_id=req.po_id,
                        project_id=req.project_id,
                        circle_id=req.circle_id,
                        site_id=site.id,
                        status=1,
                    )
                    attendance_db.add(work_site)
                    attendance_db.flush()
                    existing_work_sites[(req.po_id, site.id)] = work_site
                else:
                    work_site_id = work_site.id

                # Enforce site-exclusivity per PO: a site may have at most one
                # active assignee at a time. Members of the SAME team
                # (team_id) are treated as a single assignee group and may
                # share a site. If any other employee outside the current
                # team currently holds an active (non-cancelled /
                # non-reassigned) assignment at this work_site, block the
                # new assignment to avoid double-counting work_done at the
                # same site.
                site_active_employees = active_employees_by_site.get(
                    work_site_id, set()
                )
                exclude_ids = block_emp_ids if team_id is not None else {emp_id}
                other_active_employees = site_active_employees - exclude_ids
                if other_active_employees:
                    blocking_emp_id = next(iter(other_active_employees))
                    blocking_emp = employees_db.query(Employee).filter(
                        Employee.employee_id == blocking_emp_id
                    ).first()
                    blocking_emp_name = (
                        blocking_emp.short_name
                        if blocking_emp
                        else f"employee {blocking_emp_id}"
                    )
                    results.append(
                        create_result(
                            po={"id": req.po_id, "po_number": po.po_number},
                            client=ClientResponse(
                                id=po.client_id, name=client.company_name
                            ),
                            project=ProjectResponse(
                                id=po.project_id, name=project.name
                            ),
                            circle=CircleResponse(id=req.circle_id, name=circle.name),
                            message=(
                                f"Cannot assign site {site_db.name} to "
                                f"{employee.short_name}: it is already assigned to "
                                f"{blocking_emp_name}. A site can have only one "
                                f"active assignee at a time. Cancel or reassign "
                                f"the existing assignment(s) first."
                            ),
                            details={
                                "work_site_id": work_site_id,
                                "current_assignee_ids": list(other_active_employees),
                                "current_assignee_id": blocking_emp_id,
                                "current_assignee_name": blocking_emp_name,
                            },
                            employee_id=emp_id,
                            site_id=site.id,
                        )
                    )
                    error_count += 1
                    continue

                for type in emp_block.type:
                    type_db = types_map.get(type.id)
                    if not type_db:
                        results.append(
                            create_result(
                                po={"id": req.po_id, "po_number": po.po_number},
                                client=ClientResponse(
                                    id=po.client_id, name=client.company_name
                                ),
                                project=ProjectResponse(
                                    id=po.project_id, name=project.name
                                ),
                                circle=CircleResponse(
                                    id=req.circle_id, name=circle.name
                                ),
                                message=f"Type with ID {type.id} does not exists .",
                                details=None,
                                employee_id=emp_id,
                                type_id=type.id,
                            )
                        )
                        error_count += 1
                        continue

                    for activity in type.activity:
                        activity_db = activities_map.get(activity.id)
                        if not activity_db:
                            results.append(
                                create_result(
                                    po={"id": req.po_id, "po_number": po.po_number},
                                    client=ClientResponse(
                                        id=po.client_id, name=client.company_name
                                    ),
                                    project=ProjectResponse(
                                        id=po.project_id, name=project.name
                                    ),
                                    circle=CircleResponse(
                                        id=req.circle_id, name=circle.name
                                    ),
                                    message=f"Activity with ID {activity.id} does not exist.",
                                    details=None,
                                    employee_id=emp_id,
                                    activity_id=activity.id,
                                )
                            )
                            error_count += 1
                            continue

                        # Ensure unique WorkSiteActivity for WorkSite, Type, Activity
                        work_site_activity = existing_work_site_activities.get(
                            (work_site_id, type.id, activity.id)
                        )
                        if not work_site_activity:
                            work_site_activity_id = generate_random_digit_id(
                                employees_db
                            )
                            work_site_activity = WorkSiteActivity(
                                id=work_site_activity_id,
                                work_site_id=work_site_id,
                                type_id=type.id,
                                activity_id=activity.id,
                                status=1,
                            )
                            attendance_db.add(work_site_activity)
                            attendance_db.flush()
                            existing_work_site_activities[
                                (work_site_id, type.id, activity.id)
                            ] = work_site_activity
                        else:
                            work_site_activity_id = work_site_activity.id

                        # Ensure unique AssignWork for employee and work_site_activity
                        assign_key = (emp_id, work_site_activity_id, work_site_id)
                        exists = existing_assign_work.get(assign_key)
                        if exists:
                            results.append(
                                create_result(
                                    po={"id": req.po_id, "po_number": po.po_number},
                                    client=ClientResponse(
                                        id=po.client_id, name=client.company_name
                                    ),
                                    project=ProjectResponse(
                                        id=po.project_id, name=project.name
                                    ),
                                    circle=CircleResponse(
                                        id=req.circle_id, name=circle.name
                                    ),
                                    message=f"Work already assigned to {employee.short_name} at {site_db.name} for {type_db.name} - {activity_db.name}.",
                                    details={
                                        "id": exists.id,
                                        "team_id": exists.team_id,
                                        "employee": EmployeeResponse(
                                            id=employee.employee_id,
                                            name=employee.short_name,
                                            site=[
                                                SiteResponse(
                                                    id=site_db.id,
                                                    site_id=site_db.site_id,
                                                    name=site_db.name,
                                                )
                                            ],
                                            type=[
                                                TypeResponse(
                                                    id=type_db.id,
                                                    name=type_db.name,
                                                    activity=[
                                                        ActivityResponse(
                                                            id=activity_db.id,
                                                            name=activity_db.name,
                                                        )
                                                    ],
                                                )
                                            ],
                                            status=get_status_name(exists.status),
                                            assigned_by=AddedByResponse(
                                                id=current_user["employee_id"],
                                                name=current_user["name"],
                                            ),
                                            created_at=employee.created_at,
                                        ),
                                    },
                                )
                            )
                            error_count += 1
                            continue

                        # Block assignment if this type+activity at this site is already
                        # actively assigned to a different employee outside the
                        # current team. The existing assignee must first cancel
                        # or reassign the task before it can be assigned to
                        # someone else.
                        active_others = [
                            aw
                            for aw in active_assignments_by_activity.get(
                                (work_site_id, type.id, activity.id), []
                            )
                            if aw.employee_id not in exclude_ids
                        ]
                        if active_others:
                            blocking = active_others[0]
                            current_assignee = employees_db.query(Employee).filter(
                                Employee.employee_id == blocking.employee_id
                            ).first()
                            current_assignee_name = (
                                current_assignee.short_name
                                if current_assignee
                                else f"employee {blocking.employee_id}"
                            )
                            results.append(
                                create_result(
                                    po={"id": req.po_id, "po_number": po.po_number},
                                    client=ClientResponse(
                                        id=po.client_id, name=client.company_name
                                    ),
                                    project=ProjectResponse(
                                        id=po.project_id, name=project.name
                                    ),
                                    circle=CircleResponse(
                                        id=req.circle_id, name=circle.name
                                    ),
                                    message=(
                                        f"Cannot assign {type_db.name} - {activity_db.name} "
                                        f"at {site_db.name} to {employee.short_name}: "
                                        f"already assigned to {current_assignee_name} "
                                        f"(status: {get_status_name(blocking.status)}). "
                                        f"Cancel or reassign the existing task first."
                                    ),
                                    details={
                                        "id": blocking.id,
                                        "current_assignee_id": blocking.employee_id,
                                        "current_assignee_name": current_assignee_name,
                                        "current_status": get_status_name(blocking.status),
                                    },
                                    employee_id=emp_id,
                                    type_id=type.id,
                                    activity_id=activity.id,
                                )
                            )
                            error_count += 1
                            continue

                        # --- Begin: Determine status based on existing WIP ---
                        # Check if any AssignWork for this work_site_id is WIP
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
                            assign_status = (
                                default_status
                                if default_status is not None
                                else STATUSES["OPEN"]
                            )
                        # --- End: Determine status based on existing WIP ---

                        assign_work_id = generate_random_digit_id(employees_db)
                        new_assign_work = AssignWork(
                            id=assign_work_id,
                            employee_id=emp_id,
                            work_id=work_site_activity_id,
                            work_site_id=work_site_id,
                            team_id=team_id,
                            status=assign_status,
                            assigned_by=current_user["employee_id"],
                            accepted_at=(
                                datetime.utcnow()
                                if assign_status == STATUSES["ACCEPTED"]
                                else None
                            ),
                        )
                        attendance_db.add(new_assign_work)
                        existing_assign_work[assign_key] = new_assign_work
                        active_assignments_by_activity.setdefault(
                            (work_site_id, type.id, activity.id), []
                        ).append(new_assign_work)
                        active_employees_by_site.setdefault(
                            work_site_id, set()
                        ).add(emp_id)

                        # Notify employee about the new task
                        try:
                            notify_employee(
                                employees_db,
                                emp_id,
                                "New Task Assigned",
                                "You have been assigned a new task.",
                                {"task_id": assign_work_id, "team_id": team_id},
                            )
                        except Exception:
                            pass

                        results.append(
                            create_result(
                                po={"id": req.po_id, "po_number": po.po_number},
                                client=ClientResponse(
                                    id=po.client_id, name=client.company_name
                                ),
                                project=ProjectResponse(
                                    id=po.project_id, name=project.name
                                ),
                                circle=CircleResponse(
                                    id=req.circle_id, name=circle.name
                                ),
                                message=f"Work assigned to {employee.short_name} at {site_db.name} for {type_db.name} - {activity_db.name}.",
                                details={
                                    "id": assign_work_id,
                                    "team_id": team_id,
                                    "employee": EmployeeResponse(
                                        id=employee.employee_id,
                                        name=employee.short_name,
                                        site=[
                                            SiteResponse(
                                                id=site_db.id,
                                                site_id=site_db.site_id,
                                                name=site_db.name,
                                            )
                                        ],
                                        type=[
                                            TypeResponse(
                                                id=type_db.id,
                                                name=type_db.name,
                                                activity=[
                                                    ActivityResponse(
                                                        id=activity_db.id,
                                                        name=activity_db.name,
                                                    )
                                                ],
                                            )
                                        ],
                                        status=get_status_name(new_assign_work.status),
                                        assigned_by=AddedByResponse(
                                            id=current_user["employee_id"],
                                            name=current_user["name"],
                                        ),
                                        created_at=employee.created_at,
                                    ),
                                },
                            )
                        )
                        success_count += 1

    attendance_db.flush()
    projects_db.flush()
    attendance_db.commit()
    projects_db.commit()

    # Compose summary message
    if success_count == 0:
        return ErrorResponse(
            code=400,
            message="No assignments were created.",
            data={"results": results},
        )

    elif error_count == 0:
        record_word = "assignment" if success_count == 1 else "assignments"
        message = (
            f"Assignment process completed ({success_count} {record_word} created)."
        )
    else:
        record_word_success = "assignment" if success_count == 1 else "assignments"
        record_word_error = "assignment" if error_count == 1 else "assignments"
        message = (
            f"Assignment process completed "
            f"({success_count} {record_word_success} created, {error_count} {record_word_error} failed)."
        )

    # In the response, use the first request's po, client, project, circle for data (adjust if you want aggregation)
    first_req = payload[0] if payload else None
    if first_req:
        po = (
            projects_db.query(PurchaseOrder)
            .filter(PurchaseOrder.id == first_req.po_id)
            .first()
        )
        client = (
            projects_db.query(Client).filter(Client.id == first_req.client_id).first()
        )
        project = (
            projects_db.query(Project)
            .filter(Project.id == first_req.project_id)
            .first()
        )
        circle = (
            projects_db.query(Circle).filter(Circle.id == first_req.circle_id).first()
        )
    else:
        po = client = project = circle = None

    return SuccessResponse(
        code=200,
        message=message,
        data={
            "results": results,
        },
        success=True,
    )
