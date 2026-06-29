from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.features import (
    create_access_level,
    create_feature,
    get_features_and_access,
)
from app.database.sqlalchemy_models import get_employees_db, get_roles_db
from app.models.model import AccessLevel, Feature
from app.schemas.features import AccessLevelCreate, FeatureCreate
from app.utils.authentication import get_current_user
from app.utils.response import SuccessResponse

router = APIRouter()


@router.get("/features", response_model=SuccessResponse)
def get_active_features(
    current_user: dict = Depends(get_current_user), db: Session = Depends(get_roles_db)
):
    if not current_user.data:
        return current_user

    features = db.query(Feature).filter(Feature.is_active == 1).all()

    return SuccessResponse(
        code=200,
        message="Active features fetched successfully",
        data=[
            {
                "id": feature.id,
                "name": feature.feature_name,
                "code": feature.feature_code,
            }
            for feature in features
        ],
    )


@router.get("/access-levels", response_model=SuccessResponse)
def get_active_access_levels(
    current_user: dict = Depends(get_current_user), db: Session = Depends(get_roles_db)
):
    if not current_user.data:
        return current_user

    access_levels = db.query(AccessLevel).filter(AccessLevel.is_active == 1).all()

    return SuccessResponse(
        code=200,
        message="Active access levels fetched successfully",
        data=[
            {
                "id": level.id,
                "name": level.access_level,  # or level.access_name based on your model
            }
            for level in access_levels
        ],
    )


@router.get("/features-access", response_model=SuccessResponse)
def get_features_and_access_route(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_roles_db),
    employees_db: Session = Depends(get_employees_db),
):
    if not current_user.data:
        return current_user
    return get_features_and_access(
        db=db, employees_db=employees_db, current_user=current_user.data
    )


@router.post("/features", response_model=SuccessResponse)
def create_feature_route(
    payload: FeatureCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_roles_db),
    employees_db: Session = Depends(get_employees_db),
):
    if not current_user.data:
        return current_user
    return create_feature(
        db=db,
        employees_db=employees_db,
        payload=payload,
        current_user=current_user.data,
    )


@router.post("/access-levels", response_model=SuccessResponse)
def create_access_level_route(
    payload: AccessLevelCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_roles_db),
    employees_db: Session = Depends(get_employees_db),
):
    if not current_user.data:
        return current_user
    return create_access_level(
        db=db,
        employees_db=employees_db,
        payload=payload,
        current_user=current_user.data,
    )
