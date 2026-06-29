from collections import defaultdict

from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session

from app.models.model import (  # ProjectType,; ProjectTypeActivity,
    Circle,
    Client,
    Employee,
    Project,
    ProjectCircle,
    ProjectSite,
    PurchaseOrder,
    Site,
)
from app.schemas.projects import ProjectCreate, ProjectResponse, ProjectUpdate
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, generate_random_digit_id, search_filter

# All functions that accept db: Session should expect a session from get_projects_db
# (No change needed in function signatures, just document expectation)


# --- Helper Functions ---
def get_client_details(db: Session, project: Project, client: Client = None):
    """
    Fetch client details for a given client.
    """
    if not client:
        client = db.query(Client).filter(Client.id == project.client_id).first()

    if client:
        return {
            "id": client.id,
            "company_name": client.company_name,
            "display_name": client.display_name,
        }
    return None


def get_associated_site(db: Session, project_id: int):
    """
    Fetch associated sites for a given project.
    """
    project_site_links = (
        db.query(ProjectSite)
        .filter(ProjectSite.project_id == project_id, ProjectSite.is_active == 1)
        .all()
    )
    site_ids = [ps.site_id for ps in project_site_links]
    sites = db.query(Site).filter(Site.id.in_(site_ids), Site.is_active == 1).all()
    return (
        [
            {
                "id": s.id,
                "site_id": s.site_id,
                "name": s.name,
            }
            for s in sites
        ]
        if sites
        else None
    )


def fetch_project_circles(db: Session, project_ids: list[int]) -> dict:
    project_circles = (
        db.query(ProjectCircle)
        .filter(ProjectCircle.project_id.in_(project_ids), ProjectCircle.is_active == 1)
        .all()
    )
    circle_ids = [pc.circle_id for pc in project_circles]
    circles = db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    circle_map = {c.id: c for c in circles}
    project_to_circles = defaultdict(list)
    for pc in project_circles:
        c = circle_map.get(pc.circle_id)
        if c:
            project_to_circles[pc.project_id].append(
                {"id": c.id, "code": c.code, "name": c.name}
            )
    return project_to_circles


# def fetch_project_types_activities(db: Session, project_ids: list[int]) -> dict:
#     """
#     Returns a mapping: project_id -> list of types (each with id, name, and activity list, which may be empty).
#     Ensures types with no activities are included with an empty activity list.
#     """
#     # Fetch all ProjectType for the given projects
#     project_types = (
#         db.query(ProjectType, Type)
#         .join(Type, ProjectType.type_id == Type.id)
#         .filter(ProjectType.project_id.in_(project_ids), ProjectType.is_active == 1)
#         .all()
#     )
#     # Fetch all ProjectTypeActivity for these ProjectType ids
#     project_type_ids = [pt.id for pt, _ in project_types]
#     activities_map = defaultdict(list)
#     if project_type_ids:
#         pta_rows = (
#             db.query(ProjectTypeActivity, Activity)
#             .join(Activity, ProjectTypeActivity.activity_id == Activity.id)
#             .filter(
#                 ProjectTypeActivity.project_type_id.in_(project_type_ids),
#                 ProjectTypeActivity.is_active == 1,
#             )
#             .all()
#         )
#         for pta, act in pta_rows:
#             activities_map[pta.project_type_id].append({"id": act.id, "name": act.name})

#     # Build the result: for each project, for each type, include activities (may be empty)
#     project_to_types = defaultdict(list)
#     for pt, t in project_types:
#         acts = activities_map.get(pt.id, [])
#         project_to_types[pt.project_id].append(
#             {
#                 "id": t.id,
#                 "name": t.name,
#                 "activity": acts,
#             }
#         )
#     return project_to_types


