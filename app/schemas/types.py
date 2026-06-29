from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.utils.response import AddedByResponse
from app.validators.common_validators import PaginationSchema


class TypeCreate(BaseModel):
    name: str = Field(..., description="Type name")

    @field_validator("name", mode="before")
    def validate_name(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Type name must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "Type name is required.")
        return val


class TypeUpdate(TypeCreate):
    pass


class TypeResponse(BaseModel):
    id: int
    name: str
    is_active: int
    created_by: Optional[AddedByResponse]
    created_at: datetime

    class Config:
        from_attributes = True


class TypeActivityIdIn(BaseModel):
    id: int


class TypeWithActivitiesIdIn(BaseModel):
    id: int
    activity: list[TypeActivityIdIn]


class TypeFilters(PaginationSchema):
    is_active: Optional[int] = None
    search: Optional[str] = None
    is_all: Optional[bool] = False
