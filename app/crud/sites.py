from sqlalchemy import Date, and_, cast
from sqlalchemy.orm import Session

from app.models.model import Circle, Employee, Project, ProjectCircle, ProjectSite, Site,PurchaseOrder
from app.schemas.projects import UtilsFilter
from app.utils.utils import search_filter
from app.schemas.sites import (
    CircleResponse,
    ProjectResponse,
    SiteCreate,
    SiteResponse,
    SiteUpdate,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, generate_random_digit_id, search_filter


def get_all_sites(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    filters: dict,
):
    """
    Fetch all sites from the database with optional pagination, using manual join for added_by employee info.
    """
    project_id = filters.get("project_id")
    circle_id = filters.get("circle_id")
    site_id = filters.get("site_id")
    site_name = filters.get("site_name")
    search = filters.get("search")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    is_active = filters.get("is_active")
    columns = filters.get("columns")
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)

    # Step 1: Validate page number
    if page is not None and page < 1:
        page = 1

    # Step 4: Get total count of sites before filtering
    total_count = db.query(Site).count()

    # --- Apply filters ---
    query = (
        db.query(
            Site,
            Circle.id.label("circle_id"),
            Circle.code.label("circle_code"),
            Circle.name.label("circle_name"),
            Site.added_by,
            Project.id.label("project_id"),
            Project.name.label("project_name"),
        )
        .join(Circle, and_(Site.circle_id == Circle.id, Circle.is_active == 1))
        .outerjoin(
            ProjectSite, (ProjectSite.site_id == Site.id) & (ProjectSite.is_active == 1)
        )
        .outerjoin(
            Project, (Project.id == ProjectSite.project_id) & (Project.is_active == 1)
        )
    )

    if is_active is not None:
        query = query.filter(Site.is_active == is_active)

    # Filter by project_id (join with ProjectSite)
    if project_id:
        project_ids = [int(v.strip()) for v in str(project_id).split(",") if v.strip()]
        site_ids = [
            ps.site_id
            for ps in db.query(ProjectSite)
            .filter(ProjectSite.project_id.in_(project_ids), ProjectSite.is_active == 1)
            .all()
        ]
        if site_ids:
            query = query.filter(Site.id.in_(site_ids))
        else:
            query = query.filter(False)  # No match

    # Filter by circle_id
    if circle_id:
        circle_ids = [int(v.strip()) for v in str(circle_id).split(",") if v.strip()]
        query = query.filter(Site.circle_id.in_(circle_ids))

    # Filter by site_id (CSV)
    query = csv_filter(query, Site.site_id, site_id, func_lower=True)

    # Filter by site_name (CSV)
    query = csv_filter(query, Site.name, site_name, func_lower=True)

    # --- Search filter (partial match across multiple fields) ---
    query = search_filter(query, search, Site.site_id, Site.name, Site.address)

    # --- Date range filter with validation ---
    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            success=False,
        )
    if from_date and to_date:
        query = query.filter(cast(Site.created_at, Date) >= from_date)
        query = query.filter(cast(Site.created_at, Date) <= to_date)

    total_records = query.count()

    # --- Pagination logic with is_all ---
    if is_all:
        sites = query.order_by(Site.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(sites)
    else:
        total_pages = (total_records + page_size - 1) // page_size
        offset = (page - 1) * page_size
        sites = (
            query.order_by(Site.created_at.desc()).offset(offset).limit(page_size).all()
        )

    # Manual join: fetch all added_by IDs, then fetch employees in one query
    added_by_ids = list({site.added_by for site, *_ in sites})
    employees_map = {}
    if added_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(added_by_ids))
            .all()
        )
        employees_map = {e.employee_id: e.short_name for e in employees}

    # Parse columns from filters or argument
    columns_param = (
        filters.get("columns") if filters and "columns" in filters else columns
    )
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

    # Define allowed columns and their mapping to response fields
    allowed_columns = {
        "id": "id",
        "site_id": "site_id",
        "name": "name",
        "address": "address",
        "latitude": "latitude",
        "longitude": "longitude",
        "circle": "circle",
        "project": "project",
        "added_by": "added_by",
        "is_active": "is_active",
        "created_at": "created_at",
        "updated_at": "updated_at",
        # add more if needed
    }

    # List of all possible columns (for frontend)
    columns_list = [
        "project",
        "circle",
        "site_id",
        "name",
        "address",
        "latitude",
        "longitude",
        "added_by",
    ]
    total_columns = len(columns_list)
    default_columns = ["project", "circle", "site_id", "name"]

    # If columns were requested, check for invalid columns (excluding id and is_active)
    if requested_columns:
        # Don't check id and is_active, as they are always included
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

    # Step 8: Build the response list using model_validate and list comprehension
    response = []
    for site, circle_id, circle_code, circle_name, _, project_id, project_name in sites:
        site_data = {
            **site.__dict__,
            "circle": CircleResponse(
                id=circle_id,
                code=circle_code,
                name=circle_name,
            ),
            "project": (
                ProjectResponse(id=project_id, name=project_name)
                if project_id
                else None
            ),
            "added_by": {
                "id": site.added_by,
                "name": employees_map.get(site.added_by),
            },
        }
        # If custom columns requested, filter the dict
        if requested_columns:
            filtered_data = {}
            for col in requested_columns:
                key = allowed_columns.get(col)
                if key and key in site_data:
                    filtered_data[col] = site_data[key]
            response.append(filtered_data)
        else:
            # Default: full response
            response.append(SiteResponse.model_validate(site_data))

    # If columns were requested and all are invalid, return error
    if requested_columns:
        valid_cols = [col for col in requested_columns if col in allowed_columns]
        if not valid_cols:
            return ErrorResponse(
                code=400,
                message=f"Invalid columns requested: {', '.join(requested_columns)}",
                success=False,
            )

    # Step 9: Return success response with pagination details
    return SuccessResponse(
        code=200,
        message="Sites fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": len(response),
            "total_pages": total_pages,
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "sites": response,
        },
        success=True,
    )


