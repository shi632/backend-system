"""Schemas for purchase-order reports.

Covers: Open Commitments by Project.
"""

from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.reports._common import PaginationFilter, ProjectRef


class OpenCommitmentsByProjectFilter(PaginationFilter):
    """Query-params for the Open Commitments by Project report."""

    project: Optional[str] = Field(
        None,
        description=(
            "Filter by project code or name (case-insensitive "
            "substring match). Accepts ``PRJ-{id}`` codes."
        ),
    )
    circle: Optional[str] = Field(
        None,
        description=(
            "Filter by circle code or name (case-insensitive substring "
            "match). When supplied, only POs that have at least one "
            "work-site in a matching circle are included — Open POs "
            "(no work-site yet) are therefore excluded."
        ),
    )
    total_committed_filter: Optional[str] = Field(
        None,
        description=(
            "JSON numeric filter on ``total_committed``. "
            "Example: ``{\"operator\": \"gte\", \"value\": 100.0}``."
        ),
    )
    billed_filter: Optional[str] = Field(
        None,
        description="JSON numeric filter on ``billed`` (same shape as ``total_committed_filter``).",
    )
    open_commitment_filter: Optional[str] = Field(
        None,
        description="JSON numeric filter on ``open_commitment`` (same shape as ``total_committed_filter``).",
    )
    wip_filter: Optional[str] = Field(
        None,
        description="JSON numeric filter on ``wip`` (same shape as ``total_committed_filter``).",
    )


class OpenCommitmentsByProjectRecord(BaseModel):
    """A single project's open-commitments rollup row.

    All monetary values are project currency.

    * ``open_pos``         — count of active POs in the project that
      have no work-site (i.e. activities not assigned yet).
    * ``total_committed``  — Σ over **all** active POs in the project
      of ``po.quantity × Σ(po_type_activity.amount)``.
    * ``billed``           — Σ of ``invoice_submissions.invoice_amount``
      for invoices in status ``PAID`` linked to the project via
      ``work_sites.project_id``.
    * ``open_commitment``  — ``total_committed`` restricted to the
      open POs (no work-site yet).
    * ``wip``              — ``total_committed`` restricted to POs
      that have at least one work-site but no PAID invoice yet.
    """

    project: ProjectRef
    open_pos: int
    total_committed: float
    billed: float
    open_commitment: float
    wip: float


class OpenCommitmentsByProjectResponse(BaseModel):
    """Paginated payload for the Open Commitments by Project report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[OpenCommitmentsByProjectRecord]
