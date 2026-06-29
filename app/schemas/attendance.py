from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.utils.response import AddedByResponse
from app.validators.common_validators import PaginationSchema, validate_coordinates


class AttendanceInput(BaseModel):
    latitude: float
    longitude: float
    day_progress: Optional[bool] = False

    # Validate latitude and longitude
    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def validate_coordinates(cls, val, info):
        return validate_coordinates(val, info)

    # Cross-field validation for (0, 0)
    @model_validator(mode="after")
    @classmethod
    def validate_not_zero_zero(cls, data):
        if data.latitude == 0 and data.longitude == 0:
            raise PydanticCustomError(
                "custom", "Latitude and Longitude cannot both be zero"
            )
        return data


# Response schema for work details of employee


class ActivitySchema(BaseModel):
    id: int
    name: str


class TypeSchema(BaseModel):
    id: int
    name: str
    activity: List[ActivitySchema]


class ProjectSchema(BaseModel):
    id: int
    client: str
    name: str


class SiteSchema(BaseModel):
    id: int
    name: str


class StartEndWorkSchema(BaseModel):
    time: Optional[datetime] = None
    latitude: Optional[float]
    logitude: Optional[float]


class WorkDetailSchema(BaseModel):
    id: int
    project: ProjectSchema
    site: SiteSchema
    type: List[TypeSchema]
    status: str
    assigned_by: AddedByResponse
    assigned_at: Optional[datetime] = None
    start_work: StartEndWorkSchema
    end_work: StartEndWorkSchema
    remarks: Optional[str]


class WorkResponseSchema(BaseModel):
    work: WorkDetailSchema


# Response schemas for atteandance
class AttendanceCheckSchema(BaseModel):
    time: Optional[datetime] = None
    latitude: Optional[float]
    logitude: Optional[float]


class AttendanceMonthSchema(BaseModel):
    id: int
    employee: Optional[dict] = None
    checkin: AttendanceCheckSchema
    checkout: AttendanceCheckSchema
    status: Optional[int]
    work_hours: Optional[str]
    created_at: Optional[datetime] = None
    employee_remarks: Optional[str] = None  # <-- Add this line


# This is schema for filter which is being used in routes


class AttendanceMonthFilters(PaginationSchema):
    employee_id: Optional[str] = None
    checkin_time: Optional[str] = None
    checkout_time: Optional[str] = None
    year: Optional[int] = None
    month: Optional[int] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    date: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
    is_export: Optional[bool] = False
    date_filter: Optional[str] = None  # e.g., "last_7_days", "this_month", etc.
    # --- Added for new filters ---
    search: Optional[str] = None  # Employee search (name, code, email)
    status: Optional[int] = None  # Attendance status filter
    approval_status: Optional[int] = None  # Approval status filter
    approved_by: Optional[str] = None  # Latest approval step/role: PM, OPS, HR, ADMIN (CSV)
    reporting_manager_id: Optional[str] = None  # Reporting manager employee id(s), CSV
    # JSON numeric filter for work hours (checkout - checkin, in hours), same shape
    # as work_done_filter, e.g. {"operator": "between", "value": 8, "value_max": 10}
    work_hours_filter: Optional[str] = None


# status enum for attendance approval


class AttendanceStatus(int, Enum):
    SUBMITTED = 0
    P = 1
    A = 2
    L = 3
    IDLE = 4
    H = 5
    WO = 6
    ABSENT_NA = 7
    INCOMPLETE = 8
    OUTSTATION = 9


class ApproverDetails(BaseModel):
    id: Optional[int]
    name: Optional[str]
    role: Optional[str]


class AttendanceApprovalRequest(BaseModel):
    status: AttendanceStatus  # Use the Enum here
    remarks: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def check_status(cls, values):
        allowed = {
            AttendanceStatus.P,
            AttendanceStatus.A,
            AttendanceStatus.L,
            AttendanceStatus.IDLE,
            AttendanceStatus.H,
            AttendanceStatus.WO,
            AttendanceStatus.ABSENT_NA,
        }
        status = values.get("status")
        if status not in allowed:
            raise PydanticCustomError("custom", "Invalid status value for attendance")
        return values


class AttendanceApprovalResponse(BaseModel):
    id: Optional[int]
    attendance_id: Optional[int]
    step: Optional[str]
    approver: Optional[ApproverDetails]
    status: Optional[AttendanceStatus]  # Use the Enum here
    approved_at: Optional[datetime]
    remarks: Optional[str]


# Work-related schemas for attendance
class SiteInfoSchema(BaseModel):
    """Schema for site information in attendance"""
    id: Optional[int] = None
    name: Optional[str] = None


class ProjectInfoSchema(BaseModel):
    """Schema for project information in attendance"""
    id: Optional[int] = None
    name: Optional[str] = None


class CircleInfoSchema(BaseModel):
    """Schema for circle information in attendance.

    Resolved via the active work assignment → WorkSite → Site.circle_id →
    Circle row in projects_db. Same lookup chain as ``site`` / ``project``,
    so this comes back null whenever the employee has no active assignment
    or any link in the chain is missing.
    """
    id: Optional[int] = None
    code: Optional[str] = None
    name: Optional[str] = None


class ActivityInfoSchema(BaseModel):
    """Schema for activity (type) information in attendance"""
    type_id: Optional[int] = None
    type_name: Optional[str] = None


class WorkInfoSchema(BaseModel):
    """Schema for complete work information in attendance"""
    site: Optional[SiteInfoSchema] = None
    project: Optional[ProjectInfoSchema] = None
    circle: Optional[CircleInfoSchema] = None
    activity: Optional[ActivityInfoSchema] = None
    activity_status: Optional[int] = None


class OnDutyRequest(BaseModel):
    from_date: str
    to_date: str
    location: str
    remarks: Optional[str] = None
