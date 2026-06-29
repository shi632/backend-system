from typing import List

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import Activity, Employee

# from app.models.model import ProjectType, ProjectTypeActivity
from app.schemas.activities import ActivityCreate, ActivityResponse, ActivityUpdate
from app.utils.response import AddedByResponse, ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def create_activity(
    *, payload: List[ActivityCreate], db: Session, employees_db: Session, current_user
):
    created_activities = []

    if not payload:
        return ErrorResponse(
            code=400,
            message="No activities provided in request.",
            success=False,
        )

    # Collect all names (case-insensitive) to check for duplicates in DB and in payload
    input_names = [a.name.strip().lower() for a in payload]
    if len(set(input_names)) != len(input_names):
        return ErrorResponse(
            code=400,
            message="Duplicate activity names in request.",
            success=False,
        )

    # Check for existing activities in DB
    existing_activities = (
        db.query(Activity)
        .filter(func.lower(Activity.name).in_(input_names), Activity.is_active == 1)
        .all()
    )
    existing_names = {a.name.lower() for a in existing_activities}
    if existing_names:
        return ErrorResponse(
            code=400,
            message=f"Activity(s) with the same name already exist: {', '.join(existing_names)}.",
            success=False,
        )

    # Create new activities
    for a in payload:
        activity_id = generate_random_digit_id(employees_db)
        new_activity = Activity(
            id=activity_id,
            name=a.name,
            is_active=1,
            added_by=current_user["employee_id"],
        )
        db.add(new_activity)
        db.flush()  # Don't commit yet, so we can bulk commit at the end
        db.refresh(new_activity)
        created_activities.append(
            ActivityResponse.model_validate(
                {
                    **new_activity.__dict__,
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
        message="Activities created successfully.",
        data=created_activities,
        success=True,
    )


def get_all_activities(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    is_active: int = None,
    page: int = None,
    page_size: int = None,
):
    activity_query = db.query(Activity)
    if is_active is not None:
        activity_query = activity_query.filter(Activity.is_active == is_active)
    total_count = db.query(Activity).count()
    total_records = activity_query.count()

    if page is not None and page_size is not None:
        total_pages = (total_records + page_size - 1) // page_size
        offset = (page - 1) * page_size
        activities = (
            activity_query.order_by(Activity.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )
    else:
        activities = activity_query.order_by(Activity.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = total_records

    # Manual join: fetch all added_by IDs, then fetch employees in one query
    added_by_ids = list({a.added_by for a in activities})
    employees_map = {}
    if added_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(added_by_ids))
            .all()
        )
        employees_map = {e.employee_id: e.short_name for e in employees}
    response = [
        ActivityResponse.model_validate(
            {
                **a.__dict__,
                "created_by": AddedByResponse(
                    id=a.added_by, name=employees_map.get(a.added_by)
                ),
            }
        )
        for a in activities
    ]
    return SuccessResponse(
        code=200,
        message="Activities fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": total_records,
            "total_pages": total_pages,
            "activities": response,
        },
        success=True,
    )


def get_activity_by_id(
    *, db: Session, employees_db: Session, current_user, activity_id: int
):
    a = (
        db.query(Activity)
        .filter(Activity.id == activity_id, Activity.is_active == 1)
        .first()
    )
    if not a:
        return ErrorResponse(
            code=404,
            message="Activity not found.",
            success=False,
        )
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == a.added_by)
        .first()
    )
    added_by = AddedByResponse(
        id=a.added_by, name=employee.short_name if employee else None
    )
    response = ActivityResponse.model_validate({**a.__dict__, "created_by": added_by})
    return SuccessResponse(
        code=200,
        message="Activity fetched successfully.",
        data=response,
        success=True,
    )


def update_activity(
    *,
    payload: ActivityUpdate,
    db: Session,
    employees_db: Session,
    current_user,
    activity_id: int,
):
    a = (
        db.query(Activity)
        .filter(Activity.id == activity_id, Activity.is_active == 1)
        .first()
    )
    if not a:
        return ErrorResponse(
            code=404,
            message="Activity not found.",
            success=False,
        )
    # Check for duplicate name (excluding current)
    existing_activity = (
        db.query(Activity)
        .filter(
            func.lower(Activity.name) == payload.name.lower(),
            Activity.id != activity_id,
            Activity.is_active == 1,
        )
        .first()
    )
    if existing_activity:
        return ErrorResponse(
            code=400,
            message="Another activity with the same name already exists.",
            success=False,
        )
    if a.name == payload.name:
        return ErrorResponse(
            code=400,
            message="No changes detected.",
            success=False,
        )
    a.name = payload.name
    db.commit()
    db.refresh(a)

    response = ActivityResponse.model_validate({**a.__dict__, "created_by": None})
    return SuccessResponse(
        code=200,
        message="Activity updated successfully.",
        data=response,
        success=True,
    )


