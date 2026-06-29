from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.validators.common_validators import PaginationSchema


class CircleCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=3)
    name: str

    @field_validator("code", mode="before")
    @classmethod
    def validate_code(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Circle code must be a string")
        if not val or not val.strip():
            raise PydanticCustomError("custom", "Circle code is required")
        if len(val) < 2 or len(val) > 3:
            raise PydanticCustomError(
                "custom",
                "Circle code must be at least 2 and at most 3 uppercase alphabetic characters",
            )
        if not val.isalpha():
            raise PydanticCustomError(
                "custom", "Circle code must contain only Alphabets"
            )
        if val.upper() != val:
            raise PydanticCustomError("custom", "Circle code must be in uppercase")

        return val

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Circle name must be a string")
        if not val or not val.strip():
            raise PydanticCustomError("custom", "Circle name is required")
        if not val.replace(" ", "").isalpha():
            raise PydanticCustomError(
                "custom", "Circle name must contain only Alphabets"
            )
        return val


class CircleUpdate(CircleCreate):
    pass


class CreatedByUser(BaseModel):
    id: int
    name: str


class CircleResponse(BaseModel):
    id: int
    code: str
    name: str
    is_active: int
    created_by: CreatedByUser
    created_at: datetime

    class Config:
        from_attributes = True


class CircleFilters(PaginationSchema):
    is_active: Optional[int] = None
    circle_name: Optional[str] = None
    circle_code: Optional[str] = None
    search: Optional[str] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
