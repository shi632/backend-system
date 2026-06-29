from collections import defaultdict

from fastapi import Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.sqlalchemy_models import get_roles_db
from app.models.model import AccessLevel, EmployeeRole, Feature, RolePermission
from app.utils.authentication import get_current_user


def get_role_features_with_access(*, db: Session, role_id: int):
    """
    Fetches features and access levels associated with a role.
    """
    results = (
        db.query(
            RolePermission.feature_id,
            Feature.feature_name.label("feature_name"),
            AccessLevel.id.label("access_level_id"),
            AccessLevel.access_level.label("access_level_name"),
        )
        .join(Feature, RolePermission.feature_id == Feature.id)
        .join(AccessLevel, RolePermission.access_id == AccessLevel.id)
        .filter(
            RolePermission.role_id == role_id,
            RolePermission.is_active == 1,
            Feature.is_active == 1,
            AccessLevel.is_active == 1,
        )
        .all()
    )

    feature_map = defaultdict(
        lambda: {"feature_id": None, "feature_name": None, "access_levels": []}
    )
    for feature_id, feature_name, access_level_id, access_level_name in results:
        feature_entry = feature_map[feature_id]
        feature_entry["feature_id"] = feature_id
        feature_entry["feature_name"] = feature_name
        feature_entry["access_levels"].append(
            {"access_id": access_level_id, "access": access_level_name}
        )

    return list(feature_map.values())


def has_permission(
    db: Session, user: dict, feature_name: str, access_level: str
) -> bool:
    """
    Checks if the user's active role has the required feature and access level.
    """
    # 1. Get user's active role
    employee_id = user.get("employee_id")
    if not employee_id:
        return False
    role = (
        db.query(EmployeeRole)
        .filter(EmployeeRole.employee_id == employee_id, EmployeeRole.is_active == 1)
        .first()
    )

    if not role:
        return False
    # 2. Get feature and access level IDs (case-insensitive)
    feature = (
        db.query(Feature)
        .filter(
            func.lower(Feature.feature_name) == feature_name.lower(),
            Feature.is_active == 1,
        )
        .first()
    )
    access = (
        db.query(AccessLevel)
        .filter(
            func.lower(AccessLevel.access_level) == access_level.lower(),
            AccessLevel.is_active == 1,
        )
        .first()
    )

    if not feature or not access:
        return False
    # 3. Check if role has permission
    perm = (
        db.query(RolePermission)
        .filter(
            RolePermission.role_id == role.role_id,
            RolePermission.feature_id == feature.id,
            RolePermission.access_id == access.id,
            RolePermission.is_active == 1,
        )
        .first()
    )
    return perm is not None


def get_user_feature_codes(
    db: Session, user: dict, access_level: str = "View"
) -> set[str]:
    """Return the set of ``feature_code`` strings the user holds at
    ``access_level`` (case-insensitive) via their active role.

    Used by handlers that render many sections in one response (e.g. the
    dashboard pending-approvals tile) and need to mark each section as
    visible/hidden without making one permission check per section.

    Returns an empty set if the user has no active role or no matching
    grants.
    """
    employee_id = user.get("employee_id") if user else None
    if not employee_id:
        return set()

    role = (
        db.query(EmployeeRole)
        .filter(
            EmployeeRole.employee_id == employee_id,
            EmployeeRole.is_active == 1,
        )
        .first()
    )
    if not role:
        return set()

    rows = (
        db.query(Feature.feature_code)
        .join(RolePermission, RolePermission.feature_id == Feature.id)
        .join(AccessLevel, RolePermission.access_id == AccessLevel.id)
        .filter(
            RolePermission.role_id == role.role_id,
            RolePermission.is_active == 1,
            Feature.is_active == 1,
            AccessLevel.is_active == 1,
            func.lower(AccessLevel.access_level) == access_level.lower(),
        )
        .all()
    )
    return {code for (code,) in rows if code}


def require_permission(feature_name: str, access_level: str):
    """
    FastAPI dependency to enforce permission on a route.
    Usage: Depends(require_permission("project", "delete"))
    """

    def dependency(
        current_user: dict = Depends(get_current_user),
        db: Session = Depends(get_roles_db),
    ):
        if not current_user.data:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
            )
        if not has_permission(db, current_user.data, feature_name, access_level):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not authorized to perform this action.",
            )

    return dependency
