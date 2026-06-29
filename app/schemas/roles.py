from typing import List, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.schemas.features import FeaturePermission
from app.validators.common_validators import PaginationSchema


class AccessUpdate(BaseModel):
    id: int
    have_access: bool


class FeatureAccessUpdate(BaseModel):
    feature_id: int
    is_active: int  # New key to control activation/deactivation of the feature itself
    access: list[AccessUpdate]


class RoleCreate(BaseModel):
    role_name: str
    description: Optional[str] = Field(default=None)
    features: List[FeaturePermission] = Field(
        default_factory=list
    )  # List of feature IDs with permission levels

    @field_validator("role_name", mode="before")
    @classmethod
    def validate_role(cls, role_name):
        if not role_name:
            raise PydanticCustomError(
                "custom",  # type
                "Role name is required",  # msg
            )
        return role_name

    @field_validator("description", mode="before")
    @classmethod
    def empty_string_to_none(cls, value):
        return value if value and value.strip() else None

    @field_validator("features", mode="before")
    @classmethod
    def validate_features(cls, value):
        if not value:
            return value  # features not provided: skip

        for index, feature in enumerate(value):
            if not isinstance(feature, dict):
                raise PydanticCustomError(
                    "custom", f"Features at index {index} must be an object"
                )

            if "feature_id" not in feature:
                raise PydanticCustomError(
                    "custom", f"Features at index {index} missing 'feature_id'"
                )

            if not isinstance(feature["feature_id"], int):
                raise PydanticCustomError(
                    "custom", f"feature_id at index {index} should be a valid integer"
                )

            if "access_level_id" not in feature:
                raise PydanticCustomError(
                    "custom", f"Features at index {index} missing 'access_level_id'"
                )

            if not isinstance(feature["access_level_id"], list):
                raise PydanticCustomError(
                    "custom", f"'access_level_id' at index {index} should be a list"
                )

        return value


class RoleResponse(BaseModel):
    id: int
    name: str
    # description: str | None
    features: List[FeaturePermission]

    class Config:
        from_attributes = True  # Ensures compatibility with SQLAlchemy models


class RoleUpdate(BaseModel):
    role_name: str
    description: str | None = None
    features: Optional[list[FeatureAccessUpdate]] = (
        None  # List of feature IDs with permission levels
    )


class RoleDelete(BaseModel):
    role_id: list[int]

    @field_validator("role_id", mode="before")
    @classmethod
    def validate_ids(cls, values):
        if not values:
            raise PydanticCustomError(
                "custom",  # type
                "Role_id is required",  # msg
            )

        return values


class RoleFilters(PaginationSchema):
    is_active: Optional[int] = None
    search: Optional[str] = None
    role_name: Optional[str] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
