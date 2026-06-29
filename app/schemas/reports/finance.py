"""Schemas for finance-section reports.

Covers: Vendor Balance Summary and Plan vs Actual (P&L) by Project.
"""

from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.reports._common import (
    ClientRef,
    PaginationFilter,
    ProjectRef,
    VendorRef,
)


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


class VendorBalanceFilter(PaginationFilter):
    """Query-params for the Vendor Balance Summary report."""

    vendor: Optional[str] = Field(
        None,
        description=(
            "Filter by vendor code or display name (case-insensitive "
            "substring match). Accepts ``VND-{nnn}`` codes."
        ),
    )
    vendor_type: Optional[int] = Field(
        None,
        ge=1,
        le=5,
        description=(
            "Filter by vendor type code. 1=SERVICE, 2=TRANSPORTER, "
            "3=MONTHLY_CAB, 4=PROCUREMENT, 5=TIME_ACTIVITY."
        ),
    )
    include_zero: bool = Field(
        False,
        description=(
            "When false (default) vendors with ``total_amount == 0`` "
            "are excluded. Set true to include them."
        ),
    )


class PnLByProjectFilter(PaginationFilter):
    """Query-params for the Plan vs Actual by Project report."""

    date_filter: Optional[str] = Field(
        None,
        description=(
            "Preset date range applied to ACTUALS (work-done + vendor "
            "bills). One of: last_7_days, this_month, previous_month, "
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
    status: Optional[str] = Field(
        None,
        description=(
            "Filter projects by their budget status. Accepts "
            "case-insensitive: draft, submitted, l1_approved, "
            "approved, rejected."
        ),
    )
    variance: Optional[str] = Field(
        None,
        description=(
            "Filter by computed variance bucket. One of: "
            "over_budget (actual cost exceeds plan cost), "
            "revenue_shortfall (actual revenue below plan revenue), "
            "on_above_plan (actual revenue meets or exceeds plan revenue)."
        ),
    )
    search: Optional[str] = Field(
        None,
        description=(
            "Case-insensitive substring search across client "
            "(company / display name), project name, and project "
            "manager (employee first / middle / last / short name "
            "or employee_code). Matches any of these."
        ),
    )


# ---------------------------------------------------------------------------
# Records / responses
# ---------------------------------------------------------------------------


class VendorBalanceRecord(BaseModel):
    """A single vendor's balance summary row.

    All monetary values are project currency.

    * ``total_amount`` — Σ of every assignment's value for the vendor
      (billed + WIP + open).
    * ``total_billed`` — Σ of ``vendor_bills.actual_amount`` where
      ``status = PAID``.
    * ``wip``          — Σ of ``vendor_bills.actual_amount`` where
      ``status IN (UNPAID, PARTIALLY_PAID)`` (bill generated but not
      yet paid).
    * ``open``         — Σ of activity amounts for vendor work
      assignments that have not been billed yet. By construction
      ``open = total_amount - total_billed - wip``.
    """

    vendor: VendorRef
    type: str
    total_amount: float
    total_billed: float
    wip: float
    open: float


class VendorBalanceResponse(BaseModel):
    """Paginated payload for the Vendor Balance Summary report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[VendorBalanceRecord]


class PnLByProjectRecord(BaseModel):
    """A single project's Plan vs Actual summary row.

    Compares the latest active budget (``project_budgets``) against
    the actuals recorded during the requested date window:

    * ``plan_revenue`` / ``plan_cost`` — ``projected_revenue`` /
      ``projected_total_cost`` from the budget header.
    * ``actual_revenue`` — Σ of approved work-done amounts attributed
      to the project (``work_done_submissions.amount`` where
      ``status = APPROVED``).
    * ``actual_cost``    — Σ of allocated vendor-bill amounts attributed
      to the project (see
      :func:`app.crud.reports.finance.pnl_by_project.queries.get_direct_cost_by_project`).
    * ``variance_*``     — ``actual - plan`` (signed).
    * ``revenue_achievement_percentage`` — ``actual_revenue / plan_revenue × 100``
      (0 when plan is 0).
    * ``margin_percentage`` — ``(actual_revenue - actual_cost) /
      actual_revenue × 100`` (0 when actual revenue is 0).
    * ``status`` — current budget status label.
    """

    project: ProjectRef
    client: Optional[ClientRef] = None
    circle: Optional[str] = None
    pm: Optional[str] = None
    plan_revenue: float
    actual_revenue: float
    variance_revenue: float
    revenue_achievement_percentage: float
    plan_cost: float
    actual_cost: float
    variance_cost: float
    margin_percentage: float
    status: str


class PnLByProjectResponse(BaseModel):
    """Paginated payload for the P&L by Project report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[PnLByProjectRecord]