def build_project_response(
    *,
    db: Session,
    employees_db: Session,
    project: Project,
    circles: list,
    # types: list,
    site: list,
    client: Client = None,
    include_created_by: bool = True,
):
    # Defensive: Only use client if it is a dict with correct keys, otherwise fetch from DB
    if (
        client
        and isinstance(client, dict)
        and all(k in client for k in ("id", "company_name", "display_name"))
    ):
        client_out = client
    else:
        client_out = get_client_details(db, project)
    created_by = None
    if include_created_by:
        created_by_user = (
            employees_db.query(Employee)
            .filter(Employee.employee_id == project.added_by)
            .first()
        )
        created_by = {
            "id": project.added_by,
            "name": created_by_user.short_name if created_by_user else None,
        }
    return ProjectResponse.model_validate(
        {
            "id": project.id,
            "client": client_out,
            "name": project.name,
            "circle": circles,
            "is_active": project.is_active,
            # "type": types,
            "site": site,
            "created_by": created_by,
            "created_at": project.created_at,
        }
    )


def get_all_projects(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    filters: dict,
):
    is_active = filters.get("is_active")
    project_name = filters.get("project_name")
    client_id = filters.get("client_id")
    circle_id = filters.get("circle_id")
    search = filters.get("search")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    columns = filters.get("columns")
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)
    is_pending = filters.get("is_pending")
    # Validate page number
    if page is not None and page < 1:
        page = 1

    total_count = db.query(Project).count()

    query = db.query(Project)
    if is_active is not None:
        query = query.filter(Project.is_active == is_active)
    query = csv_filter(query, Project.name, project_name, func_lower=True)
    query = csv_filter(query, Project.client_id, client_id, func_lower=False)
    # Pending = Zoho-imported projects awaiting client assignment.
    # is_pending=True  → projects with NULL client_id
    # is_pending=False → projects with a real client_id (default behavior)
    if is_pending is True:
        query = query.filter(Project.client_id.is_(None))
    elif is_pending is False:
        query = query.filter(Project.client_id.isnot(None))
    # --- Search filter (partial match on project name) ---
    query = search_filter(query, search, Project.name)

    # Filter by circle_id (join with ProjectCircle)
    if circle_id:
        # Use csv_filter to handle CSVs and single values for circle_id
        pc_query = db.query(ProjectCircle)
        pc_query = csv_filter(
            pc_query, ProjectCircle.circle_id, circle_id, func_lower=False
        )
        pc_query = pc_query.filter(ProjectCircle.is_active == 1)
        project_ids = [pc.project_id for pc in pc_query.all()]
        if project_ids:
            query = query.filter(Project.id.in_(project_ids))
        else:
            query = query.filter(False)  # No match
    # --- Date range filter ---
    if from_date and to_date:
        query = query.filter(cast(Project.created_at, Date) >= from_date)
        query = query.filter(cast(Project.created_at, Date) <= to_date)

    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            success=False,
        )

    total_records = query.count()

    # Pagination logic with is_all
    if is_all:
        projects = query.order_by(Project.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(projects)
    else:
        total_pages = (total_records + page_size - 1) // page_size
        offset = (page - 1) * page_size
        projects = (
            query.order_by(Project.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )

    if not projects:
        return SuccessResponse(
            code=200,
            message="Projects fetched successfully.",
            data={
                "page": page,
                "page_size": page_size,
                "total_count": total_count,
                "total_records": total_records,
                "total_pages": total_pages,
                "projects": [],
            },
            success=True,
        )

    project_ids = [p.id for p in projects]

    # --- Bulk fetch circles for all projects in one query ---
    project_circles = (
        db.query(ProjectCircle.project_id, Circle.id, Circle.code, Circle.name)
        .join(Circle, ProjectCircle.circle_id == Circle.id)
        .filter(ProjectCircle.project_id.in_(project_ids), ProjectCircle.is_active == 1)
        .all()
    )
    project_to_circles = {}
    for pc in project_circles:
        project_to_circles.setdefault(pc[0], []).append(
            {"id": pc[1], "code": pc[2], "name": pc[3]}
        )

    # --- Bulk fetch types and activities for all projects in one query ---
    # Fetch all ProjectType for the given projects
    # project_types = (
    #     db.query(ProjectType.id, ProjectType.project_id, Type.id, Type.name)
    #     .join(Type, ProjectType.type_id == Type.id)
    #     .filter(ProjectType.project_id.in_(project_ids), ProjectType.is_active == 1)
    #     .all()
    # )
    # project_type_ids = [pt[0] for pt in project_types]
    # # Fetch all ProjectTypeActivity for these ProjectType ids
    # activities_map = {}
    # if project_type_ids:
    #     pta_rows = (
    #         db.query(ProjectTypeActivity.project_type_id, Activity.id, Activity.name)
    #         .join(Activity, ProjectTypeActivity.activity_id == Activity.id)
    #         .filter(
    #             ProjectTypeActivity.project_type_id.in_(project_type_ids),
    #             ProjectTypeActivity.is_active == 1,
    #         )
    #         .all()
    #     )
    #     for pta in pta_rows:
    #         activities_map.setdefault(pta[0], []).append({"id": pta[1], "name": pta[2]})

    # # Build the result: for each project, for each type, include activities (may be empty)
    # project_to_types = {}
    # for pt_id, project_id, type_id, type_name in project_types:
    #     acts = activities_map.get(pt_id, [])
    #     project_to_types.setdefault(project_id, []).append(
    #         {
    #             "id": type_id,
    #             "name": type_name,
    #             "activity": acts,
    #         }
    #     )

    # --- Bulk fetch employee info for all added_by in one query ---
    added_by_ids = list({p.added_by for p in projects})
    employees_map = {}
    if added_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(added_by_ids))
            .all()
        )
        employees_map = {e.employee_id: e.short_name for e in employees}

    # --- Bulk fetch client info for all client_ids in one query ---
    client_ids = list({p.client_id for p in projects})
    clients = (
        db.query(Client.id, Client.company_name, Client.display_name)
        .filter(Client.id.in_(client_ids))
        .all()
    )
    client_map = {
        c.id: {
            "id": c.id,
            "company_name": c.company_name,
            "display_name": c.display_name,
        }
        for c in clients
    }

    # Define allowed columns and their mapping to response fields
    allowed_columns = {
        "id": "id",
        "name": "name",
        "client_name": "client_name",
        "circle": "circle",
        "added_by": "added_by",
        # add more if needed
    }

    # List of all possible columns (for frontend)
    columns_list = [
        "client_name",
        "name",
        "circle",
        "added_by",
    ]
    total_columns = len(columns_list)
    default_columns = ["client_name", "name", "circle"]

    # Parse columns from argument
    columns_param = columns
    if columns_param:
        requested_columns = [
            col.strip() for col in columns_param.split(",") if col.strip()
        ]
        # Always include 'id' and 'is_active'
        if "id" not in requested_columns:
            requested_columns.insert(0, "id")
        if "is_active" not in requested_columns:
            requested_columns.append("is_active")
    else:
        requested_columns = None  # None means use default/full response

    # Validate requested columns (excluding id and is_active)
    if requested_columns:
        user_requested = [
            col for col in requested_columns if col not in ("id", "is_active")
        ]
        invalid_columns = [col for col in user_requested if col not in allowed_columns]
        if invalid_columns:
            return ErrorResponse(
                code=400,
                message=f"Invalid columns requested: {', '.join(invalid_columns)}",
                success=False,
            )

    # --- Build response ---
    response = []
    for project in projects:
        project_data = {
            "id": project.id,
            "name": project.name,
            "client_name": client_map.get(project.client_id, {}).get("company_name"),
            "circle": project_to_circles.get(project.id, []),
            "is_active": project.is_active,
            "added_by": {
                "id": project.added_by,
                "name": employees_map.get(project.added_by),
            },
            "created_at": project.created_at,
            "updated_at": (
                project.updated_at if hasattr(project, "updated_at") else None
            ),
        }
        if requested_columns:
            filtered_data = {}
            for col in requested_columns:
                key = allowed_columns.get(col)
                if key and key in project_data:
                    filtered_data[col] = project_data[key]
            response.append(filtered_data)
        else:
            # Default: full response (do not change existing format)
            response.append(
                ProjectResponse.model_validate(
                    {
                        "id": project.id,
                        "client": client_map.get(project.client_id),
                        "name": project.name,
                        "circle": project_to_circles.get(project.id, []),
                        "is_active": project.is_active,
                        "site": None,
                        "created_by": {
                            "id": project.added_by,
                            "name": employees_map.get(project.added_by),
                        },
                        "created_at": project.created_at,
                    }
                )
            )

    return SuccessResponse(
        code=200,
        message="Projects fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": len(response),
            "total_pages": total_pages,
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "projects": response,
        },
        success=True,
    )


