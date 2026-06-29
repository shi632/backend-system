"""Mobile dashboard schemas -- "My Targets" + "Projects" tabs.

Request filter + response shapes for:
    * GET /budget/emp/my-targets
    * GET /budget/emp/my-projects

Both are scoped to the logged-in employee and a single calendar month.
"""

from typing import List, Optional

from pydantic import BaseModel, field_validator
from pydantic_core import PydanticCustomError


# ===========================================================================
# Filters
# ===========================================================================
class EmpMobileFilters(BaseModel):
    """Query params for the mobile per-employee dashboard endpoints.

    `month` is a calendar month string (`YYYY-MM`) and defaults to the
    current month when omitted. The employee is always the logged-in user.
    """

    month: Optional[str] = None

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


# ===========================================================================
# Shared blocks
# ===========================================================================
class MobileRevenueBlock(BaseModel):
    target: float = 0.0
    achieved: float = 0.0
    variation: float = 0.0
    achievement_percentage: str = "0%"


class MobileSitesBlock(BaseModel):
    target: int = 0
    achieved: int = 0
    variation: int = 0
    achievement_percentage: str = "0%"


class MobileActiveDaysBlock(BaseModel):
    target: int = 0
    achieved: int = 0
    achievement_percentage: str = "0%"


class MobileHoursWorkedBlock(BaseModel):
    target: float = 0.0
    achieved: float = 0.0
    achievement_percentage: str = "0%"


# ===========================================================================
# My Targets
# ===========================================================================
class MyTargetsEmployeeRef(BaseModel):
    id: int
    name: str = ""
    designation: str = ""
    reporting_manager: str = ""


class MyTargetsOut(BaseModel):
    """`GET /budget/emp/my-targets` -- the mobile "My Targets" tab."""

    employee: MyTargetsEmployeeRef
    month: str
    status: str  # above_target | on_track | under_target
    revenue: MobileRevenueBlock
    sites: MobileSitesBlock
    active_days: MobileActiveDaysBlock
    hours_worked: MobileHoursWorkedBlock
    efficiency: str = "0%"


# ===========================================================================
# My Projects
# ===========================================================================
class MyProjectRef(BaseModel):
    id: int
    name: Optional[str] = None


class MyProjectClientRef(BaseModel):
    id: Optional[int] = None
    name: Optional[str] = None


class MyProjectCircleRef(BaseModel):
    id: int
    code: Optional[str] = None
    name: Optional[str] = None


class MyProjectItemOut(BaseModel):
    """One project card on the mobile "Projects" tab (one per budget)."""

    project: MyProjectRef
    client: MyProjectClientRef
    circle: MyProjectCircleRef
    status: str  # above_target | on_track | under_target
    sites: MobileSitesBlock
    revenue: MobileRevenueBlock


class MyProjectsOut(BaseModel):
    """`GET /budget/emp/my-projects` -- the mobile "Projects" tab."""

    month: str
    total_count: int
    items: List[MyProjectItemOut] = []
