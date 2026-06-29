"""Pydantic schemas for the Reports APIs.

This module is a package: schemas are split by report domain across
sibling submodules (mirroring ``app/crud/reports/<domain>/``) to keep
each file focused. This ``__init__`` re-exports the public API so
existing imports continue to work unchanged, e.g.::

    from app.schemas.reports import PnLByProjectFilter, EarnedValueRecord

Layout
------
    _common.py       shared base / refs / VendorType
    attendance.py    monthly_summary, site_headcount, ood,
                     late_early_departure, workforce_cost
    projects.py      earned_value, eac_etc_forecast, comparison +
                     EacFormula / ProjectStatus / PortfolioHealthStatus
    finance.py       vendor_balance_summary, pnl_by_project
    vendor.py        work_done_vs_billed
    expense.py       by_employee, by_category + ExpenseReportStatus
    po.py            open_commitments_by_project
    wcc.py           pipeline + WccPipelineStage
    visibility.py    reports landing-page bootstrap response

Naming convention:
    *Filter   -> query-string Pydantic model (consumed via ``Query()``)
    *Record   -> single row in a paginated response
    *Response -> top-level paginated payload (page / records / ...)
    *Ref      -> small ``{id, ...}`` reference embedded in records
"""

# ---- Shared building blocks ------------------------------------------------
from app.schemas.reports._common import (
    CircleRef,
    ClientRef,
    EmployeeRef,
    PaginationFilter,
    ProjectRef,
    SiteRef,
    VendorRef,
    VendorType,
)

# ---- Attendance ------------------------------------------------------------
from app.schemas.reports.attendance import (
    LateEarlyDepartureFilter,
    LateEarlyDepartureRecord,
    LateEarlyDepartureResponse,
    MonthlyAttendanceFilter,
    MonthlyAttendanceRecord,
    MonthlyAttendanceSummaryResponse,
    OutOnDutyFilter,
    OutOnDutyRecord,
    OutOnDutyResponse,
    SiteHeadcountFilter,
    SiteHeadcountRecord,
    SiteHeadcountResponse,
    WorkforceCostFilter,
    WorkforceCostRecord,
    WorkforceCostResponse,
)

# ---- Projects --------------------------------------------------------------
from app.schemas.reports.projects import (
    EacEtcForecastFilter,
    EacEtcForecastRecord,
    EacEtcForecastResponse,
    EacFormula,
    EarnedValueFilter,
    EarnedValueRecord,
    EarnedValueResponse,
    MonthlyTrendRevenueMarginFilter,
    MonthlyTrendRevenueMarginResponse,
    MonthlyTrendSeries,
    PlanVsActualCostFilter,
    PlanVsActualCostResponse,
    PlanVsActualCostSeries,
    PlanVsActualRevenueFilter,
    PlanVsActualRevenueResponse,
    PlanVsActualRevenueSeries,
    PortfolioHealthStatus,
    ProjectComparisonFilter,
    ProjectComparisonMargin,
    ProjectComparisonMoney,
    ProjectComparisonResponse,
    ProjectComparisonSites,
    ProjectComparisonTracked,
    ProjectStatus,
)

# ---- Finance ---------------------------------------------------------------
from app.schemas.reports.finance import (
    PnLByProjectFilter,
    PnLByProjectRecord,
    PnLByProjectResponse,
    VendorBalanceFilter,
    VendorBalanceRecord,
    VendorBalanceResponse,
)

# ---- Vendor ----------------------------------------------------------------
from app.schemas.reports.vendor import (
    WorkDoneVsBilledFilter,
    WorkDoneVsBilledRecord,
    WorkDoneVsBilledResponse,
)

# ---- Expense ---------------------------------------------------------------
from app.schemas.reports.expense import (
    ExpenseByCategoryFilter,
    ExpenseByCategoryRecord,
    ExpenseByCategoryResponse,
    ExpenseByEmployeeFilter,
    ExpenseByEmployeeRecord,
    ExpenseByEmployeeResponse,
    ExpenseReportStatus,
)

# ---- PO --------------------------------------------------------------------
from app.schemas.reports.po import (
    OpenCommitmentsByProjectFilter,
    OpenCommitmentsByProjectRecord,
    OpenCommitmentsByProjectResponse,
)

# ---- WCC -------------------------------------------------------------------
from app.schemas.reports.wcc import (
    WccPipelineFilter,
    WccPipelineRecord,
    WccPipelineResponse,
    WccPipelineStage,
)

# ---- Visibility ------------------------------------------------------------
from app.schemas.reports.visibility import (
    ReportsVisibilityResponse,
    ReportVisibility,
)


__all__ = [
    # _common
    "CircleRef",
    "ClientRef",
    "EmployeeRef",
    "PaginationFilter",
    "ProjectRef",
    "SiteRef",
    "VendorRef",
    "VendorType",
    # attendance
    "LateEarlyDepartureFilter",
    "LateEarlyDepartureRecord",
    "LateEarlyDepartureResponse",
    "MonthlyAttendanceFilter",
    "MonthlyAttendanceRecord",
    "MonthlyAttendanceSummaryResponse",
    "OutOnDutyFilter",
    "OutOnDutyRecord",
    "OutOnDutyResponse",
    "SiteHeadcountFilter",
    "SiteHeadcountRecord",
    "SiteHeadcountResponse",
    "WorkforceCostFilter",
    "WorkforceCostRecord",
    "WorkforceCostResponse",
    # projects
    "EacEtcForecastFilter",
    "EacEtcForecastRecord",
    "EacEtcForecastResponse",
    "EacFormula",
    "EarnedValueFilter",
    "EarnedValueRecord",
    "EarnedValueResponse",
    "MonthlyTrendRevenueMarginFilter",
    "MonthlyTrendRevenueMarginResponse",
    "MonthlyTrendSeries",
    "PlanVsActualCostFilter",
    "PlanVsActualCostResponse",
    "PlanVsActualCostSeries",
    "PlanVsActualRevenueFilter",
    "PlanVsActualRevenueResponse",
    "PlanVsActualRevenueSeries",
    "PortfolioHealthStatus",
    "ProjectComparisonFilter",
    "ProjectComparisonMargin",
    "ProjectComparisonMoney",
    "ProjectComparisonResponse",
    "ProjectComparisonSites",
    "ProjectComparisonTracked",
    "ProjectStatus",
    # finance
    "PnLByProjectFilter",
    "PnLByProjectRecord",
    "PnLByProjectResponse",
    "VendorBalanceFilter",
    "VendorBalanceRecord",
    "VendorBalanceResponse",
    # vendor
    "WorkDoneVsBilledFilter",
    "WorkDoneVsBilledRecord",
    "WorkDoneVsBilledResponse",
    # expense
    "ExpenseByCategoryFilter",
    "ExpenseByCategoryRecord",
    "ExpenseByCategoryResponse",
    "ExpenseByEmployeeFilter",
    "ExpenseByEmployeeRecord",
    "ExpenseByEmployeeResponse",
    "ExpenseReportStatus",
    # po
    "OpenCommitmentsByProjectFilter",
    "OpenCommitmentsByProjectRecord",
    "OpenCommitmentsByProjectResponse",
    # wcc
    "WccPipelineFilter",
    "WccPipelineRecord",
    "WccPipelineResponse",
    "WccPipelineStage",
    # visibility
    "ReportsVisibilityResponse",
    "ReportVisibility",
]
