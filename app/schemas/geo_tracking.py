from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.validators.common_validators import validate_coordinates


class GeoTrackingInput(BaseModel):
    # employee_id: int = Field(..., description="Employee ID")
    latitude: float = Field(..., description="Latitude")
    longitude: float = Field(..., description="Longitude")

    # # Validate employee ID
    # @field_validator("employee_id", mode="before")
    # @classmethod
    # def validate_employee_id(cls, val):
    #     if not isinstance(val, int):
    #         raise PydanticCustomError("custom", "Employee ID must be an integer")
    #     return val

    # Validate latitude and longitude
    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def validate_coordinates(cls, val, info):
        return validate_coordinates(val, info)


class GeoTrackingRecord(BaseModel):
    id: int
    employee_id: int
    latitude: float
    longitude: float
    created_at: datetime

    class Config:
        from_attributes = True


# Live tracking response models -------------------------------------------------


class LiveSiteInfo(BaseModel):
    id: Optional[int] = None
    site_id: Optional[str] = None
    site_name: Optional[str] = None


class LiveLocationInfo(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    last_recorded_at: Optional[str] = None  # human-readable (e.g. "2 minutes ago")
    last_recorded_at_iso: Optional[datetime] = None


class ActiveEmployeeRecord(BaseModel):
    employee_id: int
    employee_name: Optional[str] = None
    employee_code: Optional[str] = None
    designation: Optional[str] = None
    check_in: Optional[datetime] = None
    location_type: Optional[str] = None  # "out_station" | "regular"
    site: Optional[LiveSiteInfo] = None
    location: Optional[LiveLocationInfo] = None


class ActiveEmployeesPage(BaseModel):
    total_count: int
    total_records: int
    total_pages: int
    limit: int
    next_cursor: Optional[str] = None
    has_more: bool
    server_time: datetime
    records: List[ActiveEmployeeRecord]


class EmployeeLiveDetailResponse(BaseModel):
    employee: ActiveEmployeeRecord
    date: str