def get_site_by_id(*, db: Session, employees_db: Session, current_user, site_id: int):
    """
    Fetch a single site by its ID, using manual join for added_by employee info.
    """
    site_query = (
        db.query(
            Site,
            Circle.id.label("circle_id"),
            Circle.code.label("circle_code"),
            Circle.name.label("circle_name"),
            Site.added_by,
            Project.id.label("project_id"),
            Project.name.label("project_name"),
        )
        .join(Circle, and_(Site.circle_id == Circle.id, Circle.is_active == 1))
        .outerjoin(
            ProjectSite, (ProjectSite.site_id == Site.id) & (ProjectSite.is_active == 1)
        )
        .outerjoin(
            Project, (Project.id == ProjectSite.project_id) & (Project.is_active == 1)
        )
        .filter(Site.id == site_id, Site.is_active == 1)
    ).first()
    if not site_query:
        return ErrorResponse(
            code=404,
            message="Site not found.",
            success=False,
        )
    site, circle_id, circle_code, circle_name, added_by_id, project_id, project_name = (
        site_query
    )
    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == added_by_id)
        .first()
    )
    added_by = {"id": added_by_id, "name": employee.short_name if employee else None}
    response = SiteResponse.model_validate(
        {
            **site.__dict__,
            "circle": CircleResponse(id=circle_id, code=circle_code, name=circle_name),
            "project": (
                ProjectResponse(id=project_id, name=project_name)
                if project_id
                else None
            ),
            "added_by": added_by,
        }
    )
    return SuccessResponse(
        code=200,
        message="Site fetched successfully.",
        data=response,
        success=True,
    )


