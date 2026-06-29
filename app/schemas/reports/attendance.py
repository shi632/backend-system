"""Schemas for attendance-section reports.

Covers: Monthly Attendance Summary, Site-wise Headcount, Out-on-Duty,
Late Arrival / Early Departure, and Workforce Cost by Project.
"""

from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.reports._common import (
    EmployeeRef,
    PaginationFilter,
    ProjectRef,
    SiteRef,
)


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


class MonthlyAttendanceFilter(PaginationFilter):
    """Query-params for the Monthly Attendance Summary report."""

    month: int = Field(
        default_factory=lambda: date.today().month,
        ge=1,
        le=12,
        description="Month (1–12). Defaults to current month.",
    )
    year: int = Field(
        default_factory=lambda: date.today().year,
        ge=2000,
        le=2100,
        description="Four-digit year. Defaults to current year.",
    )
    site: Optional[str] = Field(None, description="Filter by site name.")
    department: Optional[str] = Field(None, description="Filter by department.")
    designation: Optional[str] = Field(None, description="Filter by designation.")


class SiteHeadcountFilter(PaginationFilter):
    """Query-params for the Site-wise Headcount report."""

    date_filter: Optional[str] = Field(
        None,
        description=(
            "Preset date range. One of: last_7_days, this_month, "
            "previous_month, previous_quarter, previous_year, today. "
            "Overrides from_date / to_date when supplied."
        ),
    )
    from_date: Optional[str] = Field(
        None,
        description="Range start (YYYY-MM-DD). Required together with to_date.",
    )
    to_date: Optional[str] = Field(
        None,
        description="Range end (YYYY-MM-DD). Required together with from_date.",
    )
    site: Optional[str] = Field(
        None, description="Filter by site_id or site name (case-insensitive)."
    )
    circle: Optional[str] = Field(
        None,
        description="Filter by circle code or name (case-insensitive substring match).",
    )
    designation: Optional[str] = Field(None, description="Filter by designation.")


class OutOnDutyFilter(PaginationFilter):
    """Query-params for the Out-on-Duty (OOD) report."""

    date_filter: Optional[str] = Field(
        None,
        description=(
            "Period preset. One of: last_7_days, this_month, "
            "previous_month, previous_quarter, previous_year, today. "
            "Overrides from_date / to_date when supplied."
        ),
    )
    from_date: Optional[str] = Field(
        None,
        description="Period start (YYYY-MM-DD). Required together with to_date.",
    )
    to_date: Optional[str] = Field(
        None,
        description="Period end (YYYY-MM-DD). Required together with from_date.",
    )
    purpose: Optional[str] = Field(
        None,
        description="Filter by purpose (case-insensitive substring match).",
    )
    location: Optional[str] = Field(
        None,
        description="Filter by visited location (case-insensitive substring match).",
    )
    min_frequency: Optional[int] = Field(
        None,
        ge=1,
        description="Only include employees with OOD count >= this value.",
    )


