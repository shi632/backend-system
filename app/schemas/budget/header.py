"""Step 1 -- Budget header schemas + list filters + status-action response.

Covers:
  * Request:  `BudgetCreate`, `BudgetUpdate`, `BudgetListFilters`
  * Response: `BudgetStep1Out`, `BudgetHeaderOut`, `BudgetListOut`,
              `BudgetStatusActionOut`
"""

from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.crud.budget.constants import BudgetStatus
from app.schemas.budget.site_targets import SiteTargetOut
from app.utils.utils import normalize_string
from app.validators.common_validators import PaginationSchema, parse_iso_date

from ._common import (
    _BudgetStatusOut,
    _CircleRef,
    _ClientRef,
    _IdNameRef,
    _validate_positive_int,
)


# ---------------------------------------------------------------------------
# Request payloads
# ---------------------------------------------------------------------------
class BudgetCreate(BaseModel):
    """Payload for creating a new budget header (Step 1).

    A budget is always tied to an existing Project / Client / Circle.
    """

    client_id: int
    circle_id: int
    project_id: int
    duration_months: Optional[float] = None

    @field_validator("client_id", "circle_id", "project_id", mode="before")
    @classmethod
    def _validate_required_ids(cls, v, info):
        return _validate_positive_int(v, info.field_name, allow_zero=False)

    @field_validator("duration_months", mode="before")
    @classmethod
    def _validate_duration(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, (int, float)) or v <= 0:
            raise PydanticCustomError("custom", "duration_months must be > 0.")
        return float(v)


class BudgetUpdate(BaseModel):
    """Patch-style update for Step 1 header fields. Status changes are handled
    by dedicated endpoints (submit/approve/reject) -- not here."""

    name: Optional[str] = None
    duration_months: Optional[float] = None
    start_date: Optional[date] = None
    notes: Optional[str] = None
    currency: Optional[str] = Field(default=None, max_length=3)

    @field_validator("name", mode="before")
    @classmethod
    def _normalize(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "Must be a string.")
        return normalize_string(v)

    @field_validator("duration_months", mode="before")
    @classmethod
    def _dur(cls, v):
        if v is None:
            return None
        if not isinstance(v, (int, float)) or v <= 0:
            raise PydanticCustomError("custom", "duration_months must be > 0.")
        return float(v)

    @field_validator("start_date", mode="before")
    @classmethod
    def _sd(cls, v, field):
        if v in (None, ""):
            return None
        return parse_iso_date(value=v, field=field)