def create_site(
    *, payload: SiteCreate, db: Session, employees_db: Session, current_user
):
    """
    Create a new site in the database and
    associate it with a project (project_id is required).
    """

    # Validate the circle_id
    circle = (
        db.query(Circle)
        .filter(Circle.id == payload.circle_id, Circle.is_active == 1)
        .first()
    )
    if not circle:
        return ErrorResponse(
            code=404,
            message="Circle not found.",
            success=False,
        )

    # Validate project exists
    project = (
        db.query(Project)
        .filter(Project.id == payload.project_id, Project.is_active == 1)
        .first()
    )
    if not project:
        return ErrorResponse(
            code=404,
            message="Project not found.",
            success=False,
        )

    # Validate project-circle relationship using ProjectCircle table
    project_circle = (
        db.query(ProjectCircle)
        .filter(
            ProjectCircle.project_id == payload.project_id,
            ProjectCircle.circle_id == payload.circle_id,
            ProjectCircle.is_active == 1,
        )
        .first()
    )
    if not project_circle:
        return ErrorResponse(
            code=400,
            message="Project does not belong to the specified circle.",
            success=False,
        )

    # Check if a site with the same site_id already exists in that circle
    existing_site = (
        db.query(Site)
        .filter(
            Site.site_id == payload.site_id,
            Site.circle_id == payload.circle_id,
            Site.is_active == 1,
        )
        .first()
    )
    if existing_site:
        return ErrorResponse(
            code=400,
            message="A site with the same site_id already exists in this circle.",
            success=False,
        )

    # Create a new site
    id = generate_random_digit_id(employees_db)
    newSite = Site(
        id=id,
        site_id=payload.site_id,
        name=payload.name,
        address=payload.address,
        latitude=payload.latitude,
        longitude=payload.longitude,
        circle_id=payload.circle_id,
        added_by=current_user["employee_id"],
        is_active=1,
    )
    db.add(newSite)
    db.flush()

    # Manual join for added_by
    added_by_user = (
        employees_db.query(Employee)
        .filter(Employee.employee_id == current_user["employee_id"])
        .first()
    )
    added_by_name = added_by_user.short_name if added_by_user else None

    # Create ProjectSite association
    project_site = ProjectSite(
        id=generate_random_digit_id(employees_db),
        project_id=payload.project_id,
        site_id=newSite.id,
        added_by=current_user["employee_id"],
        is_active=1,
    )
    db.add(project_site)
    db.commit()
    db.refresh(newSite)
    db.refresh(project_site)
    response = SiteResponse.model_validate(
        {
            **newSite.__dict__,
            "circle": CircleResponse(id=circle.id, code=circle.code, name=circle.name),
            "project": ProjectResponse(id=project.id, name=project.name),
            "added_by": {"id": current_user["employee_id"], "name": added_by_name},
        }
    )
    return SuccessResponse(
        code=201,
        message="Site created successfully.",
        data=response,
        success=True,
    )


