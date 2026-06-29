"""Pydantic schemas for the Dashboard analytics APIs.

Response shapes are designed to be directly consumable by the frontend
(react-apexcharts compatible where applicable).
"""

from enum import Enum
from typing import List, Optional
from datetime import date, datetime

from pydantic import BaseModel, Field

class TopStat(BaseModel):
    """Single stat tile shown at the top of the dashboard page."""

    label: str
    value: int


class PendingQueueCount(BaseModel):
    """Count payload for one approval queue tile."""

    count: int
    show: bool = False


class WidgetVisibility(BaseModel):
    """Single ``{show: bool}`` flag for one dashboard widget."""

    show: bool = False


class PendingApprovalsVisibility(BaseModel):
    """``show`` flags for the pending-approvals tile and its 8 queues.

    ``show`` mirrors the parent ``Dashboard - Pending Approvals``
    feature grant and gates the whole tile / the ``/pending-approvals``
    routes. The 8 per-queue flags then decide which sections render
    inside the tile.
    """

    show: bool = False
    attendance: WidgetVisibility
    reimbursement: WidgetVisibility
    vendor: WidgetVisibility
    work_done: WidgetVisibility
    po: WidgetVisibility
    vendor_bill: WidgetVisibility
    transport_bill: WidgetVisibility
    wcc: WidgetVisibility


class DashboardVisibilityResponse(BaseModel):
    """Per-widget show/hide flags for the entire dashboard.

    Returned by ``GET /dashboard/visibility`` so the frontend can render
    only the widgets the user is allowed to see in a single round-trip,
    instead of firing every widget endpoint and reacting to 403s.
    """

    # Top tiles
    absent_na: WidgetVisibility
    active_employees: WidgetVisibility
    expenses: WidgetVisibility
    work_done: WidgetVisibility
    wcc_aging: WidgetVisibility
    # Charts
    wd_plan_vs_actual: WidgetVisibility
    income_vs_expense: WidgetVisibility
    portfolio_health: WidgetVisibility
    pending_wcc_ageing: WidgetVisibility
    wcc_pipeline: WidgetVisibility
    attendance_trend: WidgetVisibility
    # Widgets
    headcount_on_site: WidgetVisibility
    ot_ood: WidgetVisibility
    critical_alerts: WidgetVisibility
    # Pending-approvals sub-tile
    pending_approvals: PendingApprovalsVisibility


class PendingApprovalsResponse(BaseModel):
    """Per-module pending-approval counters for the logged-in user."""

    attendance_approval: PendingQueueCount
    reimbursement_approval: PendingQueueCount
    vendor_approval: PendingQueueCount
    wd_approval: PendingQueueCount


# ---------------------------------------------------------------------------
# Pending-approval *details* (drill-down) schemas
# ---------------------------------------------------------------------------


class SiteLogItem(BaseModel):
    """One work-site row inside an approval drill-down."""

    site_id: Optional[str] = None
    site_name: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    amount: Optional[float] = None


class ExpenseLogItem(BaseModel):
    """One claim row inside the reimbursement drill-down."""

    claim_id: int
    claim_unique_id: Optional[str] = None
    amount: float
    created_at: Optional[datetime] = None


class StatusCodeLabel(BaseModel):
    """Code + human-readable label pair used across response payloads."""

    code: Optional[int] = None
    label: Optional[str] = None


class AttendanceApprovalLog(BaseModel):
    """One pending attendance day awaiting the user's approval."""

    attendance_id: int
    employee_id: int
    employee_name: Optional[str] = None
    date: Optional[datetime] = None
    checkin_time: Optional[datetime] = None
    checkout_time: Optional[datetime] = None
    status: Optional[StatusCodeLabel] = None


class ReimbursementApprovalLog(BaseModel):
    employee_id: int
    employee_name: Optional[str] = None
    expense: List[ExpenseLogItem] = Field(default_factory=list)


class VendorApprovalLog(BaseModel):
    vendor_id: int
    vendor_name: Optional[str] = None
    vendor_code: Optional[str] = None
    display_name: Optional[str] = None
    company_name: Optional[str] = None
    site: List[SiteLogItem] = Field(default_factory=list)


class WdApprovalLog(BaseModel):
    """A WD-pending row.

    ``status`` is the underlying ``WorkDoneSubmission.status`` so the
    UI can differentiate draft vs awaiting-approval entries.
    """

    employee_id: int
    employee_name: Optional[str] = None
    site: List[SiteLogItem] = Field(default_factory=list)


