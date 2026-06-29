from sqlalchemy import Date, cast
from sqlalchemy.orm import Session

from app.models.model import Circle, Employee, EmployeeJobDetail, ProjectCircle
from app.schemas.circles import CircleCreate, CircleResponse, CircleUpdate
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, generate_random_digit_id, search_filter


def get_all_circles(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    filters: dict,
):
    is_active = filters.get("is_active")
    circle_name = filters.get("circle_name")
    circle_code = filters.get("circle_code")
    search = filters.get("search")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    filters.get("columns")
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)
    """
    Fetch all circles from the database with optional pagination.
    """

    circle_query = db.query(Circle)
    if is_active is not None:
        circle_query = circle_query.filter(Circle.is_active == is_active)
    # --- Add CSV filters ---
    circle_query = csv_filter(circle_query, Circle.name, circle_name)
    circle_query = csv_filter(circle_query, Circle.code, circle_code)
    # --- Search filter (partial match across multiple fields) ---
    circle_query = search_filter(circle_query, search, Circle.code, Circle.name)
    # --- Date range filter ---
    if from_date and to_date:
        circle_query = circle_query.filter(cast(Circle.created_at, Date) >= from_date)
        circle_query = circle_query.filter(cast(Circle.created_at, Date) <= to_date)
    total_count = db.query(Circle).count()
    total_records = circle_query.count()

    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            success=False,
        )

    # --- Pagination logic with is_all ---
    if is_all:
        circles = circle_query.order_by(Circle.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(circles)
    else:

        total_pages = (total_records + page_size - 1) // page_size
        offset = (page - 1) * page_size
        circles = (
            circle_query.order_by(Circle.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )

    # Manual join: fetch all added_by IDs, then fetch employees in one query
    added_by_ids = list({c.added_by for c in circles})
    employees_map = {}
    if added_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(added_by_ids))
            .all()
        )
        employees_map = {e.employee_id: e.short_name for e in employees}

    # Define allowed columns and their mapping to response fields
    allowed_columns = {
        "id": "id",
        "circle_name": "name",
        "circle_code": "code",
        "is_active": "is_active",
        "created_by": "created_by",
        # add more if needed
    }

    columns_list = ["circle_name", "circle_code", "created_by"]
    total_columns = len(columns_list)
    default_columns = ["circle_name", "circle_code"]

    columns_param = filters.get("columns")
    if columns_param:
        requested_columns = [
            col.strip() for col in columns_param.split(",") if col.strip()
        ]
        if "id" not in requested_columns:
            requested_columns.insert(0, "id")
        if "is_active" not in requested_columns:
            requested_columns.append("is_active")
    else:
        requested_columns = None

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

    response = []
    if requested_columns:
        for circle in circles:
            circle_data = {
                "id": circle.id,
                "circle_name": circle.name,
                "circle_code": circle.code,
                "is_active": circle.is_active,
                "created_by": {
                    "id": circle.added_by,
                    "name": employees_map.get(circle.added_by),
                },
            }
            filtered_data = {}
            for col in requested_columns:
                if col == "id":
                    filtered_data["id"] = circle.id
                elif col == "is_active":
                    filtered_data["is_active"] = circle.is_active
                elif col in allowed_columns:
                    filtered_data[col] = circle_data.get(col)
            response.append(filtered_data)
    else:
        for circle in circles:
            response.append(
                CircleResponse.model_validate(
                    {
                        **circle.__dict__,
                        "created_by": {
                            "id": circle.added_by,
                            "name": employees_map.get(circle.added_by),
                        },
                    }
                )
            )

    return SuccessResponse(
        code=200,
        message="Circles fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": len(response),
            "total_pages": total_pages,
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "circles": response,
        },
        success=True,
    )


def get_circle_by_id(
    *, db: Session, employees_db: Session, current_user, circle_id: int
):
    """
    Fetch an active circle by its ID from the database, using manual join for added_by employee info.
    """
    circle = db.query(Circle).filter(Circle.id == circle_id).first()
    if not circle:
        return ErrorResponse(
            code=404,
            message="Circle not found.",
            success=False,
        )
    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == circle.added_by)
        .first()
    )
    created_by = {
        "id": circle.added_by,
        "name": employee.short_name if employee else None,
    }
    response = CircleResponse.model_validate(
        {**circle.__dict__, "created_by": created_by}
    )
    return SuccessResponse(
        code=200,
        message="Circle fetched successfully.",
        data=response,
        success=True,
    )