class LateEarlyDepartureFilter(PaginationFilter):
    """Query-params for the Late Arrival / Early Departure report."""

    employee: Optional[str] = Field(
        None,
        description=(
            "Filter by employee id or name (case-insensitive substring "
            "match)."
        ),
    )
    month: Optional[str] = Field(
        None,
        description=(
            "Month-year filter in ``MM-YYYY`` format (e.g. ``01-2026``). "
            "Defaults to the current month when not supplied. Ignored "
            "when ``date_filter`` or ``from_date`` / ``to_date`` is set."
        ),
    )
    date_filter: Optional[str] = Field(
        None,
        description=(
            "Period preset. One of: last_7_days, this_month, "
            "previous_month, previous_quarter, previous_year, today. "
            "Overrides month and from_date/to_date when supplied."
        ),
    )
    from_date: Optional[str] = Field(
        None,
        description="Period start (YYYY-MM-DD). Required together with to_date.",
    )
    to_date: Optional[str] = Field(
        None,
        description="Period end (YYYY-MM-DD). Required together with from_date.",
    )
    site: Optional[str] = Field(
        None,
        description="Filter by site name (case-insensitive substring match).",
    )
    min_late_days: Optional[int] = Field(
        None,
        ge=0,
        description="Only include rows with late_days >= this value.",
    )
    min_early_departures: Optional[int] = Field(
        None,
        ge=0,
        description="Only include rows with early_departures >= this value.",
    )
    min_present: Optional[int] = Field(
        None,
        ge=0,
        description="Only include rows with present >= this value.",
    )
    min_punctuality_percentage: Optional[int] = Field(
        None,
        ge=0,
        le=100,
        description=(
            "Punctuality threshold (0–100). Only include rows whose "
            "punctuality_percentage is >= this value."
        ),
    )

    @field_validator("month")
    @classmethod
    def _validate_month_year(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        raw = str(v).strip()
        parts = raw.split("-")
        if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 4:
            raise ValueError("month must be in 'MM-YYYY' format, e.g. '01-2026'")
        try:
            mm = int(parts[0])
            yy = int(parts[1])
        except ValueError as exc:
            raise ValueError("month must be in 'MM-YYYY' format, e.g. '01-2026'") from exc
        if not 1 <= mm <= 12:
            raise ValueError("month part must be between 01 and 12")
        if not 2000 <= yy <= 2100:
            raise ValueError("year part must be between 2000 and 2100")
        return f"{mm:02d}-{yy:04d}"


class WorkforceCostFilter(PaginationFilter):
    """Query-params for the Workforce Cost by Project report."""

    date_filter: Optional[str] = Field(
        None,
        description=(
            "Period preset. One of: last_7_days, this_month, "
            "previous_month, previous_quarter, previous_year, today. "
            "Overrides from_date / to_date when supplied."
        ),
    )
    from_date: Optional[str] = Field(
        None,
        description="Period start (YYYY-MM-DD). Required together with to_date.",
    )
    to_date: Optional[str] = Field(
        None,
        description="Period end (YYYY-MM-DD). Required together with from_date.",
    )
    project: Optional[str] = Field(
        None,
        description=(
            "Filter by project code or name (case-insensitive substring "
            "match)."
        ),
    )
    department: Optional[str] = Field(
        None,
        description="Filter by department (case-insensitive substring match).",
    )


# ---------------------------------------------------------------------------
# Records / responses
# ---------------------------------------------------------------------------


class MonthlyAttendanceRecord(BaseModel):
    """A single employee's monthly attendance summary row."""

    employee_id: int
    name: str
    designation: str
    present: int
    absent: int
    leave: int
    out_on_duty: int
    late: int
    attendance_percentage: str


class MonthlyAttendanceSummaryResponse(BaseModel):
    """Paginated payload for the Monthly Attendance Summary report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[MonthlyAttendanceRecord]


class SiteHeadcountRecord(BaseModel):
    """A single site's headcount summary row."""

    site: SiteRef
    date: str
    head_count: int
    supervisors: int
    workers: int


class SiteHeadcountResponse(BaseModel):
    """Paginated payload for the Site-wise Headcount report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[SiteHeadcountRecord]


class OutOnDutyRecord(BaseModel):
    """A single employee's Out-on-Duty summary row."""

    employee: EmployeeRef
    ood_count: int
    total_hours: float
    avg_hours_per_ood: float
    purposes: List[str]


class OutOnDutyResponse(BaseModel):
    """Paginated payload for the Out-on-Duty report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[OutOnDutyRecord]


class LateEarlyDepartureRecord(BaseModel):
    """A single employee's Late / Early Departure summary row."""

    employee: EmployeeRef
    month: str  # e.g. "May 2026" — or "2026-05-01 → 2026-05-28" for custom period
    site: str
    late_days: int
    early_departures: int
    present: int
    punctuality_percentage: int


class LateEarlyDepartureResponse(BaseModel):
    """Paginated payload for the Late / Early Departure report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[LateEarlyDepartureRecord]


class WorkforceCostRecord(BaseModel):
    """A single project-employee workforce cost row."""

    project: ProjectRef
    employee: EmployeeRef
    allocated_hours: float
    labor_cost: float


class WorkforceCostResponse(BaseModel):
    """Paginated payload for the Workforce Cost by Project report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[WorkforceCostRecord]