def delete_activity(
    *, db: Session, employees_db: Session, current_user, activity_id: int
):
    a = (
        db.query(Activity)
        .filter(Activity.id == activity_id, Activity.is_active == 1)
        .first()
    )
    if not a:
        return ErrorResponse(
            code=404,
            message="Activity not found.",
            success=False,
        )
    a.is_active = 0
    db.commit()
    db.refresh(a)

    response = ActivityResponse.model_validate({**a.__dict__, "created_by": None})
    return SuccessResponse(
        code=200,
        message="Activity deleted successfully.",
        data=response,
        success=True,
    )


# def get_activities_by_project_and_type(
#     *,
#     db: Session,
#     project_id: int,
#     type_id: int,
# ):
#     # 1. Find the ProjectType row for this project and type
#     project_type = (
#         db.query(ProjectType)
#         .filter(
#             ProjectType.project_id == project_id,
#             ProjectType.type_id == type_id,
#             ProjectType.is_active == 1,
#         )
#         .first()
#     )
#     if not project_type:
#         return ErrorResponse(
#             code=404,
#             message="No type found for the specified project.",
#             success=False,
#         )

#     # 2. Join ProjectTypeActivity and Activity in one query
#     activities = (
#         db.query(Activity)
#         .join(ProjectTypeActivity, ProjectTypeActivity.activity_id == Activity.id)
#         .filter(
#             ProjectTypeActivity.project_type_id == project_type.id,
#             ProjectTypeActivity.is_active == 1,
#             Activity.is_active == 1,
#         )
#         .order_by(Activity.created_at.desc())
#         .all()
#     )

#     if not activities:
#         return ErrorResponse(
#             code=404,
#             message="No activities found for the specified project and type.",
#             success=False,
#         )

#     response = [{"id": a.id, "name": a.name} for a in activities]
#     return SuccessResponse(
#         code=200,
#         message="Activities fetched successfully.",
#         data=response,
#         success=True,
#     )


def get_activities_by_po_and_type(
    *,
    db: Session,
    po_id: int,
    type_id: int,
    current_user: dict,
):
    """
    Fetch all active activities linked to a given purchase order and type.
    """
    from app.models.model import Activity, POType, POTypeActivity

    # First, get all POType ids for this purchase order and type
    po_type = (
        db.query(POType)
        .filter(
            POType.purchase_order_id == po_id,
            POType.type_id == type_id,
            POType.is_active == 1,
        )
        .first()
    )
    if not po_type:
        return ErrorResponse(
            code=404,
            message="No POType found for the specified purchase order and type.",
            success=False,
        )

    # Then, get all POTypeActivity for this POType. Return rows joined with
    # the activity master so the frontend gets both the underlying
    # `activity_id` (for display) and the `po_activity_id` (the
    # `po_type_activities.id` it must send back in the budget upsert).
    rows = (
        db.query(
            POTypeActivity.id.label("po_activity_id"),
            Activity.id.label("activity_id"),
            Activity.name.label("activity_name"),
            POTypeActivity.amount,
        )
        .join(POTypeActivity, POTypeActivity.activity_id == Activity.id)
        .filter(
            POTypeActivity.po_type_id == po_type.id,
            POTypeActivity.is_active == 1,
            Activity.is_active == 1,
        )
        .order_by(Activity.created_at.desc())
        .all()
    )

    if not rows:
        return ErrorResponse(
            code=404,
            message="No activities found for the specified purchase order and type.",
            success=False,
        )

    response = [
        {
            "id": r.activity_id,
            "po_activity_id": r.po_activity_id,
            "name": r.activity_name,
            "amount": r.amount,
        }
        for r in rows
    ]
    return SuccessResponse(
        code=200,
        message="Activities fetched successfully.",
        data=response,
        success=True,
    )
