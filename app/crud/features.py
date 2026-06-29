from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import AccessLevel, Employee, Feature
from app.schemas.features import (
    AccessLevelCreate,
    AccessLevelResponse,
    FeatureCreate,
    FeatureResponse,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def get_features_and_access(db: Session, employees_db: Session, current_user):
    """
    Fetches the data of features and access levels from the database, using manual join for created_by employee info.
    """
    # Fetch active features
    features = db.query(Feature).all()
    # Manual join for created_by
    created_by_ids = list({f.created_by for f in features})
    employees_map = {}
    if created_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(created_by_ids))
            .all()
        )
        employees_map = {e.employee_id: e.short_name for e in employees}
    features_list = [
        {
            "id": feature.id,
            "code": feature.feature_code,  # <-- changed to 'code'
            "feature_name": feature.feature_name,
            "created_by": {
                "id": feature.created_by,
                "name": employees_map.get(feature.created_by),
            },
            "is_active": feature.is_active,
            "created_at": feature.created_at,
        }
        for feature in features
    ]
    # Fetch active access levels
    access_levels = db.query(AccessLevel).all()
    access_created_by_ids = list({a.created_by for a in access_levels})
    access_employees_map = {}
    if access_created_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(access_created_by_ids))
            .all()
        )
        access_employees_map = {e.employee_id: e.short_name for e in employees}
    access_levels_list = [
        {
            "id": access.id,
            "access_name": access.access_level,
            "created_by": {
                "id": access.created_by,
                "name": access_employees_map.get(access.created_by),
            },
            "is_active": access.is_active,
            "created_at": access.created_at,
        }
        for access in access_levels
    ]
    response_data = {"features": features_list, "access_levels": access_levels_list}
    return SuccessResponse(
        code=200,
        message="Features and Access fetched successfully",
        data=response_data,
        success=True,
    )


def create_feature(
    *,
    db: Session,
    employees_db: Session,
    payload: FeatureCreate,
    current_user,
):
    # Check for duplicate feature code (case-insensitive)
    existing_feature = (
        db.query(Feature)
        .filter(
            func.lower(Feature.feature_code) == payload.code.lower(),
            Feature.is_active == 1,
        )
        .first()
    )

    if existing_feature:
        return ErrorResponse(
            code=400,
            message=f"Feature code '{payload.code}' already exists.",
            success=False,
        )

    feature_id = generate_random_digit_id(employees_db)
    new_feature = Feature(
        id=feature_id,
        feature_code=payload.code,  # <-- changed
        feature_name=payload.name,
        created_by=current_user["employee_id"],
        is_active=1,
    )
    db.add(new_feature)
    db.commit()
    db.refresh(new_feature)

    response = FeatureResponse.model_validate(
        {
            "id": new_feature.id,
            "code": new_feature.feature_code,
            "name": new_feature.feature_name,
        }
    )
    return SuccessResponse(
        code=201,
        message="Feature created successfully.",
        data=response,
        success=True,
    )


def create_access_level(
    *,
    db: Session,
    employees_db: Session,
    payload: AccessLevelCreate,
    current_user,
):
    # Check for duplicate access level name
    existing_access = (
        db.query(AccessLevel)
        .filter(
            func.lower(AccessLevel.access_level) == payload.name.lower(),
            AccessLevel.is_active == 1,
        )
        .first()
    )
    if existing_access:
        return ErrorResponse(
            code=400,
            message=f"Access level '{payload.name}' already exists.",
            success=False,
        )

    access_id = generate_random_digit_id(employees_db)
    new_access = AccessLevel(
        id=access_id,
        access_level=payload.name,
        created_by=current_user["employee_id"],
        is_active=1,
    )
    db.add(new_access)
    db.commit()
    db.refresh(new_access)

    response = AccessLevelResponse.model_validate(
        {"id": new_access.id, "name": new_access.access_level}
    )
    return SuccessResponse(
        code=201,
        message="Access level created successfully.",
        data=response,
        success=True,
    )
