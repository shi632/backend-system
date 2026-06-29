from sqlalchemy.orm import Session

from app.models.model import AccessLevel, Employee, Feature, Role, RolePermission
from app.schemas.features import FeatureCreate
from app.schemas.roles import RoleCreate
from app.utils.permissions import get_role_features_with_access
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id

# All functions that accept db: Session should expect a session from get_roles_db
# (No change needed in function signatures, just document expectation)


def create_role(
    *, db: Session, employees_db: Session, role_data: RoleCreate, current_user
):
    """
    Creates a role and assigns multiple features with their respective
    permission levels.
    Each feature can have multiple permission levels.
    """
    role_name = role_data.role_name
    user_id = current_user["employee_id"]

    # Check for duplicate role
    existing_role = (
        db.query(Role).filter(Role.role_name == role_name, Role.is_active == 1).first()
    )
    if existing_role:
        return ErrorResponse(code=400, message=f"Role '{role_name}' already exists.")

    unique_role_id = generate_random_digit_id(employees_db)

    # Prepare role-feature-permission mappings
    features = role_data.features

    role_feature_mappings = []
    if features:
        for feature_permission in features:
            feature = (
                db.query(Feature)
                .filter(Feature.id == feature_permission.feature_id)
                .first()
            )

            if not feature:
                return ErrorResponse(
                    code=404,
                    message=f"Feature with ID {feature_permission.feature_id} does not exist.",
                )

            access_ids = [
                aid for feature in features for aid in feature.access_level_id
            ]

            # Query DB to find existing IDs
            existing_ids = (
                db.query(AccessLevel.id).filter(AccessLevel.id.in_(access_ids)).all()
            )
            existing_ids = set(i[0] for i in existing_ids)

            missing_ids = [aid for aid in access_ids if aid not in existing_ids]

            if missing_ids:
                return ErrorResponse(
                    code=400, message=f"Invalid access_level_ids: {missing_ids}"
                )

            for permission_level in feature_permission.access_level_id:
                mapping = RolePermission(
                    id=generate_random_digit_id(employees_db),
                    role_id=unique_role_id,
                    feature_id=feature.id,
                    access_id=permission_level,
                    assigned_by=user_id,
                )
                role_feature_mappings.append(mapping)

    # Create the new role
    new_role = Role(
        id=unique_role_id,
        description=role_data.description,
        role_name=role_name,
        created_by=user_id,
    )
    db.add(new_role)
    db.commit()
    db.refresh(new_role)

    # Insert mappings into role_feature_permissions table
    if role_feature_mappings:
        # db.execute(RolePermission.add().values(role_feature_mappings))
        db.add_all(role_feature_mappings)
        db.commit()

    permissions = get_role_features_with_access(db=db, role_id=new_role.id)

    return SuccessResponse(
        code=200,
        message="Role created successfully",
        data={
            "id": new_role.id,
            "role_name": new_role.role_name,
            "description": new_role.description,
            "is_active": new_role.is_active,
            "created_by": new_role.created_by,
            "features": permissions,
        },
    )


