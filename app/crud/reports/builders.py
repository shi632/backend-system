"""Builders for the Reports module.

Builders shape raw values produced by fetchers into the response objects
returned by the API layer.
"""

from math import ceil
from typing import List

from app.schemas.reports.attendance import (
    LateEarlyDepartureRecord,
    LateEarlyDepartureResponse,
    MonthlyAttendanceRecord,
    MonthlyAttendanceSummaryResponse,
    OutOnDutyRecord,
    OutOnDutyResponse,
    SiteHeadcountRecord,
    SiteHeadcountResponse,
    WorkforceCostRecord,
    WorkforceCostResponse,
)
from app.schemas.reports.expense import (
    ExpenseByCategoryRecord,
    ExpenseByCategoryResponse,
    ExpenseByEmployeeRecord,
    ExpenseByEmployeeResponse,
)
from app.schemas.reports.finance import (
    PnLByProjectRecord,
    PnLByProjectResponse,
    VendorBalanceRecord,
    VendorBalanceResponse,
)
from app.schemas.reports.po import (
    OpenCommitmentsByProjectRecord,
    OpenCommitmentsByProjectResponse,
)
from app.schemas.reports.projects import (
    EacEtcForecastRecord,
    EacEtcForecastResponse,
    EarnedValueRecord,
    EarnedValueResponse,
)
from app.schemas.reports.vendor import (
    WorkDoneVsBilledRecord,
    WorkDoneVsBilledResponse,
)
from app.schemas.reports.wcc import (
    WccPipelineRecord,
    WccPipelineResponse,
)


def build_monthly_attendance_summary(
    records: List[MonthlyAttendanceRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> MonthlyAttendanceSummaryResponse:
    """Build a paginated Monthly Attendance Summary payload.

    ``records`` is the already-paginated slice for the current page;
    ``total_count`` is the unpaginated total across all matching rows.
    """
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return MonthlyAttendanceSummaryResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_site_headcount(
    records: List[SiteHeadcountRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> SiteHeadcountResponse:
    """Build a paginated Site-wise Headcount payload.

    ``records`` is the already-paginated slice for the current page;
    ``total_count`` is the unpaginated total across all matching rows.
    """
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return SiteHeadcountResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_out_on_duty(
    records: List[OutOnDutyRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> OutOnDutyResponse:
    """Build a paginated Out-on-Duty report payload.

    ``records`` is the already-paginated slice for the current page;
    ``total_count`` is the unpaginated total across all matching rows.
    """
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return OutOnDutyResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_late_early_departure(
    records: List[LateEarlyDepartureRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> LateEarlyDepartureResponse:
    """Build a paginated Late / Early Departure report payload.

    ``records`` is the already-paginated slice for the current page;
    ``total_count`` is the unpaginated total across all matching rows.
    """
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return LateEarlyDepartureResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_workforce_cost(
    records: List[WorkforceCostRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> WorkforceCostResponse:
    """Build a paginated Workforce Cost by Project report payload.

    ``records`` is the already-paginated slice for the current page;
    ``total_count`` is the unpaginated total across all matching rows.
    """
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return WorkforceCostResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_earned_value(
    records: List[EarnedValueRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> EarnedValueResponse:
    """Build a paginated Earned Value report payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return EarnedValueResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_eac_etc_forecast(
    records: List[EacEtcForecastRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> EacEtcForecastResponse:
    """Build a paginated EAC / ETC Forecast report payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return EacEtcForecastResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_vendor_balance(
    records: List[VendorBalanceRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> VendorBalanceResponse:
    """Build a paginated Vendor Balance Summary report payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return VendorBalanceResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_pnl_by_project(
    records: List[PnLByProjectRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> PnLByProjectResponse:
    """Build a paginated P&L by Project report payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return PnLByProjectResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_work_done_vs_billed(
    records: List[WorkDoneVsBilledRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> WorkDoneVsBilledResponse:
    """Build a paginated Work Done vs Billed report payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return WorkDoneVsBilledResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_expense_by_employee(
    records: List[ExpenseByEmployeeRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> ExpenseByEmployeeResponse:
    """Build a paginated Expense Reports by Employee payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return ExpenseByEmployeeResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_expense_by_category(
    records: List[ExpenseByCategoryRecord],
    page: int,
    page_size: int,
    total_count: int,
    grand_total: float,
) -> ExpenseByCategoryResponse:
    """Build a paginated Expenses by Category payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return ExpenseByCategoryResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        grand_total=grand_total,
        records=records,
    )


def build_open_commitments_by_project(
    records: List[OpenCommitmentsByProjectRecord],
    page: int,
    page_size: int,
    total_count: int,
) -> OpenCommitmentsByProjectResponse:
    """Build a paginated Open Commitments by Project payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return OpenCommitmentsByProjectResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        records=records,
    )


def build_wcc_pipeline(
    records: List[WccPipelineRecord],
    page: int,
    page_size: int,
    total_count: int,
    total_value: float,
    total_wccs: int,
) -> WccPipelineResponse:
    """Build a paginated WCC / Sign-off Pipeline payload."""
    total_pages = ceil(total_count / page_size) if page_size and total_count else 0
    return WccPipelineResponse(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_count,
        total_pages=total_pages,
        total_value=round(float(total_value or 0.0), 2),
        total_wccs=int(total_wccs or 0),
        records=records,
    )