class AttendanceApprovalQueue(BaseModel):
    count: int
    show: bool = False
    logs: List[AttendanceApprovalLog] = Field(default_factory=list)


class ReimbursementApprovalQueue(BaseModel):
    count: int
    show: bool = False
    logs: List[ReimbursementApprovalLog] = Field(default_factory=list)


class VendorApprovalQueue(BaseModel):
    count: int
    show: bool = False
    logs: List[VendorApprovalLog] = Field(default_factory=list)


class WdApprovalQueue(BaseModel):
    count: int
    show: bool = False
    logs: List[WdApprovalLog] = Field(default_factory=list)


class PoApprovalLog(BaseModel):
    """One pending Purchase Order awaiting finance approval."""

    po_id: int
    po_number: Optional[str] = None
    project_id: Optional[int] = None
    client_id: Optional[int] = None
    po_date: Optional[date] = None
    created_by: Optional[int] = None
    created_by_name: Optional[str] = None
    created_at: Optional[datetime] = None
    latest_action: Optional[StatusCodeLabel] = None


class VendorBillApprovalLog(BaseModel):
    """One unpaid / partially-paid vendor bill."""

    bill_id: int
    bill_number: Optional[str] = None
    vendor_id: int
    vendor_name: Optional[str] = None
    bill_type: Optional[str] = None
    bill_date: Optional[date] = None
    billed_amount: Optional[float] = None
    balance: Optional[float] = None
    status: Optional[StatusCodeLabel] = None
    created_at: Optional[datetime] = None


class WccApprovalLog(BaseModel):
    """One work-site that has at least one WCC ready to be submitted.

    Rows are aggregated per ``work_site_id`` (the natural unit of a
    WCC submission bundle). ``wcc_bundle_ids`` lists any bundle IDs
    already attached to ready WCC submissions for the site, so the UI
    can deep-link to the bundle screen.
    """

    work_site_id: int
    site_id: Optional[str] = None
    site_name: Optional[str] = None
    pending_count: int = 0
    wcc_bundle_ids: List[int] = Field(default_factory=list)
    pending_at: Optional[datetime] = None
    age_days: Optional[int] = None


class PoApprovalQueue(BaseModel):
    count: int
    show: bool = False
    logs: List[PoApprovalLog] = Field(default_factory=list)


class VendorBillApprovalQueue(BaseModel):
    count: int
    show: bool = False
    logs: List[VendorBillApprovalLog] = Field(default_factory=list)


class WccApprovalQueue(BaseModel):
    count: int
    show: bool = False
    logs: List[WccApprovalLog] = Field(default_factory=list)


class PendingApprovalsDetailsResponse(BaseModel):
    """Full drill-down payload for the approval queues."""

    attendance_approval: AttendanceApprovalQueue
    reimbursement_approval: ReimbursementApprovalQueue
    vendor_approval: VendorApprovalQueue
    wd_approval: WdApprovalQueue
    po_approval: PoApprovalQueue
    vendor_bill_approval: VendorBillApprovalQueue
    transport_bill_approval: VendorBillApprovalQueue
    wcc_approval: WccApprovalQueue


class DateFilter(str, Enum):
    """Supported date-range filters for dashboard charts."""

    LAST_6_MONTHS = "last_6_months"
    THIS_MONTH = "this_month"
    PREVIOUS_MONTH = "previous_month"
    PREVIOUS_QUARTER = "previous_quarter"
    THIS_YEAR = "this_year"


class IncomeVsExpenseFilter(BaseModel):
    """Query-params for the Income vs Expense chart.

    A dedicated filter model (rather than a bare ``Query`` param) keeps
    the route signature slim and matches the pattern used by the
    Reports module — it also means future filters (project, region,
    etc.) can be added without touching the route handler.
    """

    date_filter: DateFilter = Field(
        DateFilter.LAST_6_MONTHS,
        description="Date range for the chart.",
    )


class ChartSeries(BaseModel):
    """A single series in a react-apexcharts compatible chart payload."""

    name: str
    data: List[float]


class BarChartResponse(BaseModel):
    """react-apexcharts compatible bar chart payload.

    `categories` powers `xaxis.categories`; `series` is passed straight to
    the `<ReactApexChart series={...} />` prop.
    """

    categories: List[str]
    series: List[ChartSeries]