def get_all_roles(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    filters: dict,
):
    from collections import defaultdict

    from sqlalchemy import Date, cast

    from app.utils.utils import csv_filter


    is_active = filters.get("is_active")
    search = filters.get("search")
    role_name = filters.get("role_name")
    description = filters.get("description")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)

    from app.utils.utils import search_filter

    # --- Query and filters ---
    role_query = db.query(Role)
    if is_active is not None:
        role_query = role_query.filter(Role.is_active == is_active)
    # Use csv_filter for role_name and description
    role_query = csv_filter(role_query, Role.role_name, role_name)
    role_query = csv_filter(role_query, Role.description, description)
    # Apply search filter on role_name
    if search:
        role_query = search_filter(role_query, search, Role.role_name)
    if from_date and to_date:
        role_query = role_query.filter(cast(Role.created_at, Date) >= from_date)
        role_query = role_query.filter(cast(Role.created_at, Date) <= to_date)
    total_count = db.query(Role).count()
    total_records = role_query.count()

    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            success=False,
        )

    # --- Pagination logic with is_all ---
    if is_all:
        roles_query = role_query.order_by(Role.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(roles_query)
    else:
        total_pages = (total_records + page_size - 1) // page_size if page_size else 1
        offset = (page - 1) * page_size
        roles_query = (
            role_query.order_by(Role.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )

    if not roles_query:
        return ErrorResponse(code=404, message="No roles found")

    # Manual join for created_by
    created_by_ids = list({role.created_by for role in roles_query})
    employees_map = {}
    if created_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(created_by_ids))
            .all()
        )
        employees_map = {e.employee_id: e.short_name for e in employees}

    # Step 4: Fetch permissions for the roles using explicit joins (same DB, not cross-db)
    role_ids = [role.id for role in roles_query]
    permissions_query = (
        db.query(
            RolePermission.role_id,
            RolePermission.feature_id,
            RolePermission.access_id,
            Feature.feature_name,
            AccessLevel.access_level,
        )
        .join(Feature, RolePermission.feature_id == Feature.id)
        .join(AccessLevel, RolePermission.access_id == AccessLevel.id)
        .filter(RolePermission.role_id.in_(role_ids))
        .filter(RolePermission.is_active == 1)
        .all()
    )

    # Step 5: Group permissions by role and feature
    permissions_map = defaultdict(lambda: defaultdict(list))
    feature_id_to_name = {}
    for role_id, feature_id, access_id, feature_name, access_level in permissions_query:
        permissions_map[role_id][feature_id].append(
            {"access_id": access_id, "access": access_level}
        )
        # Store feature_name for each feature_id
        # (they are the same for all permissions of a feature)
        feature_id_to_name[feature_id] = feature_name

    # Step 6: Build the response data

    # Define allowed columns and their mapping to response fields
    allowed_columns = {
        "id": "id",
        "role_name": "role_name",
        "description": "description",
        "is_active": "is_active",
        "created_by": "created_by",
        # add more if needed
    }
    columns_list = ["role_name", "description", "created_by"]
    total_columns = len(columns_list)
    default_columns = ["role_name", "description"]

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
        for role in roles_query:
            role_data = {
                "id": role.id,
                "role_name": role.role_name,
                "description": role.description,
                "is_active": role.is_active,
                "created_by": {
                    "id": role.created_by,
                    "name": employees_map.get(role.created_by),
                },
            }
            filtered_data = {}
            for col in requested_columns:
                if col == "id":
                    filtered_data["id"] = role.id
                elif col == "is_active":
                    filtered_data["is_active"] = role.is_active
                elif col in allowed_columns:
                    filtered_data[col] = role_data.get(col)
            response.append(filtered_data)
    else:
        for role in roles_query:
            feature_permissions = []
            for feature_id, permission_levels in permissions_map[role.id].items():
                feature_name = feature_id_to_name.get(feature_id)
                feature_permissions.append(
                    {
                        "feature_id": feature_id,
                        "feature_name": feature_name,
                        "access_levels": permission_levels,
                    }
                )
            response.append(
                {
                    "id": role.id,
                    "role_name": role.role_name,
                    "description": role.description,
                    "is_active": role.is_active,
                    "created_by": {
                        "id": role.created_by,
                        "name": employees_map.get(role.created_by),
                    },
                    "created_at": role.created_at,
                    "features": feature_permissions,
                }
            )

    return SuccessResponse(
        code=200,
        message="Roles fetched successfully",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": len(response),
            "total_pages": total_pages,
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "roles": response,
        },
        success=True,
    )


def get_specific_role(*, db: Session, current_user, role_id):
    # Fetch role
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        return ErrorResponse(code=404, message="Role not found")

    permissions = get_role_features_with_access(db=db, role_id=role_id)

    return SuccessResponse(
        code=200,
        message="Role details fetched successfully",
        data={
            "id": role.id,
            "role_name": role.role_name,
            "description": role.description,
            "is_active": role.is_active,
            "created_by": role.created_by,
            "features": permissions,
        },
    )


def create_feature(db: Session, feature_data: FeatureCreate):
    new_feature = Feature(name=feature_data.name, description=feature_data.description)
    db.add(new_feature)
    db.commit()
    db.refresh(new_feature)

    return SuccessResponse(
        code=201,
        message="Feature created successfully",
        data={
            "id": new_feature.id,
            "name": new_feature.name,
            "description": new_feature.description,
        },
    )