def get_project_by_id(
    *, db: Session, employees_db: Session, current_user, project_id: int
):
    """
    Fetch a project by its ID from the database, with circles, types, activities, PO details, and created_by info.
    Response structure matches create_project/get_all_projects.
    """
    project = (
        db.query(Project)
        .filter(Project.id == project_id, Project.is_active == 1)
        .first()
    )
    if not project:
        return ErrorResponse(
            code=404,
            message="Project not found.",
            success=False,
        )
    circles = fetch_project_circles(db, [project.id]).get(project.id, [])
    # types = fetch_project_types_activities(db, [project.id]).get(project.id, [])
    site_out = get_associated_site(db, project.id)

    # Fetch PO details for this project
    po_list = (
        db.query(PurchaseOrder).filter(PurchaseOrder.project_id == project.id).all()
    )
    po_details = [
        {
            "id": po.id,
            "po_number": po.po_number,
            "po_date": po.po_date,
            "client_id": po.client_id,
            "quantity": po.quantity,
            "valid_from": po.valid_from,
            "valid_to": po.valid_to,
            "location": po.location,
        }
        for po in po_list
    ]

    response = build_project_response(
        db=db,
        employees_db=employees_db,
        project=project,
        circles=circles,
        # types=types,
        site=site_out,
    )
    # Add PO details to response
    response_dict = (
        response.model_dump() if hasattr(response, "model_dump") else dict(response)
    )
    response_dict["purchase_orders"] = po_details

    return SuccessResponse(
        code=200,
        message="Project fetched successfully.",
        data=response_dict,
        success=True,
    )