class PendingWccAgeingResponse(BarChartResponse):
    """Bar chart payload + headline ``total`` count of pending WCCs.

    Same ``categories`` / ``series`` contract as :class:`BarChartResponse`
    so the frontend chart code is unchanged, plus ``total`` for the
    headline number rendered above the chart.
    """

    total: int


class PieChartResponse(BaseModel):
    """react-apexcharts compatible pie/donut chart payload.

    For pie/donut charts apexcharts expects ``series`` as a flat list of
    numbers and ``labels`` as a parallel list of slice names.
    ``total`` is included for convenience so the frontend can render a
    headline count without re-summing the series.
    """

    labels: List[str]
    series: List[float]
    total: float


class PortfolioHealthProject(BaseModel):
    """Per-project breakdown row for the Portfolio Health drill-down.

    The two ``*_index`` fields are EVM-style ratios:
    ``actual / (plan * elapsed_ratio)`` — 1.0 = perfectly on plan,
    <1.0 = behind, >1.0 = ahead. ``None`` means there's no plan on
    that axis for this window (so we don't penalise the project).
    """

    project_id: int
    project_name: Optional[str] = None
    status: str
    planned_revenue: float
    actual_revenue: float
    revenue_index: Optional[float] = None
    planned_sites: float
    actual_sites: int
    site_index: Optional[float] = None
    elapsed_ratio: float


class PortfolioHealthResponse(PieChartResponse):
    """Portfolio Health response — pie counts + per-project breakdown.

    Inherits the apexcharts-friendly ``labels`` / ``series`` / ``total``
    shape so the existing pie tile keeps working unchanged. The
    ``projects`` array powers the drill-down view.
    """

    projects: List[PortfolioHealthProject] = Field(default_factory=list)



class SiteHeadcount(BaseModel):
    """Headcount entry for a single site."""

    site_name: str
    headcount: int


class HeadcountOnSiteResponse(BaseModel):
    """Live headcount-on-site analytics payload.

    Drives the "Headcount on Site (Live)" widget. ``total_present`` is
    the grand total across all sites; ``sites`` is the per-site
    breakdown rendered as a list below the headline number.
    """

    total_present: int
    sites: List[SiteHeadcount]


class AttendanceTrendSummary(BaseModel):
    """Headline percentages shown above the attendance trend chart."""

    submitted_pct: float
    approved_pct: float


class AttendanceTrendResponse(BaseModel):
    """Attendance Trend chart payload (react-apexcharts compatible).

    `categories` lists the day labels (e.g. ``"01"`` … ``"30"``) and
    `series` carries two trend lines (``Submitted`` and ``Approved``) of
    daily percentages. `summary` holds the headline percentages rendered
    above the chart.
    """

    categories: List[str]
    series: List[ChartSeries]
    summary: AttendanceTrendSummary


class TrendDirection(str, Enum):
    """Direction of a period-over-period change."""

    UP = "up"
    DOWN = "down"
    FLAT = "flat"


class TrendStat(BaseModel):
    """A headline number with a period-over-period change indicator."""

    label: str
    value: float
    change_pct: float
    trend: TrendDirection


class OtOodResponse(BaseModel):
    """OT & Out-on-Duty widget payload.

    Two trend stats (OT hours and OOD hours) for the current week,
    each with a value and week-over-week percentage change.
    """

    ot: TrendStat
    ood: TrendStat


class CriticalAlertItem(BaseModel):
    """A single critical-alert entry rendered on the leadership tile."""

    label: str
    key: str
    count: int
    timeframe: str
    severity: str = "critical"


class CriticalAlertBuckets(BaseModel):
    """Per-category buckets used by the Critical Alerts tile.

    Each bucket is a list so we can add more alerts per category later
    (e.g. a second attendance alert) without breaking the contract.
    """

    attendance: List[CriticalAlertItem] = Field(default_factory=list)
    project: List[CriticalAlertItem] = Field(default_factory=list)
    wcc: List[CriticalAlertItem] = Field(default_factory=list)
    claims: List[CriticalAlertItem] = Field(default_factory=list)


class CriticalAlertsResponse(BaseModel):
    """Top-level Critical Alerts payload."""

    alerts: CriticalAlertBuckets
