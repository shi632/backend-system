"""Reports API routes.

All endpoints are mounted under `/reports` (see `app.main`).

The reports module exposes paginated, filterable analytical reports.
Every endpoint is authenticated via :func:`get_current_user` and returns
the universal :class:`SuccessResponse` envelope.

Filter query-params are defined as Pydantic models in
:mod:`app.schemas.reports` and injected via ``Annotated[Model, Query()]``
so the route signatures stay slim.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.crud.reports.fetchers import (
    fetch_eac_etc_forecast,
    fetch_earned_value_report,
    fetch_expense_reports_by_employee,
    fetch_expenses_by_category,
    fetch_late_early_departure_report,
    fetch_monthly_attendance_summary,
    fetch_monthly_trend_revenue_margin,
    fetch_open_commitments_by_project,
    fetch_out_on_duty_report,
    fetch_plan_vs_actual_cost,
    fetch_plan_vs_actual_revenue,
    fetch_pnl_by_project,
    fetch_project_comparison,
    fetch_reports_visibility,
    fetch_site_wise_headcount,
    fetch_vendor_balance_summary,
    fetch_wcc_pipeline_report,
    fetch_work_done_vs_billed,
    fetch_workforce_cost_by_project,
)
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
    get_reimbursement_db,
    get_roles_db,
    get_salary_db,
)
from app.schemas.reports.attendance import (
    LateEarlyDepartureFilter,
    MonthlyAttendanceFilter,
    OutOnDutyFilter,
    SiteHeadcountFilter,
    WorkforceCostFilter,
)
from app.schemas.reports.expense import (
    ExpenseByCategoryFilter,
    ExpenseByEmployeeFilter,
)
from app.schemas.reports.finance import (
    PnLByProjectFilter,
    VendorBalanceFilter,
)
from app.schemas.reports.po import OpenCommitmentsByProjectFilter
from app.schemas.reports.projects import (
    EacEtcForecastFilter,
    EarnedValueFilter,
    MonthlyTrendRevenueMarginFilter,
    PlanVsActualCostFilter,
    PlanVsActualRevenueFilter,
    ProjectComparisonFilter,
)
from app.schemas.reports.vendor import WorkDoneVsBilledFilter
from app.schemas.reports.wcc import WccPipelineFilter
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


@router.get("/visibility", response_model=SuccessResponse)
def get_reports_visibility(
    current_user: SuccessResponse = Depends(get_current_user),
    roles_db: Session = Depends(get_roles_db),
) -> SuccessResponse:
    """Per-report show/hide flags for the Reports landing page.

    Called once on Reports page mount. The frontend uses the returned
    flags to render only the report tiles the user can see and skips
    firing the corresponding report endpoints when ``show`` is
    ``False``. The 14 report endpoints still enforce permission
    server-side (``require_permission``) as a backstop.
    """
    return fetch_reports_visibility(
        current_user=current_user.data,
        roles_db=roles_db,
    )


@router.get("/attendance/monthly-summary", response_model=SuccessResponse)
def get_monthly_attendance_summary(
    filters: Annotated[MonthlyAttendanceFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
) -> SuccessResponse:
    """Monthly Attendance Summary — paginated, filterable report.

    Defaults to the current month's records for all employees when no
    filters are supplied.
    """
    return fetch_monthly_attendance_summary(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )


@router.get("/attendance/headcount/site-wise", response_model=SuccessResponse)
def get_site_wise_headcount(
    filters: Annotated[SiteHeadcountFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
) -> SuccessResponse:
    """Site-wise Headcount — paginated, filterable report.

    Defaults to today's headcount when no date filter is supplied.
    """
    return fetch_site_wise_headcount(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )


@router.get("/attendance/ood", response_model=SuccessResponse)
def get_out_on_duty_report(
    filters: Annotated[OutOnDutyFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
) -> SuccessResponse:
    """Out-on-Duty (OOD) Report — paginated, filterable.

    Aggregates per-employee OOD activity over the requested period.
    Defaults to today when no period filter is supplied.
    """
    return fetch_out_on_duty_report(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
    )


@router.get("/attendance/late-early-departure", response_model=SuccessResponse)
def get_late_early_departure_report(
    filters: Annotated[LateEarlyDepartureFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
) -> SuccessResponse:
    """Late Arrival / Early Departure Report — paginated, filterable.

    Aggregates per-employee late-day and early-departure counts for the
    requested month. Defaults to the current month when no month/year
    is supplied.
    """
    return fetch_late_early_departure_report(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )


@router.get("/attendance/cost/workforce-by-project", response_model=SuccessResponse)
def get_workforce_cost_by_project(
    filters: Annotated[WorkforceCostFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    salary_db: Session = Depends(get_salary_db),
) -> SuccessResponse:
    """Workforce Cost by Project — paginated, filterable report.

    Aggregates allocated hours and labor cost per project / employee
    over the requested period.
    """
    return fetch_workforce_cost_by_project(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        salary_db=salary_db,
    )


@router.get("/projects/cost/earned-value", response_model=SuccessResponse)
def get_earned_value_report(
    filters: Annotated[EarnedValueFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
) -> SuccessResponse:
    """Earned Value Report — paginated, filterable.

    Returns BAC / PV / EV / AC and the derived SV, CV, SPI, CPI per
    project as of ``as_of_date`` and rolled up to ``wbs_level``.
    """
    return fetch_earned_value_report(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )


@router.get("/projects/cost/eac-etc-forecast", response_model=SuccessResponse)
def get_eac_etc_forecast(
    filters: Annotated[EacEtcForecastFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
) -> SuccessResponse:
    """EAC / ETC Forecast Report — paginated, filterable.

    Computes Estimate-At-Completion / Estimate-To-Complete and the
    derived VAC per project using the chosen ``formula_variant``
    (``cpi`` | ``average`` | ``spi_cpi``).
    """
    return fetch_eac_etc_forecast(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )


@router.get("/stats/projects/comparison", response_model=SuccessResponse)
def get_project_comparison(
    filters: Annotated[ProjectComparisonFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    _: None = Depends(require_permission("plan vs actual", "View")),
) -> SuccessResponse:
    """Project Comparison (Plan vs Actual) snapshot.

    Aggregate rollup across every project that has an active budget:

    * **project_tracked** -- count of tracked projects bucketed by the
      latest budget status (``approved`` / ``submitted`` / ``draft``).
    * **project_revenue** -- Σ planned (budget ``projected_revenue``)
      vs Σ actual (approved ``work_done_submissions.amount``).
    * **project_cost** -- Σ planned (budget ``projected_total_cost``)
      vs Σ actual (vendor-bill allocations).
    * **project_margin** -- planned vs actual margin %.
    * **sites** -- Σ planned sites (``total_project_sites``) vs
      ``work_sites`` created / completed.

    Date filters (``date_filter`` preset OR explicit ``from_date`` /
    ``to_date``) are applied to the ACTUALS only -- planned figures
    always reflect the latest active budget snapshot.
    """
    return fetch_project_comparison(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )


@router.get("/projects/plan-vs-actual-revenue", response_model=SuccessResponse)
def get_plan_vs_actual_revenue(
    filters: Annotated[PlanVsActualRevenueFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    _: None = Depends(require_permission("plan vs actual", "View")),
) -> SuccessResponse:
    """Plan vs Actual Revenue by Project -- dual-bar chart payload.

    Shaped for ApexCharts ``column``/``bar``: ``categories`` feeds
    ``xaxis.categories`` and ``series`` is consumed as-is by the chart
    component. Two series are returned:

    * **Planned** -- per project, the latest active budget's
      ``projected_revenue / duration_months`` (treated as a flat
      monthly target). Returns 0 when the selected month falls
      outside the budget's execution window
      ``[start_date, start_date + duration_months)``.
    * **Actual** -- per project, Σ ``work_done_submissions.amount``
      where ``status = APPROVED`` and ``decided_at`` falls in the
      selected month.

    Bars are ordered alphabetically by ``project_code`` for stable
    chart rendering. ``projects`` is aligned 1:1 with ``categories``
    so the frontend can resolve a clicked bar back to ``project.id``
    for tooltips / drill-down. Only projects with an active budget
    appear.
    """
    return fetch_plan_vs_actual_revenue(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
    )


@router.get("/projects/plan-vs-actual-cost", response_model=SuccessResponse)
def get_plan_vs_actual_cost(
    filters: Annotated[PlanVsActualCostFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    _: None = Depends(require_permission("plan vs actual", "View")),
) -> SuccessResponse:
    """Plan vs Actual Cost by Project -- dual-bar chart payload.

    Shaped for ApexCharts ``column``/``bar``: ``categories`` feeds
    ``xaxis.categories`` and ``series`` is consumed as-is by the chart
    component. Two series are returned:

    * **Planned** -- per project, the latest active budget's
      ``projected_total_cost / duration_months`` (treated as a flat
      monthly target). Returns 0 when the selected month falls
      outside the budget's execution window
      ``[start_date, start_date + duration_months)``.
    * **Actual** -- per project, Σ vendor-bill allocations
      (``vendor_bill_assignments``) whose parent ``vendor_bills.bill_date``
      falls in the selected month. Uses the same direct-cost helper
      as the P&L by Project report so the two stay consistent.

    Bars are ordered alphabetically by ``project_code`` for stable
    chart rendering. ``projects`` is aligned 1:1 with ``categories``
    so the frontend can resolve a clicked bar back to ``project.id``
    for tooltips / drill-down. Only projects with an active budget
    appear.
    """
    return fetch_plan_vs_actual_cost(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )


@router.get(
    "/projects/monthly-trend/revenue-margin",
    response_model=SuccessResponse,
)
def get_monthly_trend_revenue_margin(
    filters: Annotated[MonthlyTrendRevenueMarginFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    _: None = Depends(require_permission("plan vs actual", "View")),
) -> SuccessResponse:
    """Monthly Trend -- Plan vs Actual Revenue with a Margin % trend line.

    Shaped for ApexCharts mixed bar+line. Wire ``categories`` to
    ``xaxis.categories`` and ``series`` directly to the chart's
    ``series`` prop. Three series are returned:

    * **Planned Revenue** (``column``) -- per month, Σ across all
      budgeted projects of ``projected_revenue / duration_months``,
      only counted for months that fall inside the budget's execution
      window ``[start_date, start_date + duration_months)``.
    * **Actual Revenue** (``column``) -- per month, Σ approved
      ``work_done_submissions.amount`` (bucketed by ``decided_at``),
      scoped to budgeted projects.
    * **Actual Margin %** (``line``) -- per month,
      ``(actual_revenue - actual_cost) / actual_revenue * 100``. The
      cost figure is the vendor-bill allocation Σ used by the P&L and
      Plan vs Actual Cost reports (kept consistent). Returns 0 when
      actual revenue is 0.

    Filter:

    * ``year`` -- four-digit calendar year. Defaults to current year.
      The chart covers all 12 months Jan...Dec of that year.

    X-axis ``categories`` are short month names ("Jan", "Feb", ...).
    """
    return fetch_monthly_trend_revenue_margin(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )


@router.get("/finance/vendor-balance-summary", response_model=SuccessResponse)
def get_vendor_balance_summary(
    filters: Annotated[VendorBalanceFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    projects_db: Session = Depends(get_projects_db),
    _: None = Depends(
        require_permission("Reports - Vendor Balance Summary", "View")
    ),
) -> SuccessResponse:
    """Vendor Balance Summary — paginated, filterable report.

    Per-vendor rollup: ``total_amount`` (all assignment value),
    ``total_billed`` (paid bills), ``wip`` (bills generated but not
    yet paid) and ``open`` (assignments that have not been billed).
    Vendors with ``total_amount == 0`` are excluded unless
    ``include_zero=true``.
    """
    return fetch_vendor_balance_summary(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
        projects_db=projects_db,
    )


@router.get("/finance/pnl-by-project", response_model=SuccessResponse)
def get_pnl_by_project(
    filters: Annotated[PnLByProjectFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    _: None = Depends(
        require_permission("Reports - P&L by Project", "View")
    ),
) -> SuccessResponse:
    """Plan vs Actual by Project — paginated, filterable report.

    For each project that has a budget, returns the plan (budget
    snapshot) vs the actuals recorded during the requested period:

    * **Plan** — ``project_budgets.projected_revenue`` /
      ``projected_total_cost`` (projects DB).
    * **Actual Revenue** — Σ approved ``work_done_submissions.amount``
      attributed to the project's worksites (attendance DB).
    * **Actual Cost** — service vendor-bill allocations
      (reimbursement + attendance DBs).
    * **PM** — most recent ``work_assignments.assigned_by`` resolved
      against ``employees`` (employees DB).

    Filters: ``date_filter`` preset (e.g. ``this_month``) or explicit
    ``from_date`` / ``to_date``, plus ``status`` (budget status —
    draft / submitted / l1_approved / approved / rejected), and
    ``search`` (case-insensitive substring across client name,
    project name, and PM name / employee code).
    """
    return fetch_pnl_by_project(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
    )


@router.get("/vendor/work-done-vs-billed", response_model=SuccessResponse)
def get_work_done_vs_billed(
    filters: Annotated[WorkDoneVsBilledFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
) -> SuccessResponse:
    """Work Done vs Billed — paginated, filterable vendor report.

    Compares the value of work executed against the amount actually
    billed per vendor. ``gap = work_done - billed`` (positive → vendor
    has under-billed, negative → over-billed). ``gap_threshold``
    filters by absolute gap %.
    """
    return fetch_work_done_vs_billed(
        filters=filters,
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
    )


@router.get("/expense/by-employee", response_model=SuccessResponse)
def get_expense_reports_by_employee(
    filters: Annotated[ExpenseByEmployeeFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
) -> SuccessResponse:
    """Expense Reports by Employee — paginated, filterable report.

    Aggregates each employee's reimbursement claims into report count
    and approved / pending / rejected totals. ``min_amount`` filters
    on the derived ``total_claimed``.
    """
    return fetch_expense_reports_by_employee(
        filters=filters,
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
    )


@router.get("/expense/by-category", response_model=SuccessResponse)
def get_expenses_by_category(
    filters: Annotated[ExpenseByCategoryFilter, Query()],
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
) -> SuccessResponse:
    """Expenses by Category — paginated, filterable report.

    Aggregates reimbursement claims by category for the requested
    period / department / project. ``share_percentage`` is each
    category's share of the filtered ``grand_total``.
    """
    return fetch_expenses_by_category(
        filters=filters,
        employees_db=employees_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
    )


@router.get("/po/open-commitments-by-project", response_model=SuccessResponse)
def get_open_commitments_by_project(
    filters: Annotated[OpenCommitmentsByProjectFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
) -> SuccessResponse:
    """Open Commitments by Project — paginated, filterable report.

    For each active project, returns the count of open POs, total
    committed value, billed amount (PAID invoices), open-commitment
    amount, and WIP amount. See
    :class:`app.schemas.reports.OpenCommitmentsByProjectRecord` for
    metric definitions.
    """
    return fetch_open_commitments_by_project(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
    )


@router.get("/wcc/pipeline", response_model=SuccessResponse)
def get_wcc_pipeline_report(
    filters: Annotated[WccPipelineFilter, Query()],
    current_user: dict = Depends(get_current_user),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
) -> SuccessResponse:
    """WCC / Sign-off Pipeline — paginated, filterable report.

    For each pipeline stage, returns the count of WCCs currently in
    that stage, the average dwell-days (since last status change)
    and the Σ of ``wcc_recieving_amt``. Supports filters: ``project``
    (code or name substring), ``stage`` (single stage), and ``period``
    via ``date_filter`` preset or explicit ``from_date`` / ``to_date``
    applied to ``wcc_submissions.created_at``.
    """
    return fetch_wcc_pipeline_report(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
    )