# ---------------------------------------------------------------------------
# Listing / filters
# ---------------------------------------------------------------------------
class BudgetListFilters(PaginationSchema):
    """Server-side filters for the budget list screen."""

    project_id: Optional[int] = None
    client_id: Optional[int] = None
    circle_id: Optional[int] = None
    status: Optional[int] = None
    search: Optional[str] = None
    # Date filtering on `project_budgets.created_at`. Either send a named
    # `date_filter` shortcut (matches the attendance API contract) or send
    # explicit `from_date` / `to_date`. Explicit dates win when both are
    # supplied. Both `from_date` and `to_date` are inclusive.
    date_filter: Optional[str] = None
    from_date: Optional[date] = None
    to_date: Optional[date] = None
    # When true, ignore pagination and return *every* row that matches the
    # other filters -- intended for CSV / XLSX exports. `page` / `page_size`
    # in the response are normalized to reflect the full result set.
    is_export: Optional[bool] = False

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, v):
        """Accept either the integer code (1..6) or the string label ('DRAFT')."""
        if v in (None, ""):
            return None
        # String label -> integer code
        if isinstance(v, str) and not v.strip().isdigit():
            code = BudgetStatus.from_label(v)
            if code is None:
                raise PydanticCustomError(
                    "custom",
                    f"status must be one of: {', '.join(sorted(BudgetStatus.labels()))}.",
                )
            return code
        # Integer (or numeric string)
        try:
            code = int(v)
        except (TypeError, ValueError):
            raise PydanticCustomError("custom", "status must be an integer code.")
        if code not in BudgetStatus.values():
            raise PydanticCustomError(
                "custom",
                f"status code must be one of: {sorted(BudgetStatus.values())}.",
            )
        return code

    @field_validator("search", mode="before")
    @classmethod
    def _search(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "search must be a string.")
        return normalize_string(v)

    @field_validator("date_filter", mode="before")
    @classmethod
    def _date_filter(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "date_filter must be a string.")
        v = v.strip().lower()
        allowed = {
            "today",
            "last_7_days",
            "this_month",
            "previous_month",
            "previous_quarter",
            "previous_year",
        }
        if v not in allowed:
            raise PydanticCustomError(
                "custom",
                f"date_filter must be one of: {', '.join(sorted(allowed))}.",
            )
        return v

    @field_validator("from_date", "to_date", mode="before")
    @classmethod
    def _iso_date(cls, v, field):
        if v in (None, ""):
            return None
        return parse_iso_date(value=v, field=field)

    @field_validator("is_export", mode="before")
    @classmethod
    def _is_export(cls, v):
        if v in (None, ""):
            return False
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return bool(v)
        if isinstance(v, str):
            s = v.strip().lower()
            if s in ("true", "1", "yes", "y"):
                return True
            if s in ("false", "0", "no", "n"):
                return False
        raise PydanticCustomError(
            "custom", "is_export must be a boolean (true/false)."
        )

    @model_validator(mode="after")
    def _date_range_ok(self):
        if (
            self.from_date is not None
            and self.to_date is not None
            and self.from_date > self.to_date
        ):
            raise PydanticCustomError(
                "custom", "from_date must be on or before to_date."
            )
        return self


# ---------------------------------------------------------------------------
# Response shapes
# ---------------------------------------------------------------------------
class BudgetStep1Out(BaseModel):
    """Slim Step-1 response (Step-1 form re-hydration)."""

    id: int
    name: Optional[str] = None
    project: _IdNameRef
    client: _ClientRef
    circle: _CircleRef
    duration_months: float = 0.0
    start_date: Optional[str] = None
    currency: Optional[str] = None
    notes: Optional[str] = None
    status: _BudgetStatusOut


class BudgetHeaderOut(BaseModel):
    """Full budget header with denormalized snapshot aggregates + audit."""

    id: int
    budget_group_id: Optional[int] = None
    version: Optional[int] = None
    name: Optional[str] = None
    project: _IdNameRef
    client: _ClientRef
    circle: _CircleRef
    duration_months: float = 0.0
    start_date: Optional[str] = None
    currency: Optional[str] = None
    status: _BudgetStatusOut
    notes: Optional[str] = None
    projected_revenue: float = 0.0
    projected_manpower_cost: float = 0.0
    projected_vendor_cost: float = 0.0
    projected_material_cost: float = 0.0
    projected_misc_cost: float = 0.0
    projected_total_cost: float = 0.0
    projected_margin: float = 0.0
    margin_percentage: float = 0.0
    total_headcount: int = 0
    total_sites_per_month: int = 0
    total_project_sites: int = 0
    is_active: bool = True
    added_by: _IdNameRef
    approved_by: _IdNameRef
    submitted_at: Optional[str] = None
    approved_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    # One row per active team member with their saved site-target (if any).
    # `id` is the BudgetSiteTarget row id, or None when no site target has
    # been saved yet for that member -- in which case `sites_per_month` is 0.
    project_team_structure: List[SiteTargetOut] = []


class BudgetListOut(BaseModel):
    """Paginated budget list response.

    Pagination semantics (consistent with /employees, /sites, /clients, /roles):
        * ``total_count``   -- total rows matching the filters (across
                               all pages); drives ``total_pages``.
        * ``total_records`` -- count of rows in ``items`` for THIS page
                               (i.e. ``len(items)``).
    """

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    items: List[BudgetHeaderOut] = []


class BudgetStatusActionOut(BaseModel):
    """Shape returned by status-change endpoints (submit / approve / reject)."""

    id: int
    status: _BudgetStatusOut