def create_project(
    *, payload: ProjectCreate, db: Session, employees_db: Session, current_user
):
    """
    Create a new project in the database with circles, types, and activities.
    """
    # Validate client_id exists
    client = db.query(Client).filter(Client.id == payload.client_id).first()
    if not client:
        return ErrorResponse(
            code=400,
            message="Client with the given ID does not exist.",
            success=False,
        )
    # Check for duplicate project name for this client
    existing_project = (
        db.query(Project)
        .filter(
            func.lower(Project.name) == payload.name.lower(),
            Project.client_id == payload.client_id,
            Project.is_active == 1,
        )
        .first()
    )
    if existing_project:
        return ErrorResponse(
            code=400,
            message="Project with the same name already exists for this client.",
            success=False,
        )
    # Validate circles exist
    circle_ids = [c.id for c in payload.circle]
    circles = db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    if len(circles) != len(circle_ids):
        return ErrorResponse(
            code=400,
            message="One or more referenced circles do not exist.",
            success=False,
        )
    project_id = generate_random_digit_id(employees_db)
    new_project = Project(
        id=project_id,
        name=payload.name,
        client_id=payload.client_id,
        added_by=current_user["employee_id"],
        is_active=1,
    )
    db.add(new_project)
    db.flush()  # Get project_id
    # Add circles to ProjectCircle
    circle_objs = []
    for c in payload.circle:
        circle_obj = ProjectCircle(
            id=generate_random_digit_id(employees_db),
            project_id=project_id,
            circle_id=c.id,
            added_by=current_user["employee_id"],
            is_active=1,
        )
        db.add(circle_obj)
        circle_objs.append(circle_obj)

    # Add types and activities if type is provided
    # if payload.type:
    #     for t in payload.type:
    #         # Find or create Type by name
    #         type_obj = (
    #             db.query(Type)
    #             .filter(func.lower(Type.name) == t.name.lower(), Type.is_active == 1)
    #             .first()
    #         )
    #         if not type_obj:
    #             type_id = generate_random_digit_id(employees_db)
    #             type_obj = Type(
    #                 id=type_id,
    #                 name=t.name,
    #                 added_by=current_user["employee_id"],
    #                 is_active=1,
    #             )
    #             db.add(type_obj)
    #             db.flush()
    #         # Create ProjectType for this project/type if not exists
    #         project_type = (
    #             db.query(ProjectType)
    #             .filter(
    #                 ProjectType.project_id == project_id,
    #                 ProjectType.type_id == type_obj.id,
    #                 ProjectType.is_active == 1,
    #             )
    #             .first()
    #         )
    #         if not project_type:
    #             project_type_id = generate_random_digit_id(employees_db)
    #             project_type = ProjectType(
    #                 id=project_type_id,
    #                 project_id=project_id,
    #                 type_id=type_obj.id,
    #                 added_by=current_user["employee_id"],
    #                 is_active=1,
    #             )
    #             db.add(project_type)
    #             db.flush()
    #         for a in t.activity:
    #             activity_obj = (
    #                 db.query(Activity)
    #                 .filter(
    #                     func.lower(Activity.name) == a.name.lower(),
    #                     Activity.is_active == 1,
    #                 )
    #                 .first()
    #             )
    #             if not activity_obj:
    #                 activity_id = generate_random_digit_id(employees_db)
    #                 activity_obj = Activity(
    #                     id=activity_id,
    #                     name=a.name,
    #                     added_by=current_user["employee_id"],
    #                     is_active=1,
    #                 )
    #                 db.add(activity_obj)
    #                 db.flush()
    #             # Link activity to project/type only if not already linked
    #             project_type_activity = (
    #                 db.query(ProjectTypeActivity)
    #                 .filter(
    #                     ProjectTypeActivity.project_type_id == project_type.id,
    #                     ProjectTypeActivity.activity_id == activity_obj.id,
    #                     ProjectTypeActivity.is_active == 1,
    #                 )
    #                 .first()
    #             )
    #             if not project_type_activity:
    #                 project_type_activity_id = generate_random_digit_id(employees_db)
    #                 db.add(
    #                     ProjectTypeActivity(
    #                         id=project_type_activity_id,
    #                         project_type_id=project_type.id,
    #                         activity_id=activity_obj.id,
    #                         is_active=1,
    #                     )
    #                 )
    db.commit()
    db.refresh(new_project)
    circles = fetch_project_circles(db, [new_project.id]).get(new_project.id, [])
    # types = fetch_project_types_activities(db, [new_project.id]).get(new_project.id, [])
    site_out = get_associated_site(db, new_project.id)
    response = build_project_response(
        db=db,
        employees_db=employees_db,
        project=new_project,
        circles=circles,
        # types=types,
        site=site_out,
    )

    return SuccessResponse(
        code=201,
        message="Project created successfully.",
        data=response,
        success=True,
    )


