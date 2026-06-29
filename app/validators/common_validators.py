from datetime import date
from typing import Any

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError


def parse_iso_date(*, value: Any, field: Field):
    """
    Parse a value into a date object if it's a valid ISO format date string.
    Raises a PydanticCustomError if the value is not a valid ISO format date.
    """
    msg = f"{field.field_name} must be a valid ISO format date (YYYY-MM-DD)"
    try:
        if isinstance(value, str):
            value = date.fromisoformat(value)
        else:
            raise PydanticCustomError(
                "custom",
                msg,
            )
    except ValueError:
        raise PydanticCustomError(
            "custom",
            msg,
        )
    return value


def validate_coordinates(val, info):
    """
    Validates latitude and longitude values.
    Latitude: float/int, between -90 and 90.
    Longitude: float/int, between -180 and 180.
    """
    if not isinstance(val, (float, int)):
        raise PydanticCustomError("custom", "Coordinates must be a float or integer")
    val = float(val)

    if info.field_name == "latitude":
        if not (-90 <= val <= 90):
            raise PydanticCustomError("custom", "Latitude must be between -90 and 90")
    elif info.field_name == "longitude":
        if not (-180 <= val <= 180):
            raise PydanticCustomError(
                "custom", "Longitude must be between -180 and 180"
            )
    return val


def validate_email_field(value):
    if not value or not value.strip():
        raise PydanticCustomError("custom", "Email is required")
    value = value.strip()
    if "@" not in value or "." not in value.split("@")[-1]:
        raise PydanticCustomError("custom", "Invalid email format")
    return value


def validate_snake_case_code(val: str, field_name: str = "code"):
    import re

    if not re.fullmatch(r"[a-z0-9_]+", val):
        raise PydanticCustomError(
            "custom",
            f"Feature {field_name} must be snake_case: lowercase letters, numbers, and underscores only.",
        )
    return val


@field_validator("page", "page_size", mode="before")
def ensure_positive_pagination(cls, v, info):
    try:
        v = int(v)
    except Exception:
        v = 1 if info.field_name == "page" else 10
    if v < 1:
        v = 1 if info.field_name == "page" else 10
    return v


class PaginationSchema(BaseModel):
    page: int = Field(1, ge=1, description="Page number (min 1)")
    page_size: int = Field(10, ge=1, description="Page size (min 1)")

    _ensure_positive = ensure_positive_pagination
