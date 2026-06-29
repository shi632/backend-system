from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.utils.response import AddedByResponse


class ActivityCreate(BaseModel):
    name: str = Field(..., description="Activity name")

    @field_validator("name", mode="before")
    def validate_name(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Activity name must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "Activity name is required.")
        return val


class ActivityUpdate(ActivityCreate):
    pass


class ActivityResponse(BaseModel):
    id: int
    name: str
    is_active: int
    created_by: Optional[AddedByResponse]
    created_at: datetime

    class Config:
        from_attributes = True