def update_project(
    *,
    payload: ProjectUpdate,
    db: Session,
    employees_db: Session,
    current_user,
    project_id: int,
):
    """
    Update an existing project in the database.
    """
    # Step 3: Check if the project exists
    project = (
        db.query(Project)
        .filter(Project.id == project_id, Project.is_active == 1)
        .first()
    )
    if not project:
        return ErrorResponse(
            code=404,
            message="Project not found.",
            success=False,
        )

    # Lock: Zoho-synced projects are read-only via this endpoint. Name comes
    # from Zoho on sync; client_id can only be set via assign_client_to_project.
    if project.zoho_tag_option_id:
        return ErrorResponse(
            code=400,
            message=(
                "This project is linked to Zoho. Edit the option name in Zoho "
                "Books and run sync to refresh. To set the client, use "
                "POST /project/{id}/assign-client."
            ),
            success=False,
        )

    # Step 5: Check for duplicate project name within the same client (case-insensitive)
    # Do NOT allow updating client_id for a project
    if payload.client_id != project.client_id:
        return ErrorResponse(
            code=400,
            message="Updating client_id for a project is not allowed.",
            success=False,
        )

    existing_project = (
        db.query(Project)
        .filter(
            func.lower(Project.name) == payload.name.lower(),
            Project.client_id == project.client_id,
            Project.id != project_id,  # Exclude the current project
            Project.is_active == 1,
        )
        .first()
    )

    if existing_project:
        return ErrorResponse(
            code=400,
            message="Another project with the same name already exists for this client.",
            success=False,
        )

    # Step 6: Detect no changes
    current_circles = (
        db.query(ProjectCircle)
        .filter(ProjectCircle.project_id == project_id, ProjectCircle.is_active == 1)
        .all()
    )
    current_circle_ids = set(pc.circle_id for pc in current_circles)
    new_circle_ids = set(c.id for c in payload.circle)
    no_change = payload.name == project.name and current_circle_ids == new_circle_ids
    if no_change:
        return ErrorResponse(
            code=400,
            message="No changes detected.",
            success=False,
        )

    # Step 7: Update the project fields
    project.name = payload.name

    # --- Circles: Update only those linked, deactivate others not present in payload ---
    payload_circle_ids = [c.id for c in payload.circle]
    existing_circle_ids = set(
        row.id
        for row in db.query(Circle.id).filter(Circle.id.in_(payload_circle_ids)).all()
    )
    missing_circle_ids = [
        cid for cid in payload_circle_ids if cid not in existing_circle_ids
    ]
    if missing_circle_ids:
        return ErrorResponse(
            code=400,
            message=f"The following circle ids do not exist: {missing_circle_ids}",
            success=False,
        )

    # Fetch all current ProjectCircle links for this project
    current_circles = (
        db.query(ProjectCircle)
        .filter(ProjectCircle.project_id == project_id, ProjectCircle.is_active == 1)
        .all()
    )
    current_circle_ids = set(pc.circle_id for pc in current_circles)

    # --- Validate at least one circle will remain active ---
    # valid_payload_circle_ids = [
    #     cid for cid in payload_circle_ids if cid in current_circle_ids
    # ]
    # if not valid_payload_circle_ids:
    #     return ErrorResponse(
    #         code=400,
    #         message="At least one circle must remain active with the project.",
    #         success=False,
    #     )

    # Deactivate circles not present in the payload
    for pc in current_circles:
        if pc.circle_id not in payload_circle_ids:
            pc.is_active = 0

    # Reactivate or update circles present in the payload
    for c in payload.circle:
        pc = (
            db.query(ProjectCircle)
            .filter(
                ProjectCircle.project_id == project_id, ProjectCircle.circle_id == c.id
            )
            .first()
        )
        if pc:
            if pc.is_active == 0:
                pc.is_active = 1
        else:
            # Instead of error, create a new ProjectCircle link
            db.add(
                ProjectCircle(
                    project_id=project_id,
                    circle_id=c.id,
                    added_by=current_user["employee_id"],
                    is_active=1,
                )
            )

    db.commit()
    db.refresh(project)
    circles = fetch_project_circles(db, [project_id]).get(project_id, [])

    site_out = get_associated_site(db, project_id)
    # Do not include created_by and created_at in update response
    response = build_project_response(
        db=db,
        employees_db=employees_db,
        project=project,
        circles=circles,
        # types=types,
        site=site_out,
        include_created_by=False,
    )
    return SuccessResponse(
        code=200,
        message="Project updated successfully.",
        data=response,
        success=True,
    )