def update_site(
    *,
    site_id: int,
    payload: SiteUpdate,
    db: Session,
    employees_db: Session,
    current_user,
):
    """
    Update an existing site in the database. site_id must be globally unique.
    """

    # Fetch the site by ID and join with Circle
    site_query = (
        db.query(Site, Circle)
        .join(Circle, Site.circle_id == Circle.id)
        .filter(Site.id == site_id, Site.is_active == 1)
    ).first()

    if not site_query:
        return ErrorResponse(
            code=404,
            message="Site not found.",
            success=False,
        )

    site, circle = site_query

    # Check for duplicate site_id globally (excluding current site)
    duplicate_site = (
        db.query(Site)
        .filter(
            Site.site_id == payload.site_id, Site.id != site.id, Site.is_active == 1
        )
        .first()
    )
    if duplicate_site:
        return ErrorResponse(
            code=400,
            message=f"A site with site_id '{payload.site_id}' already exists.",
            success=False,
        )

    # Validate project-circle relationship using ProjectCircle table
    project_circle = (
        db.query(ProjectCircle)
        .filter(
            ProjectCircle.project_id == payload.project_id,
            ProjectCircle.circle_id == payload.circle_id,
            ProjectCircle.is_active == 1,
        )
        .first()
    )
    if not project_circle:
        return ErrorResponse(
            code=400,
            message="Project does not belong to the specified circle.",
            success=False,
        )

    # Fetch current project association
    current_project_assoc = (
        db.query(ProjectSite)
        .filter(ProjectSite.site_id == site.id, ProjectSite.is_active == 1)
        .first()
    )
    current_project_id = (
        current_project_assoc.project_id if current_project_assoc else None
    )

    if (
        site.site_id == payload.site_id
        and site.name == payload.name
        and site.address == payload.address
        and site.latitude == payload.latitude
        and site.longitude == payload.longitude
        and site.circle_id == payload.circle_id
        and current_project_id == payload.project_id
    ):
        return ErrorResponse(
            code=400,
            message="No changes detected.",
            success=False,
        )

    # Update fields
    site.site_id = payload.site_id
    site.name = payload.name
    site.address = payload.address
    site.latitude = payload.latitude
    site.longitude = payload.longitude
    site.circle_id = payload.circle_id
    db.commit()
    db.refresh(site)

    # Update project association if changed
    if current_project_id != payload.project_id:
        if current_project_assoc:
            current_project_assoc.is_active = 0
            db.commit()
        new_assoc = ProjectSite(
            id=generate_random_digit_id(employees_db),
            project_id=payload.project_id,
            site_id=site.id,
            added_by=current_user["employee_id"],
            is_active=1,
        )
        db.add(new_assoc)
        db.commit()

    # Manual join for added_by
    added_by_user = (
        employees_db.query(Employee)
        .filter(Employee.employee_id == site.added_by)
        .first()
    )
    added_by_name = added_by_user.short_name if added_by_user else None
    # Fetch project details
    project = db.query(Project).filter(Project.id == payload.project_id).first()
    response = SiteResponse.model_validate(
        {
            **site.__dict__,
            "circle": CircleResponse(id=circle.id, code=circle.code, name=circle.name),
            "project": (
                ProjectResponse(id=project.id, name=project.name) if project else None
            ),
            "added_by": {"id": site.added_by, "name": added_by_name},
        }
    )
    return SuccessResponse(
        code=200,
        message="Site updated successfully.",
        data=response,
        success=True,
    )


def delete_site(
    *,
    db: Session,
    employees_db: Session,
    attendance_db: Session,
    current_user,
    site_id: int,
):
    """
    Soft delete a site by marking it as inactive and deactivating its project associations.
    """
    site = db.query(Site).filter(Site.id == site_id, Site.is_active == 1).first()
    if not site:
        return ErrorResponse(
            code=404,
            message="Site not found.",
            success=False,
        )
    # Check if site is associated with any active WorkSite
    from app.models.model import WorkSite  # Import here to avoid circular import

    associated_worksite = (
        attendance_db.query(WorkSite).filter(WorkSite.site_id == site_id).first()
    )
    if associated_worksite:
        return ErrorResponse(
            code=400,
            message="Site cannot be deleted as it is associated with one or more active work sites.",
            success=False,
        )
    # Soft delete the site
    site.is_active = 0
    db.commit()
    response = SiteResponse.model_validate(
        {
            "id": site.id,
            "site_id": site.site_id,
            "name": site.name,
            "address": site.address,
            "latitude": site.latitude,
            "longitude": site.longitude,
            "circle": None,
            "project": None,
            "added_by": None,
            "is_active": site.is_active,
            "created_at": site.created_at,
            "updated_at": site.updated_at,
        }
    )
    return SuccessResponse(
        code=200,
        message="Site deleted successfully.",
        data=response,
        success=True,
    )


def get_sites_by_circle_id(
    *,
    db: Session,
    current_user: dict,
    circle_id: int,
):
    """
    Fetch all active sites linked to a given circle ID.
    """

    # Fetch sites directly from Site table
    results = (
        db.query(Site)
        .filter(Site.circle_id == circle_id, Site.is_active == 1)
        .order_by(Site.created_at.desc())
        .all()
    )

    if not results:
        return ErrorResponse(
            code=400,
            message="No site associated with this circle.",
            data=None,
            success=False,
        )

    site_list = [
        {
            "id": site.id,
            "site_id": site.site_id,
            "name": site.name,
        }
        for site in results
    ]

    return SuccessResponse(
        code=200,
        message="Sites fetched successfully.",
        data=site_list,
        success=True,
    )


