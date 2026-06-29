"""Schemas for vendor-section reports.

Covers: Work Done vs Billed.
"""

from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.reports._common import (
    PaginationFilter,
    VendorRef,
    VendorType,
)


class WorkDoneVsBilledFilter(PaginationFilter):
    """Query-params for the Work Done vs Billed report."""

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
    project: Optional[str] = Field(
        None,
        description="Filter by project code or name (case-insensitive substring).",
    )
    vendor_type: Optional[VendorType] = Field(  # type: ignore[valid-type]
        None,
        description="Filter by vendor type.",
    )
    gap_threshold: float = Field(
        0.0,
        ge=0.0,
        le=100.0,
        description=(
            "Minimum absolute gap percentage (0–100). Only rows where "
            "``abs(gap_percentage) >= gap_threshold`` are returned. "
            "Defaults to 0 (no threshold)."
        ),
    )


class WorkDoneVsBilledRecord(BaseModel):
    """A single vendor's work-done vs billed comparison row."""

    vendor: VendorRef
    type: str
    work_done: float
    billed: float
    gap: float
    gap_percentage: float


class WorkDoneVsBilledResponse(BaseModel):
    """Paginated payload for the Work Done vs Billed report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[WorkDoneVsBilledRecord]