def delete_project(
    *,
    db: Session,
    employees_db: Session,
    attendance_db: Session,
    current_user,
    project_id: int,
):
    """
    Soft delete a project by marking it as inactive.
    """
    # Step 3: Check if the project exists
    project = (
        db.query(Project)
        .filter(Project.id == project_id, Project.is_active == 1)
        .first()
    )
    if not project:
        return ErrorResponse(
            code=404,
            message="Project not found.",
            success=False,
        )

    # Lock: Zoho-synced projects can't be deleted from WFMS. Delete the
    # corresponding tag option in Zoho Books — next sync will soft-delete
    # the WFMS row automatically.
    if project.zoho_tag_option_id:
        return ErrorResponse(
            code=400,
            message=(
                "This project is linked to Zoho. Delete the option in Zoho "
                "Books and run sync to soft-delete here."
            ),
            success=False,
        )

    # Check if project is associated with any active WorkSite
    from app.models.model import WorkSite  # Import here to avoid circular import

    associated_worksite = (
        attendance_db.query(WorkSite).filter(WorkSite.project_id == project_id).first()
    )
    if associated_worksite:
        return ErrorResponse(
            code=400,
            message="Project cannot be deleted as it is associated with one or more active work sites.",
            success=False,
        )

    # Step 4: Perform soft delete
    project.is_active = 0
    db.commit()
    db.refresh(project)
    response = ProjectResponse.model_validate(
        {
            **project.__dict__,
            "circle": None,
            "client": None,
            # "type": None,
            "site": None,
            "created_by": None,
            "created_at": project.created_at,
        }
    )
    return SuccessResponse(
        code=200,
        message="Project deleted successfully.",
        data=response,
        success=True,
    )