def update_role(
    *, db: Session, employees_db: Session, role_id: int, role_data, current_user
):
    # Fetch role
    role = db.query(Role).filter(Role.id == role_id, Role.is_active == 1).first()
    if not role:
        return ErrorResponse(code=404, message="Role not found.")

    # Update role name/description
    if getattr(role_data, "role_name", None):
        # Check if role_name already exists for another role (case-insensitive)
        from sqlalchemy import func

        existing_role = (
            db.query(Role)
            .filter(
                func.lower(Role.role_name) == role_data.role_name.lower(),
                Role.id != role_id,
                Role.is_active == 1,
            )
            .first()
        )
        if existing_role:
            return ErrorResponse(
                code=400,
                message=f"""Role name '{role_data.role_name}' already exists
                for another role.""",
            )
        role.role_name = role_data.role_name
    if hasattr(role_data, "description") and role_data.description is not None:
        role.description = role_data.description
    db.commit()

    # Update features and access
    if getattr(role_data, "features", None) is not None:
        feature_ids = [f.feature_id for f in role_data.features]
        all_valid_features = {
            f.id for f in db.query(Feature.id).filter(Feature.id.in_(feature_ids)).all()
        }
        for feature_id in feature_ids:
            if feature_id not in all_valid_features:
                return ErrorResponse(
                    code=404, message=f"Feature ID {feature_id} not found."
                )
        access_ids = {a.id for f in role_data.features for a in f.access}
        all_valid_access = {
            a.id
            for a in db.query(AccessLevel.id)
            .filter(AccessLevel.id.in_(access_ids))
            .all()
        }
        for access_id in access_ids:
            if access_id not in all_valid_access:
                return ErrorResponse(
                    code=404, message=f"Access ID {access_id} not found."
                )
        # Fetch current permissions
        existing_perms = (
            db.query(RolePermission).filter(RolePermission.role_id == role_id).all()
        )
        existing_map = {
            (perm.feature_id, perm.access_id): perm for perm in existing_perms
        }
        # Update or add based on request, do not deactivate missing ones
        for fp in role_data.features:
            # Feature-level activation/deactivation:
            # only update RolePermission, not Feature table
            if not fp.is_active:
                # Deactivate all RolePermission records for this feature/role
                db.query(RolePermission).filter(
                    RolePermission.role_id == role_id,
                    RolePermission.feature_id == fp.feature_id,
                    RolePermission.is_active == 1,
                ).update({RolePermission.is_active: 0}, synchronize_session=False)
                db.commit()
                continue  # Skip access loop for deactivated features
            for a in fp.access:
                key = (fp.feature_id, a.id)
                if key in existing_map:
                    perm = existing_map[key]
                    # If reactivating (was 0, now want 1),
                    # add a new record instead of reusing
                    if not perm.is_active and a.have_access:
                        db.add(
                            RolePermission(
                                id=generate_random_digit_id(employees_db),
                                role_id=role_id,
                                feature_id=fp.feature_id,
                                access_id=a.id,
                                is_active=1,
                                assigned_by=role.created_by,
                            )
                        )
                    # If deactivating, update existing
                    elif perm.is_active != int(a.have_access):
                        perm.is_active = int(a.have_access)
                else:
                    # Only add if have_access True
                    if a.have_access:
                        db.add(
                            RolePermission(
                                id=generate_random_digit_id(employees_db),
                                role_id=role_id,
                                feature_id=fp.feature_id,
                                access_id=a.id,
                                is_active=1,
                                assigned_by=role.created_by,
                            )
                        )
        db.commit()

    # Prepare response in the requested format
    features_response = []
    # Get all features for this role that have at least one active access
    feature_ids_with_active_access = (
        db.query(RolePermission.feature_id)
        .filter(RolePermission.role_id == role_id, RolePermission.is_active == 1)
        .distinct()
        .all()
    )
    feature_ids_with_active_access = {fid[0] for fid in feature_ids_with_active_access}
    if feature_ids_with_active_access:
        active_features = (
            db.query(Feature)
            .filter(Feature.id.in_(feature_ids_with_active_access))
            .all()
        )
        for feature_obj in active_features:
            # Get all active RolePermission records for this feature/role
            access_perms = (
                db.query(RolePermission, AccessLevel)
                .join(AccessLevel, RolePermission.access_id == AccessLevel.id)
                .filter(
                    RolePermission.role_id == role_id,
                    RolePermission.feature_id == feature_obj.id,
                    RolePermission.is_active == 1,
                )
                .all()
            )
            access_list = [
                {
                    "access_id": access.id,
                    "access": access.access_level,
                    "have_access": True,
                }
                for perm, access in access_perms
            ]
            # Only include features with at least one active access
            if access_list:
                features_response.append(
                    {
                        "feature_id": feature_obj.id,
                        "feature_name": feature_obj.feature_name,
                        "is_active": 1,
                        "access_levels": sorted(
                            access_list, key=lambda x: x["access_id"]
                        ),
                    }
                )
    return SuccessResponse(
        code=200,
        message="Role updated successfully",
        data={
            "id": role.id,
            "role_name": role.role_name,
            "description": role.description,
            "is_active": role.is_active,
            "created_by": role.created_by,
            "features": features_response,
        },
    )
