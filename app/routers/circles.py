from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.circles import (
    create_circle,
    delete_circle,
    get_all_circles,
    get_circle_by_id,
    get_employees_by_circle_code,
    update_circle,
)
from app.database.sqlalchemy_models import get_employees_db, get_projects_db
from app.schemas.projects import UtilsFilter
from app.schemas.circles import CircleCreate, CircleFilters, CircleUpdate
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


@router.get("/all", response_model=SuccessResponse)
def get_all_circles_route(
    filters: CircleFilters = Depends(),
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("circle", "view")),
):
    if not current_user.data:
        return current_user
    return get_all_circles(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        filters=filters.dict(),
    )


@router.get("/{id:int}", response_model=SuccessResponse)
def get_circle_by_id_route(
    id,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("circle", "view")),
):
    if not current_user.data:
        return current_user
    return get_circle_by_id(
        db=db, employees_db=employees_db, current_user=current_user.data, circle_id=id
    )


@router.post("/create", response_model=SuccessResponse)
def create_circle_route(
    payload: CircleCreate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("circle", "create")),
):
    if not current_user.data:
        return current_user
    return create_circle(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.put("/{id:int}", response_model=SuccessResponse)
def update_circle_route(
    id,
    payload: CircleUpdate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("circle", "edit")),
):
    if not current_user.data:
        return current_user
    return update_circle(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        circle_id=id,
    )


@router.delete("/{id:int}", response_model=SuccessResponse)
def delete_circle_route(
    id,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("circle", "delete")),
):
    if not current_user.data:
        return current_user
    return delete_circle(
        db=db, employees_db=employees_db, current_user=current_user.data, circle_id=id
    )


@router.get("/employee", response_model=SuccessResponse)
def get_employees_by_circle_route(
    code: str,
    employee_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    filters: UtilsFilter = Depends(),
    permission: None = Depends(require_permission("circle", "view")),
):
    """
    Returns the list of employees for the given circle code.
    """
    if not current_user.data:
        return current_user

    return get_employees_by_circle_code(
        db=employee_db,
        projects_db=projects_db,
        circle_code=code,
        filters=filters
    )