def get_projects_by_client_id(
    db: Session,
    employees_db: Session,
    current_user: dict,
    client_id: int,
    filters: dict = None,
):
    """
    Fetch all projects for a given client ID.
    Supports search (by name) and is_active filter.
    """
    search = None
    is_active = None
    if filters:
        search = filters.get("search")
        is_active = filters.get("is_active")

    query = db.query(Project).filter(Project.client_id == client_id)
    if is_active is not None:
        query = query.filter(Project.is_active == is_active)
    if search:
        query = search_filter(query, search, Project.name)
    projects = query.all()
    if not projects:
        return SuccessResponse(
            code=200,
            message="No projects found for this client.",
            data=[],
        )

    response = [
        {
            "id": project.id,
            "name": project.name,
        }
        for project in projects
    ]

    return SuccessResponse(
        code=200,
        message="Projects fetched successfully.",
        data=response,
        success=True,
    )


def assign_client_to_project(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    project_id: int,
    client_id: int,
):
    """
    Assign a real client to a Zoho-imported project that currently has
    `client_id = NULL` (pending assignment).

    This is the ONLY path that can transition a project's client_id from
    NULL to a real value. After assignment, normal `update_project` is
    still blocked for Zoho-synced rows (Zoho remains source of truth for
    name + sync metadata), but the project is now usable in financial
    workflows (PO/bill/invoice/budget).

    Guards:
      - Project must exist and be active.
      - Project must currently have `client_id IS NULL`.
      - Target client_id must reference an active client.
    """
    project = (
        db.query(Project)
        .filter(Project.id == project_id, Project.is_active == 1)
        .first()
    )
    if not project:
        return ErrorResponse(
            code=404,
            message="Project not found.",
            success=False,
        )

    if project.client_id is not None:
        return ErrorResponse(
            code=400,
            message=(
                "Project already has a client assigned. This endpoint is only "
                "for pending Zoho-imported projects."
            ),
            success=False,
        )

    target_client = (
        db.query(Client)
        .filter(Client.id == client_id, Client.is_active == 1)
        .first()
    )
    if not target_client:
        return ErrorResponse(
            code=400,
            message="Target client not found or inactive.",
            success=False,
        )

    # Reject duplicate (name, client) pair — same rule as create_project
    # and update_project. Name comes from Zoho, so this catches collisions
    # caused by the new client assignment.
    duplicate = (
        db.query(Project)
        .filter(
            func.lower(Project.name) == project.name.lower(),
            Project.client_id == client_id,
            Project.id != project_id,
            Project.is_active == 1,
        )
        .first()
    )
    if duplicate:
        return ErrorResponse(
            code=400,
            message=(
                "Another project with the same name already exists for this client."
            ),
            success=False,
        )

    project.client_id = client_id
    db.commit()
    db.refresh(project)

    return SuccessResponse(
        code=200,
        message="Client assigned to project successfully.",
        data={
            "project_id": project.id,
            "project_name": project.name,
            "client_id": project.client_id,
            "client_name": target_client.company_name,
        },
        success=True,
    )