def create_circle(
    *, payload: CircleCreate, db: Session, employees_db: Session, current_user
):
    """
    Create a new circle in the database.
    """
    # Step 3: Check if the circle already exists (by code or name)
    duplicate_error = get_duplicate_circle(db, payload.code, payload.name)
    if duplicate_error:
        return duplicate_error

    # Step 4: Create a new circle
    circle_id = generate_random_digit_id(employees_db)
    new_circle = Circle(
        id=circle_id,
        code=payload.code,
        name=payload.name,
        added_by=current_user["employee_id"],  # Use the current user's employee ID
    )
    db.add(new_circle)
    db.commit()
    db.refresh(new_circle)

    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == new_circle.added_by)
        .first()
    )
    created_by = {
        "id": new_circle.added_by,
        "name": employee.short_name if employee else None,
    }
    response = CircleResponse.model_validate(
        {**new_circle.__dict__, "created_by": created_by}
    )

    # Step 7: Return success response
    return SuccessResponse(
        code=201,
        message="Circle created successfully.",
        data=response,
        success=True,
    )


def update_circle(
    *,
    payload: CircleUpdate,
    db: Session,
    employees_db: Session,
    current_user,
    circle_id: int,
):
    """
    Update an existing circle in the database.
    """
    circle = (
        db.query(Circle).filter(Circle.id == circle_id, Circle.is_active == 1).first()
    )
    if not circle:
        return ErrorResponse(
            code=404,
            message="Circle not found.",
            success=False,
        )
    if (payload.code and payload.code != circle.code) or (
        payload.name and payload.name != circle.name
    ):
        duplicate_error = get_duplicate_circle(
            db,
            payload.code or circle.code,
            payload.name or circle.name,
            exclude_id=circle.id,
        )
        if duplicate_error:
            return duplicate_error
    if payload.code == circle.code and payload.name == circle.name:
        return ErrorResponse(
            code=400,
            message="No changes detected.",
            success=False,
        )
    if payload.code:
        circle.code = payload.code
    if payload.name:
        circle.name = payload.name
    db.commit()
    db.refresh(circle)
    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == circle.added_by)
        .first()
    )
    created_by = {
        "id": circle.added_by,
        "name": employee.short_name if employee else None,
    }
    response = CircleResponse.model_validate(
        {**circle.__dict__, "created_by": created_by}
    )
    return SuccessResponse(
        code=200,
        message="Circle updated successfully.",
        data=response,
        success=True,
    )


def delete_circle(*, db: Session, employees_db: Session, current_user, circle_id: int):
    """
    Delete a circle from the database.
    """
    circle = (
        db.query(Circle).filter(Circle.id == circle_id, Circle.is_active == 1).first()
    )
    if not circle:
        return ErrorResponse(
            code=404,
            message="Circle not found.",
            success=False,
        )
    # Check if circle is associated with any active project_circle
    associated_project_circle = (
        db.query(ProjectCircle)
        .filter(ProjectCircle.circle_id == circle_id, ProjectCircle.is_active == 1)
        .first()
    )
    if associated_project_circle:
        return ErrorResponse(
            code=400,
            message="Circle cannot be deleted as it is associated with one or more active projects.",
            success=False,
        )
    # Check if circle is associated with any active site
    from app.models.model import Site  # Import here to avoid circular import

    associated_site = (
        db.query(Site).filter(Site.circle_id == circle_id, Site.is_active == 1).first()
    )
    if associated_site:
        return ErrorResponse(
            code=400,
            message="Circle cannot be deleted as it is associated with one or more active sites.",
            success=False,
        )
    circle.is_active = 0
    db.commit()
    db.refresh(circle)
    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == circle.added_by)
        .first()
    )
    created_by = {
        "id": circle.added_by,
        "name": employee.short_name if employee else None,
    }
    response = CircleResponse.model_validate(
        {**circle.__dict__, "created_by": created_by}
    )
    return SuccessResponse(
        code=200,
        message="Circle deleted successfully.",
        data=response,
        success=True,
    )