def get_sites_by_project_id(
    *,
    db: Session,
    employees_db: Session,
    current_user: dict,
    project_id: int,
    attendance_db: Session,
    filters: UtilsFilter = None
):
    """
    Fetch all active sites for a given project ID using the ProjectSite association table.

    Additionally returns PO options per site:
    - If attendance_db is provided and a site has WorkSite rows for this project, use those PO IDs.
    - Otherwise, fall back to all PurchaseOrders for the project.
    """

    # Get all active project-site links for this project_id
    project_site_links = (
        db.query(ProjectSite)
        .filter(ProjectSite.project_id == project_id, ProjectSite.is_active == 1)
        .all()
    )

    if not project_site_links:
        return SuccessResponse(
            code=200,
            message="No sites found for this project.",
            data=None,
            success=True,
        )

    site_ids = [ps.site_id for ps in project_site_links]

    query = db.query(Site).filter(Site.id.in_(site_ids))
    if filters:
        if filters.is_active is not None:
            query = query.filter(Site.is_active == filters.is_active)
        else:
            query = query.filter(Site.is_active == 1)
        if filters.search:
            query = search_filter(query, filters.search, Site.name)
    else:
        query = query.filter(Site.is_active == 1)
    sites = query.order_by(Site.name.asc()).all()

    if not sites:
        return SuccessResponse(
            code=200,
            message="No active sites found for this project.",
            data=None,
            success=True,
        )

    # Project-level PO fallback (used when site has no WorkSite POs)
    project_po_rows = (
        db.query(PurchaseOrder.id, PurchaseOrder.po_number)
        .filter(PurchaseOrder.project_id == project_id)
        .order_by(PurchaseOrder.po_number.asc())
        .all()
    )
    project_po_list = [
        {"id": po_id, "po_number": po_number} for (po_id, po_number) in project_po_rows
    ]

    # Site-level assigned POs from attendance.work_sites (optional)
    site_to_po_ids: dict[int, set[int]] = {}
    po_id_set: set[int] = set()
    if attendance_db is not None:
        from app.models.model import WorkSite  # avoid circular import at module load

        worksite_po_rows = (
            attendance_db.query(WorkSite.site_id, WorkSite.purchase_order_id)
            .filter(
                WorkSite.project_id == project_id,
                WorkSite.site_id.in_(site_ids),
            )
            .all()
        )
        for s_id, po_id in worksite_po_rows:
            site_to_po_ids.setdefault(s_id, set()).add(po_id)
            po_id_set.add(po_id)

    # Hydrate assigned PO IDs to (id, po_number)
    po_id_to_obj: dict[int, dict] = {}
    if po_id_set:
        assigned_po_rows = (
            db.query(PurchaseOrder.id, PurchaseOrder.po_number)
            .filter(PurchaseOrder.id.in_(list(po_id_set)))
            .all()
        )
        po_id_to_obj = {
            po_id: {"id": po_id, "po_number": po_number}
            for (po_id, po_number) in assigned_po_rows
        }

    response = []
    for site in sites:
        assigned_ids = site_to_po_ids.get(site.id) or set()
        if assigned_ids:
            purchase_orders = [
                po_id_to_obj.get(pid) or {"id": pid, "po_number": None}
                for pid in sorted(list(assigned_ids))
            ]
        else:
            purchase_orders = project_po_list

        response.append(
            {
                "id": site.id,
                "site_id": site.site_id,
                "name": site.name,
                "po": purchase_orders,
            }
        )

    return SuccessResponse(
        code=200,
        message="Sites fetched successfully.",
        data=response,
        success=True,
    )
