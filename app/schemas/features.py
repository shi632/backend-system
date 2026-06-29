from typing import List

from pydantic import BaseModel, field_validator
from pydantic_core import PydanticCustomError

from app.validators.common_validators import validate_snake_case_code


class FeatureCreate(BaseModel):
    name: str
    code: str

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Feature name must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "Feature name is required.")
        return val.strip()

    @field_validator("code", mode="before")
    @classmethod
    def validate_code(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Feature code must be a string.")
        val = val.strip()
        if not val:
            raise PydanticCustomError("custom", "Feature code is required.")
        return validate_snake_case_code(val, "code")


class FeatureResponse(BaseModel):
    id: int
    code: str
    name: str
    # description: str

    class Config:
        from_attributes = True


class FeaturePermission(BaseModel):
    feature_id: int
    access_level_id: List[int]


class AccessLevelCreate(BaseModel):
    name: str

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Access level name must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "Access level name is required.")
        return val.strip()


class AccessLevelResponse(BaseModel):
    id: int
    name: str

    class Config:
        from_attributes = True