def get_duplicate_circle(db: Session, code: str, name: str, exclude_id: int = None):
    """
    Returns an ErrorResponse if a circle with the same code or name exists
    (excluding a specific id if provided), else None.
    """
    # Case-insensitive duplicate check for code and name
    query = db.query(Circle).filter(
        ((Circle.code.ilike(code)) | (Circle.name.ilike(name))), Circle.is_active == 1
    )
    if exclude_id is not None:
        query = query.filter(Circle.id != exclude_id)

    existing_circle = query.first()

    if existing_circle:
        # Compare lowercased values to ensure case-insensitive match
        if existing_circle.code.lower() == code.lower():
            return ErrorResponse(
                code=400,
                message="Circle with the given code already exists.",
                success=False,
            )
        else:
            return ErrorResponse(
                code=400,
                message="Circle with the given name already exists.",
                success=False,
            )
    return None


def get_circles_by_project_id(
    *,
    db: Session,
    current_user: dict,
    project_id: int,
    filters: dict = None,
):
    """
    Fetch all active circles linked to a given project ID, with optional search and is_active filter.
    """
    search = None
    is_active = 1
    if filters:
        search = filters.get("search")
        if filters.get("is_active") is not None:
            is_active = filters.get("is_active")

    query = db.query(Circle)
    query = query.join(ProjectCircle, ProjectCircle.circle_id == Circle.id)
    query = query.filter(ProjectCircle.project_id == project_id, ProjectCircle.is_active == 1)
    if is_active is not None:
        query = query.filter(Circle.is_active == is_active)
    if search:
        query = search_filter(query, search, Circle.code, Circle.name)
    results = query.order_by(Circle.created_at.desc()).all()

    if not results:
        return ErrorResponse(
            code=400,
            message="No circle associated with this project.",
            data=None,
            success=False,
        )

    circle_list = [
        {
            "id": circle.id,
            "code": circle.code,
            "name": circle.name,
        }
        for circle in results
    ]

    return SuccessResponse(
        code=200,
        message="Circles fetched successfully.",
        data=circle_list,
        success=True,
    )



from app.schemas.projects import UtilsFilter
from app.utils.utils import search_filter

def get_employees_by_circle_code(
    *, db: Session, projects_db: Session, circle_code: str, filters: UtilsFilter = None
):
    """
    Returns a SuccessResponse with the list of employees for a given circle_code, supporting is_active and search (on name).
    """
    # 1. Find the circle by code
    from app.models.model import Circle  # Import here to avoid circular import

    circle = (
        projects_db.query(Circle)
        .filter(Circle.code == circle_code, Circle.is_active == 1)
        .first()
    )
    if not circle:
        return ErrorResponse(
            code=404,
            message="Circle not found.",
            data=None,
            success=False,
        )

    # 2. Find employees with this circle_id
    query = (
        db.query(Employee)
        .join(
            EmployeeJobDetail,
            Employee.employee_id == EmployeeJobDetail.employee_id,
        )
        .filter(EmployeeJobDetail.circle_id == circle.id)
    )
    if filters:
        if filters.is_active is not None:
            query = query.filter(Employee.is_active == filters.is_active)
        else:
            query = query.filter(Employee.is_active == 1)
        if filters.search:
            query = search_filter(query, filters.search, Employee.short_name)
    else:
        query = query.filter(Employee.is_active == 1)
    employees = query.all()

    if not employees:
        return ErrorResponse(
            code=404,
            message="No employees found for this circle.",
            data=None,
            success=False,
        )

    employee_list = [
        {
            "id": emp.employee_id,
            "code": emp.employee_code,
            "name": emp.short_name,
            "email": emp.email,
        }
        for emp in employees
    ]

    return SuccessResponse(
        code=200,
        message="Employees fetched successfully.",
        data=employee_list,
        success=True,
    )