def assign_circles_to_project(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    project_id: int,
    circle_ids: list[int],
):
    """
    Set the circle list for a project (replace-set semantics).

    Needed because Zoho-synced projects arrive with NO circle assignments
    (Zoho's reporting tag only carries a name), and `update_project` is
    locked for Zoho-synced rows so it can't be used to manage circles.

    Semantics (mirrors the inventory "assign-to-projects" pattern):
      - Circles in `circle_ids` that are NOT currently assigned (or were
        soft-deleted) → INSERT or reactivate.
      - Circles currently active but NOT in `circle_ids` → soft-deactivate.
      - Net result: the project's active circle list becomes EXACTLY
        what was sent in `circle_ids`.

    Works on both Zoho-synced and WFMS-native projects, since the lock on
    update_project would otherwise leave synced projects with no way to
    manage circles.

    Guards:
      - Project must exist and be active.
      - All circle_ids must reference existing circles.
      - circle_ids list must be non-empty (use update_project to clear
        circles on WFMS-native projects if that's a real use case).
    """
    project = (
        db.query(Project)
        .filter(Project.id == project_id, Project.is_active == 1)
        .first()
    )
    if not project:
        return ErrorResponse(
            code=404,
            message="Project not found.",
            success=False,
        )

    # Validate all referenced circles exist
    distinct_ids = list({int(cid) for cid in circle_ids})
    if not distinct_ids:
        return ErrorResponse(
            code=400,
            message="At least one circle_id is required.",
            success=False,
        )
    existing_circles = (
        db.query(Circle).filter(Circle.id.in_(distinct_ids)).all()
    )
    if len(existing_circles) != len(distinct_ids):
        found_ids = {c.id for c in existing_circles}
        missing = sorted(set(distinct_ids) - found_ids)
        return ErrorResponse(
            code=400,
            message=f"One or more circles do not exist: {missing}",
            success=False,
        )

    target_set = set(distinct_ids)
    # Current ProjectCircle rows for this project — including soft-deleted
    # so we can reactivate them instead of inserting duplicates.
    current_rows = (
        db.query(ProjectCircle)
        .filter(ProjectCircle.project_id == project_id)
        .all()
    )
    current_by_circle = {pc.circle_id: pc for pc in current_rows}

    added: list[int] = []
    reactivated: list[int] = []
    deactivated: list[int] = []

    # Insert or reactivate for requested circles
    for cid in target_set:
        if cid in current_by_circle:
            row = current_by_circle[cid]
            if row.is_active == 0:
                row.is_active = 1
                reactivated.append(cid)
        else:
            db.add(
                ProjectCircle(
                    id=generate_random_digit_id(employees_db),
                    project_id=project_id,
                    circle_id=cid,
                    added_by=current_user["employee_id"],
                    is_active=1,
                )
            )
            added.append(cid)

    # Soft-deactivate active rows that weren't sent
    for cid, row in current_by_circle.items():
        if cid not in target_set and row.is_active == 1:
            row.is_active = 0
            deactivated.append(cid)

    db.commit()

    return SuccessResponse(
        code=200,
        message="Project circles updated successfully.",
        data={
            "project_id": project.id,
            "project_name": project.name,
            "active_circle_ids": sorted(target_set),
            "added": sorted(added),
            "reactivated": sorted(reactivated),
            "deactivated": sorted(deactivated),
        },
        success=True,
    )
