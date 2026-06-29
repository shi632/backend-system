"""Schemas for expense & reimbursement reports.

Covers: Expense Reports by Employee and Expenses by Category.
"""

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.reports._common import EmployeeRef, PaginationFilter


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ExpenseReportStatus(str, Enum):
    """Aggregate filter for an employee's expense reports."""

    ALL = "all"
    APPROVED = "approved"
    PENDING = "pending"
    REJECTED = "rejected"


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


class ExpenseByEmployeeFilter(PaginationFilter):
    """Query-params for the Expense Reports by Employee report."""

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
    status: ExpenseReportStatus = Field(
        ExpenseReportStatus.ALL,
        description=(
            "Filter employees by report status. ``all`` returns every "
            "employee with at least one report; the other values keep "
            "only employees who have at least one report in that bucket."
        ),
    )
    department: Optional[str] = Field(
        None,
        description="Filter by department (case-insensitive substring).",
    )
    min_amount: float = Field(
        0.0,
        ge=0.0,
        description=(
            "Minimum ``total_claimed`` amount. Employees whose total "
            "claimed is below this are dropped. Defaults to 0."
        ),
    )


class ExpenseByCategoryFilter(PaginationFilter):
    """Query-params for the Expenses by Category report."""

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
    department: Optional[str] = Field(
        None,
        description="Filter by department (case-insensitive substring).",
    )
    project: Optional[str] = Field(
        None,
        description="Filter by project code or name (case-insensitive substring).",
    )


# ---------------------------------------------------------------------------
# Records / responses
# ---------------------------------------------------------------------------


class ExpenseByEmployeeRecord(BaseModel):
    """A single employee's expense-report rollup row."""

    employee: EmployeeRef
    department: str
    reports: int
    total_claimed: float
    approved: float
    pending: float
    rejected: float


class ExpenseByEmployeeResponse(BaseModel):
    """Paginated payload for the Expense Reports by Employee report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[ExpenseByEmployeeRecord]


class ExpenseByCategoryRecord(BaseModel):
    """A single category's expense rollup row."""

    category: str
    claim_count: int
    total: float
    share_percentage: float


class ExpenseByCategoryResponse(BaseModel):
    """Paginated payload for the Expenses by Category report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    grand_total: float
    records: List[ExpenseByCategoryRecord]
