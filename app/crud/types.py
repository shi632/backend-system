from typing import List

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import Employee, Type

# from app.models.model import ProjectType
from app.schemas.types import TypeCreate, TypeResponse, TypeUpdate
from app.utils.response import AddedByResponse, ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id, search_filter


def create_type(
    *, payload: List[TypeCreate], db: Session, employees_db: Session, current_user
):
    created_types = []

    # Collect all names (case-insensitive) to check for duplicates in DB and in payload
    input_names = [t.name.strip().lower() for t in payload]
    if len(set(input_names)) != len(input_names):
        return ErrorResponse(
            code=400,
            message="Duplicate type names in request.",
            success=False,
        )

    # Check for existing types in DB
    existing_types = (
        db.query(Type)
        .filter(func.lower(Type.name).in_(input_names), Type.is_active == 1)
        .all()
    )
    existing_names = {t.name.lower() for t in existing_types}
    if existing_names:
        return ErrorResponse(
            code=400,
            message=f"Type(s) with the same name already exist: {', '.join(existing_names)}.",
            success=False,
        )

    # Create new types
    for t in payload:
        type_id = generate_random_digit_id(employees_db)
        new_type = Type(
            id=type_id,
            name=t.name,
            is_active=1,
            added_by=current_user["employee_id"],
        )
        db.add(new_type)
        db.flush()  # Don't commit yet, so we can bulk commit at the end
        db.refresh(new_type)
        created_types.append(
            TypeResponse.model_validate(
                {
                    **new_type.__dict__,
                    "created_by": AddedByResponse(
                        id=current_user["employee_id"],
                        name=current_user.get("name"),
                    ),
                }
            )
        )
    db.commit()
    return SuccessResponse(
        code=201,
        message="Types created successfully.",
        data=created_types,
        success=True,
    )


def get_all_types(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    filters: dict,
):
    # Extract filter parameters
    is_active = filters.get("is_active")
    search = filters.get("search")
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)
    
    type_query = db.query(Type)
    if is_active is not None:
        type_query = type_query.filter(Type.is_active == is_active)
    
    # --- Search filter (partial match on type name) ---
    type_query = search_filter(type_query, search, Type.name)
    
    total_count = db.query(Type).count()
    total_records = type_query.count()

    # --- Pagination logic with is_all ---
    if is_all:
        types = type_query.order_by(Type.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(types)
    else:
        # If page and page_size are provided, paginate; else return all
        if page is not None and page_size is not None:
            if page < 1:
                page = 1
            offset = (page - 1) * page_size
            types = (
                type_query.order_by(Type.created_at.desc())
                .offset(offset)
                .limit(page_size)
                .all()
            )
            total_pages = (total_records + page_size - 1) // page_size
        else:
            types = type_query.order_by(Type.created_at.desc()).all()
            total_pages = 1
            page = 1
            page_size = total_records

    # Manual join: fetch all added_by IDs, then fetch employees in one query
    added_by_ids = list({t.added_by for t in types})
    employees_map = {}
    if added_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(added_by_ids))
            .all()
        )
        employees_map = {e.employee_id: e.short_name for e in employees}
    response = [
        TypeResponse.model_validate(
            {
                **t.__dict__,
                "created_by": AddedByResponse(
                    id=t.added_by, name=employees_map.get(t.added_by)
                ),
            }
        )
        for t in types
    ]
    return SuccessResponse(
        code=200,
        message="Types fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": total_records,
            "total_pages": total_pages,
            "types": response,
        },
        success=True,
    )


def get_type_by_id(*, db: Session, employees_db: Session, current_user, type_id: int):
    # Fetch the type from project_db
    t = db.query(Type).filter(Type.id == type_id, Type.is_active == 1).first()
    if not t:
        return ErrorResponse(
            code=404,
            message="Type not found.",
            success=False,
        )

    # Fetch added_by employee from employees_db
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == t.added_by)
        .first()
    )
    added_by = AddedByResponse(
        id=t.added_by, name=employee.short_name if employee else None
    )
    response = TypeResponse.model_validate({**t.__dict__, "created_by": added_by})
    return SuccessResponse(
        code=200,
        message="Type fetched successfully.",
        data=response,
        success=True,
    )


