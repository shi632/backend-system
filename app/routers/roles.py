from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.roles import create_role, get_all_roles, get_specific_role
from app.database.sqlalchemy_models import get_employees_db, get_roles_db
from app.models.model import Role, RolePermission
from app.schemas.roles import RoleCreate, RoleDelete, RoleFilters, RoleUpdate
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import ErrorResponse, SuccessResponse

router = APIRouter()


@router.post("/create-role", response_model=SuccessResponse)
def create_role_api(
    role_data: RoleCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_roles_db),
    employees_db: Session = Depends(get_employees_db),
    permission: None = Depends(require_permission("role", "create")),
):
    if not current_user.data:
        return current_user

    return create_role(
        db=db,
        employees_db=employees_db,
        role_data=role_data,
        current_user=current_user.data,
    )


@router.get("/get-roles", response_model=SuccessResponse)
def get_roles(
    filters: RoleFilters = Depends(),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_roles_db),
    employees_db: Session = Depends(get_employees_db),
    permission: None = Depends(require_permission("role", "view")),
):
    if not current_user.data:
        return current_user
    return get_all_roles(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        filters=filters.dict(),
    )


@router.get("/get-role/{role_id}", response_model=SuccessResponse)
def get_role_by_id(
    role_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_roles_db),
    permission: None = Depends(require_permission("role", "view")),
):
    if not current_user.data:
        return current_user

    return get_specific_role(db=db, current_user=current_user, role_id=role_id)


@router.put("/{role_id:int}", response_model=SuccessResponse)
def update_role_api(
    role_id: int,
    role_data: RoleUpdate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_roles_db),
    employees_db: Session = Depends(get_employees_db),
    permission: None = Depends(require_permission("role", "edit")),
):
    if not current_user.data:
        return current_user
    from app.crud.roles import update_role

    return update_role(
        db=db,
        employees_db=employees_db,
        role_id=role_id,
        role_data=role_data,
        current_user=current_user.data,
    )


@router.delete("/delete-roles", response_model=SuccessResponse)
def delete_roles(
    request: RoleDelete,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_roles_db),
    permission: None = Depends(require_permission("role", "delete")),
):
    if not current_user.data:
        return current_user

    role_ids = request.role_id
    roles = db.query(Role).filter(Role.id.in_(role_ids), Role.is_active == 1).all()

    if not roles:
        return ErrorResponse(code=404, message="Invalid role id")

    # Check if any role is assigned to an employee (active EmployeeRole)
    from app.models.model import EmployeeRole

    assigned_role = (
        db.query(EmployeeRole)
        .filter(EmployeeRole.role_id.in_(role_ids), EmployeeRole.is_active == 1)
        .first()
    )
    if assigned_role:
        return ErrorResponse(
            code=400,
            message="Cannot delete role(s) as they are assigned to one or more employees.",
            success=False,
        )

    # Soft delete roles
    affected_roles = (
        db.query(Role)
        .filter(Role.id.in_(role_ids))
        .update({Role.is_active: 0}, synchronize_session=False)
    )

    # Soft delete role-feature-permission mappings
    db.query(RolePermission).filter(RolePermission.role_id.in_(role_ids)).update(
        {RolePermission.is_active: 0}, synchronize_session=False
    )

    db.commit()  # Commit the changes

    if affected_roles == 0:
        return ErrorResponse(code=500, message="Failed to delete roles")

    text = "Roles" if len(role_ids) > 1 else "Role"

    return SuccessResponse(
        code=200,
        message=f"{text} deleted successfully",
        data=None,
    )
