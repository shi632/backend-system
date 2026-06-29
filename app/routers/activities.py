from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.activities import (  # get_activities_by_project_and_type,
    create_activity,
    delete_activity,
    get_activities_by_po_and_type,
    get_activity_by_id,
    get_all_activities,
    update_activity,
)
from app.database.sqlalchemy_models import get_employees_db, get_projects_db
from app.schemas.activities import ActivityCreate, ActivityUpdate
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


@router.post("/create", response_model=SuccessResponse)
def create_activity_route(
    payload: List[ActivityCreate],
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "create")),
):
    return create_activity(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/all", response_model=SuccessResponse)
def get_all_activities_route(
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    page: int = None,
    page_size: int = None,
    is_active: int = None,
    permission: None = Depends(require_permission("Type Activity", "view")),
):
    return get_all_activities(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        is_active=is_active,
        page=page,
        page_size=page_size,
    )


@router.get("/{id:int}", response_model=SuccessResponse)
def get_activity_by_id_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "view")),
):
    return get_activity_by_id(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        activity_id=id,
    )


@router.put("/{id:int}", response_model=SuccessResponse)
def update_activity_route(
    id: int,
    payload: ActivityUpdate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "edit")),
):
    return update_activity(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        activity_id=id,
    )


@router.delete("/{id:int}", response_model=SuccessResponse)
def delete_activity_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "delete")),
):
    return delete_activity(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        activity_id=id,
    )


# @router.get("/project-type", response_model=SuccessResponse)
# def get_activities_by_project_and_type_route(
#     project_id: int = Query(...),
#     type_id: int = Query(...),
#     db: Session = Depends(get_projects_db),
# ):
#     return get_activities_by_project_and_type(
#         db=db,
#         project_id=project_id,
#         type_id=type_id,
#     )


@router.get("/po-type", response_model=SuccessResponse)
def get_activities_by_po_and_type_route(
    po_id: int,
    type_id: int,
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "view")),
):
    if not current_user.data:
        return current_user
    return get_activities_by_po_and_type(
        db=db,
        po_id=po_id,
        type_id=type_id,
        current_user=current_user.data,
    )
