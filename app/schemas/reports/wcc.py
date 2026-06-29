"""Schemas for WCC / Sign-off pipeline reports."""

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.reports._common import PaginationFilter


class WccPipelineStage(str, Enum):
    """Stages exposed by the WCC / Sign-off Pipeline report.

    Mirrors the dashboard chart buckets — ``NOT_READY`` work
    assignments are excluded as they have no work-done submission
    yet and therefore have not entered the pipeline.
    """

    PENDING = "pending"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    REJECTED_WITH_AMENDMENT = "rejected_with_amendment"


class WccPipelineFilter(PaginationFilter):
    """Query-params for the WCC / Sign-off Pipeline report."""

    date_filter: Optional[str] = Field(
        None,
        description=(
            "Preset date range applied to ``wcc_submissions.created_at``. "
            "One of: last_7_days, this_month, previous_month, "
            "previous_quarter, previous_year, today. Overrides "
            "from_date / to_date when supplied."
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
        description=(
            "Filter by project code or name (case-insensitive substring "
            "match). Accepts ``PRJ-{id}`` codes."
        ),
    )
    stage: Optional[WccPipelineStage] = Field(
        None,
        description="Restrict the response to a single pipeline stage.",
    )


class WccPipelineRecord(BaseModel):
    """A single pipeline-stage rollup row."""

    stage: WccPipelineStage = Field(..., description="Pipeline stage key.")
    stage_label: str = Field(..., description="Human-readable stage label.")
    status_code: int = Field(
        ..., description="Underlying ``wcc_submissions.wcc_status`` code."
    )
    count: int = Field(..., description="Number of WCCs currently in this stage.")
    avg_dwell_days: float = Field(
        ...,
        description=(
            "Average number of days each WCC has been sitting in this "
            "stage, measured from ``updated_at`` (the last status "
            "change) to today."
        ),
    )
    total_value: float = Field(
        ...,
        description=(
            "Σ of the ``po_type_activities.amount`` associated with each "
            "WCC's ``po_type_activity_id`` (looked up in the projects DB) "
            "for WCCs in this stage."
        ),
    )


class WccPipelineResponse(BaseModel):
    """Paginated payload for the WCC / Sign-off Pipeline report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    total_value: float = Field(
        ..., description="Σ of ``total_value`` across all stages in the response."
    )
    total_wccs: int = Field(
        ..., description="Σ of ``count`` across all stages in the response."
    )
    records: List[WccPipelineRecord]