def update_type(
    *,
    payload: TypeUpdate,
    db: Session,
    employee_db: Session,
    current_user,
    type_id: int,
):
    t = db.query(Type).filter(Type.id == type_id, Type.is_active == 1).first()
    if not t:
        return ErrorResponse(
            code=404,
            message="Type not found.",
            success=False,
        )
    # Check for duplicate name (excluding current)
    existing_type = (
        db.query(Type)
        .filter(
            func.lower(Type.name) == payload.name.lower(),
            Type.id != type_id,
            Type.is_active == 1,
        )
        .first()
    )
    if existing_type:
        return ErrorResponse(
            code=400,
            message="Another type with the same name already exists.",
            success=False,
        )
    if t.name == payload.name:
        return ErrorResponse(
            code=400,
            message="No changes detected.",
            success=False,
        )
    t.name = payload.name

    db.commit()
    db.refresh(t)
    response = TypeResponse.model_validate({**t.__dict__, "created_by": None})

    return SuccessResponse(
        code=200,
        message="Type updated successfully.",
        data=response,
        success=True,
    )


def delete_type(*, db: Session, current_user, type_id: int):
    t = db.query(Type).filter(Type.id == type_id, Type.is_active == 1).first()
    if not t:
        return ErrorResponse(
            code=404,
            message="Type not found.",
            success=False,
        )
    t.is_active = 0
    db.commit()
    db.refresh(t)

    response = TypeResponse.model_validate({**t.__dict__, "created_by": None})
    return SuccessResponse(
        code=200,
        message="Type deleted successfully.",
        data=response,
        success=True,
    )


# def get_types_by_project_id(
#     *,
#     db: Session,
#     current_user: dict,
#     project_id: int,
# ):
#     """
#     Fetch all active types linked to a given project ID.
#     """

#     # Fetch active types associated with project
#     results = (
#         db.query(Type)
#         .join(ProjectType, ProjectType.type_id == Type.id)
#         .filter(
#             ProjectType.project_id == project_id,
#             ProjectType.is_active == 1,
#             Type.is_active == 1,
#         )
#         .order_by(Type.created_at.desc())
#         .all()
#     )

#     if not results:
#         return ErrorResponse(
#             code=404,
#             message="No types found for the specified project.",
#             success=False,
#         )

#     type_list = [
#         {
#             "id": types.id,
#             "name": types.name,
#         }
#         for types in results
#     ]

#     return SuccessResponse(
#         code=200,
#         message="Types fetched successfully.",
#         data=type_list,
#         success=True,
#     )


def get_types_by_po_id(
    *,
    db: Session,
    current_user: dict,
    po_id: int,
    filters: dict = None,
):
    """
    Fetch all active types linked to a given purchase order ID, including their activities.
    """
    from app.models.model import Activity, POType, POTypeActivity, Type

    search = None
    is_active = None
    if filters:
        # Support both dict and Pydantic model (UtilsFilter)
        if hasattr(filters, "dict"):
            filters_dict = filters.dict()
            search = filters_dict.get("search")
            is_active = filters_dict.get("is_active")
        else:
            search = filters.get("search")
            is_active = filters.get("is_active")

    # Get all POType rows for this purchase order
    po_types = (
        db.query(POType)
        .filter(
            POType.purchase_order_id == po_id,
            POType.is_active == 1,
        )
        .all()
    )
    if not po_types:
        return SuccessResponse(
            code=200,
            message="No types found for the specified purchase order.",
            data=[],
        )

    type_ids = [pt.type_id for pt in po_types]
    po_type_id_map = {pt.type_id: pt.id for pt in po_types}

    query = db.query(Type).filter(Type.id.in_(type_ids), Type.is_active == 1)
    if is_active is not None:
        query = query.filter(Type.is_active == is_active)
    if search:
        query = search_filter(query, search, Type.name)
    results = query.order_by(Type.created_at.desc()).all()

    if not results:
        return SuccessResponse(
            code=200,
            message="No types found for the specified purchase order.",
            data=[],
        )

    # Fetch activities for each po_type_id
    activity_map = {}
    po_type_ids = list(po_type_id_map.values())
    if po_type_ids:
        po_type_activities = (
            db.query(POTypeActivity)
            .filter(
                POTypeActivity.po_type_id.in_(po_type_ids),
                POTypeActivity.is_active == 1,
            )
            .all()
        )
        activity_ids = [pta.activity_id for pta in po_type_activities]
        activities = (
            db.query(Activity)
            .filter(Activity.id.in_(activity_ids), Activity.is_active == 1)
            .all()
        )
        activity_obj_map = {a.id: a for a in activities}
        for pta in po_type_activities:
            if pta.po_type_id not in activity_map:
                activity_map[pta.po_type_id] = []
            act = activity_obj_map.get(pta.activity_id)
            if act:
                activity_map[pta.po_type_id].append({"id": act.id, "name": act.name})

    type_list = []
    for t in results:
        po_type_id = po_type_id_map.get(t.id)
        activities = activity_map.get(po_type_id, [])
        type_list.append({"id": t.id, "name": t.name, "activities": activities})

    return SuccessResponse(
        code=200,
        message="Types fetched successfully.",
        data=type_list,
        success=True,
    )
