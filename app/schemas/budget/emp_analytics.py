"""Employee analytics -- filters + paginated response.

Powers `GET /budget/emp/analytics`. Aggregates per-employee KPIs across
every budget active in the selected month.
"""

from typing import List, Optional

from pydantic import BaseModel, field_validator
from pydantic_core import PydanticCustomError

from app.crud.budget.constants import EmployeeAnalyticsStatus
from app.utils.utils import normalize_string
from app.validators.common_validators import PaginationSchema


# ===========================================================================
# Filters
# ===========================================================================
class EmployeeAnalyticsFilters(PaginationSchema):
    """Query params for `GET /budget/emp/analytics`.

    `month` is a calendar month string (`YYYY-MM`). It defaults to the
    current month when omitted. Pagination is applied to the merged
    per-employee record list (after cross-budget aggregation).
    """

    month: Optional[str] = None
    search: Optional[str] = None
    project_id: Optional[int] = None
    status: Optional[str] = None
    is_export: Optional[bool] = False

    @field_validator("is_export", mode="before")
    @classmethod
    def _is_export(cls, v):
        if v in (None, ""):
            return False
        if isinstance(v, bool):
            return v
        if isinstance(v, int):
            if v in (0, 1):
                return bool(v)
            raise PydanticCustomError(
                "custom", "is_export must be a boolean."
            )
        if isinstance(v, str):
            s = v.strip().lower()
            if s in ("true", "1", "yes", "y"):
                return True
            if s in ("false", "0", "no", "n"):
                return False
        raise PydanticCustomError("custom", "is_export must be a boolean.")

    @field_validator("project_id", mode="before")
    @classmethod
    def _project_id(cls, v):
        if v in (None, ""):
            return None
        try:
            v = int(v)
        except (TypeError, ValueError):
            raise PydanticCustomError(
                "custom", "project_id must be an integer."
            )
        if v <= 0:
            raise PydanticCustomError("custom", "Invalid project_id")
        return v

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "status must be a string.")
        v = v.strip().lower()
        allowed = EmployeeAnalyticsStatus.values()
        if v not in allowed:
            raise PydanticCustomError(
                "custom",
                f"status must be one of: {', '.join(sorted(allowed))}.",
            )
        return v

    @field_validator("month", mode="before")
    @classmethod
    def _month(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "month must be a string.")
        v = v.strip()
        # YYYY-MM with a valid month (01-12).
        import re

        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", v):
            raise PydanticCustomError(
                "custom", "month must be in YYYY-MM format."
            )
        return v

    @field_validator("search", mode="before")
    @classmethod
    def _search(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "search must be a string.")
        return normalize_string(v)


# ===========================================================================
# Response shapes
# ===========================================================================
class EmpAnalyticsEmployeeRef(BaseModel):
    id: int
    name: str = ""
    designation: str = ""
    pm: str = ""


class EmpAnalyticsProjectRef(BaseModel):
    id: int
    name: Optional[str] = None


class EmpAnalyticsCircleRef(BaseModel):
    id: int
    code: Optional[str] = None
    name: Optional[str] = None


class EmpAnalyticsRevenueBlock(BaseModel):
    target: float = 0.0
    achieved: float = 0.0
    variation: float = 0.0
    achievement_percentage: str = "0%"


class EmpAnalyticsSitesBlock(BaseModel):
    target: int = 0
    achieved: int = 0
    variation: int = 0
    achievement_percentage: str = "0%"


class EmpAnalyticsAttendanceBlock(BaseModel):
    active_days: int = 0


class EmpAnalyticsItemOut(BaseModel):
    employee: EmpAnalyticsEmployeeRef
    projects: List[EmpAnalyticsProjectRef] = []
    circles: List[EmpAnalyticsCircleRef] = []
    revenue: EmpAnalyticsRevenueBlock
    sites: EmpAnalyticsSitesBlock
    attendance: EmpAnalyticsAttendanceBlock
    efficiency: str = "0%"


class EmpAnalyticsListOut(BaseModel):
    """Paginated employee analytics response."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    month: str
    items: List[EmpAnalyticsItemOut] = []


# ===========================================================================
# Daily analytics (drill-down for a single employee in a single month)
# ===========================================================================
class EmployeeDailyAnalyticsFilters(BaseModel):
    """Query params for `GET /budget/emp/analytics/daily`.

    `employee_id` is required (this endpoint drills into a single employee).
    `month` is a calendar month string (`YYYY-MM`) and defaults to the
    current month when omitted.
    """

    employee_id: int
    month: Optional[str] = None

    @field_validator("employee_id", mode="before")
    @classmethod
    def _employee_id(cls, v):
        if v in (None, ""):
            raise PydanticCustomError("custom", "employee_id is required.")
        try:
            v = int(v)
        except (TypeError, ValueError):
            raise PydanticCustomError(
                "custom", "employee_id must be an integer."
            )
        if v <= 0:
            raise PydanticCustomError("custom", "Invalid employee_id")
        return v

    @field_validator("month", mode="before")
    @classmethod
    def _month(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "month must be a string.")
        v = v.strip()
        import re

        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", v):
            raise PydanticCustomError(
                "custom", "month must be in YYYY-MM format."
            )
        return v


class EmployeeDailySiteRef(BaseModel):
    """One work site touched on a given day."""

    id: int
    site_id: Optional[str] = None
    name: Optional[str] = None


class EmployeeDailyActivityRef(BaseModel):
    """One activity performed on a given day."""

    id: int
    name: Optional[str] = None


class EmployeeDailyItemOut(BaseModel):
    """One day's activity record for the employee."""

    date: str
    checkin_time: Optional[str] = None
    checkout_time: Optional[str] = None
    working_hours: str = "00:00:00"
    site: List[EmployeeDailySiteRef] = []
    activity: List[EmployeeDailyActivityRef] = []
    attendance_status: str  # full_day | half_day | absent


class EmployeeDailyAnalyticsOut(BaseModel):
    """Daily-drill-down response for a single employee + month.

    Mirrors the header fields from `EmpAnalyticsItemOut` (the row clicked
    on in `/budget/emp/analytics`) and adds `employee_activity`: one entry
    per day in the month with hours, work sites, activities and a derived
    attendance bucket.
    """

    employee: EmpAnalyticsEmployeeRef
    projects: List[EmpAnalyticsProjectRef] = []
    circles: List[EmpAnalyticsCircleRef] = []
    revenue: EmpAnalyticsRevenueBlock
    sites: EmpAnalyticsSitesBlock
    attendance: EmpAnalyticsAttendanceBlock
    efficiency: str = "0%"
    employee_activity: List[EmployeeDailyItemOut] = []
