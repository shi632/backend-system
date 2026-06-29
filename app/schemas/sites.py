import re
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.utils.utils import normalize_string
from app.validators.common_validators import PaginationSchema


class SiteCreate(BaseModel):
    """
    Request schema for creating a site.
    """

    site_id: str
    name: str = Field(None)
    address: str = Field(None)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    circle_id: int
    project_id: int

    # validations for name it cannot be empty or null
    @field_validator("name", mode="before")
    def validate_name(cls, val):
        """
        Validate that name is not empty or None.
        """
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Name must be a string.")

        if not val or val.strip() == "":
            raise PydanticCustomError("custom", "Name is required.")

        # if not re.match(r"^[a-zA-Z\s]+$", val):
        #     raise PydanticCustomError(
        #         "custom", "Name can only contain alphabets and spaces."
        #     )

        return val

    # validations for address it cannot be empty or null
    @field_validator("address", mode="before")
    def validate_address(cls, val):
        """
        Validate that address is not empty or None.
        """
        if not val or val.strip() == "":
            raise PydanticCustomError("custom", "Address cannot be empty or null.")
        return val

    @field_validator("latitude", mode="before")
    def validate_latitude(cls, val):
        """
        Validate latitude value.
        """
        if val is None:
            return None

        if not isinstance(val, (float, int)):
            raise PydanticCustomError(
                "custom",
                "Invalid value for latitude. Latitude must be a number, e.g., 12.9716.",
            )

        if not (-90 <= val <= 90):
            raise PydanticCustomError(
                "custom", "Latitude must be between -90 and 90 degrees, e.g., 12.9716."
            )
        return val

    @field_validator("longitude", mode="before")
    def validate_longitude(cls, val):
        """
        Validate longitude value.
        """
        if val is None:
            return None

        if not isinstance(val, (float, int)):
            raise PydanticCustomError(
                "custom",
                "Invalid value for longitude. Longitude must be a number, e.g., 77.5946.",
            )

        if not (-180 <= val <= 180):
            raise PydanticCustomError(
                "custom",
                "Longitude must be between -180 and 180 degrees, e.g., 77.5946.",
            )
        return val


class SiteUpdate(SiteCreate):
    """
    Request schema for updating a site.
    """


class CircleResponse(BaseModel):
    """
    Response schema for circle details.
    """

    id: int
    code: str
    name: str


class ProjectResponse(BaseModel):
    """
    Response schema for project details.
    """

    id: int
    name: str


class AddedByResponse(BaseModel):
    """
    Response schema for added_by details.
    """

    id: int
    name: str


def validate_file_id(val):
    """
    Validate that file_id is not empty or None.
    """
    if not isinstance(val, str):
        raise PydanticCustomError("custom", "File ID must be a string.")

    if not val or val.strip() == "":
        raise PydanticCustomError("custom", "File ID is required.")

    return normalize_string(val)


def validate_mapped_columns(val):
    """
    Validate that mapped_columns is a dictionary and not empty.
    """
    if not isinstance(val, dict):
        raise PydanticCustomError("custom", "Mapped columns must be a dictionary.")

    if not val:
        raise PydanticCustomError("custom", "Mapped columns cannot be empty.")

    return val


class SiteBulkPreview(BaseModel):
    file_id: str
    mapped_columns: dict

    @field_validator("file_id", mode="before")
    def validate_file_id(cls, val):
        """
        Validate that file_id is not empty or None.
        """
        return validate_file_id(val)

    @field_validator("mapped_columns", mode="before")
    def validate_mapped_columns(cls, val):
        """
        Validate that mapped_columns is not empty or None.
        """
        return validate_mapped_columns(val)


class SiteBulkImport(BaseModel):
    file_id: str
    mapped_columns: dict

    @field_validator("file_id", mode="before")
    def validate_file_id(cls, val):
        """
        Validate that file_id is not empty or None.
        """
        return validate_file_id(val)

    @field_validator("mapped_columns", mode="before")
    def validate_mapped_columns(cls, val):
        """
        Validate that mapped_columns is not empty or None.
        """
        return validate_mapped_columns(val)


class SiteResponse(BaseModel):
    """
    Response schema for a single site.
    """

    id: int
    site_id: str
    name: str
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    circle: Optional[CircleResponse] = None
    project: Optional[ProjectResponse] = None
    is_active: Optional[int] = None
    added_by: Optional[AddedByResponse] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class SiteFilters(PaginationSchema):
    project_id: Optional[str] = None
    circle_id: Optional[str] = None
    site_id: Optional[str] = None
    site_name: Optional[str] = None
    search: Optional[str] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    is_active: Optional[int] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
