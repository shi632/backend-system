from app.schemas.projects import UtilsFilter
from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.types import (  # get_types_by_project_id,
    create_type,
    delete_type,
    get_all_types,
    get_type_by_id,
    get_types_by_po_id,
    update_type,
)
from app.database.sqlalchemy_models import get_employees_db, get_projects_db
from app.schemas.types import TypeCreate, TypeFilters
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


@router.post("/create", response_model=SuccessResponse)
def create_type_route(
    payload: List[TypeCreate],
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "create")),
):
    return create_type(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/all", response_model=SuccessResponse)
def get_all_types_route(
    filters: TypeFilters = Depends(),
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "view")),
):
    return get_all_types(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        filters=filters.dict(),
    )


@router.get("/{id:int}", response_model=SuccessResponse)
def get_type_by_id_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "view")),
):
    return get_type_by_id(
        db=db, employees_db=employees_db, current_user=current_user.data, type_id=id
    )


@router.put("/{id:int}", response_model=SuccessResponse)
def update_type_route(
    id: int,
    payload: TypeCreate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "edit")),
):
    return update_type(
        payload=payload,
        db=db,
        employee_db=employees_db,
        current_user=current_user.data,
        type_id=id,
    )


@router.delete("/{id:int}", response_model=SuccessResponse)
def delete_type_route(
    id: int,
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "delete")),
):
    return delete_type(db=db, current_user=current_user.data, type_id=id)


# @router.get("/project/{project_id:int}", response_model=SuccessResponse)
# def get_types_by_project_id_route(
#     project_id: int,
#     db: Session = Depends(get_projects_db),
#     current_user: dict = Depends(get_current_user),
#     permission: None = Depends(require_permission("Type Activity", "view")),
# ):
#     if not current_user.data:
#         return current_user
#     return get_types_by_project_id(
#         db=db,
#         current_user=current_user.data,
#         project_id=project_id,
#     )


@router.get("/po/{po_id:int}", response_model=SuccessResponse)
def get_types_by_po_id_route(
    po_id: int,
    filters: UtilsFilter = Depends(),
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Type Activity", "view")),
):
    if not current_user.data:
        return current_user
    return get_types_by_po_id(
        db=db,
        current_user=current_user.data,
        po_id=po_id,
        filters=filters,
    )
