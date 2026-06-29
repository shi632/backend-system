"""Dashboard analytics API routes.

All endpoints are mounted under `/dashboard` (see `app.main`).

The dashboard module exposes lightweight analytics endpoints intended to
power the dashboard page on the web frontend. Response shapes are kept
compatible with `react-apexcharts` where charts are involved.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
    get_reimbursement_db,
    get_roles_db,
    get_salary_db,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission

from app.crud.dashboard.fetchers import (
    fetch_absent_na_stat,
    fetch_active_employees_stat,
    fetch_critical_alerts,
    fetch_dashboard_visibility,
    fetch_expenses_stat,
    fetch_attendance_trend,
    fetch_headcount_on_site,
    fetch_income_vs_expense,
    fetch_ot_ood_this_week,
    fetch_pending_approvals,
    fetch_pending_approvals_details,
    fetch_pending_wcc_ageing,
    fetch_portfolio_health,
    fetch_wcc_aging_15_days_stat,
    fetch_wcc_pipeline,
    fetch_work_done_plan_vs_actual,
    fetch_work_done_stat,
)
from app.schemas.dashboard import DateFilter, IncomeVsExpenseFilter
from app.utils.response import SuccessResponse

router = APIRouter()


@router.get("/visibility", response_model=SuccessResponse)
def get_dashboard_visibility(
    current_user: SuccessResponse = Depends(get_current_user),
    roles_db: Session = Depends(get_roles_db),
) -> SuccessResponse:
    """Per-widget show/hide flags for the whole dashboard.

    Called once on dashboard mount. The frontend uses the returned
    flags to render only the widgets the user can see and skips firing
    the corresponding widget endpoints when ``show`` is ``False``. The
    13 widget endpoints still enforce permission server-side
    (``require_permission``) as a backstop.
    """
    return fetch_dashboard_visibility(
        current_user=current_user.data,
        roles_db=roles_db,
    )


@router.get("/stats/absent-na", response_model=SuccessResponse)
def get_absent_na_top_stat(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    _: None = Depends(require_permission("Dashboard - Absent NA Tile", "View")),
) -> SuccessResponse:
    """Return the "Absent NA" tile displayed at the top of the dashboard.

    Counts attendance rows finalized as ABSENT_NA for today.
    """
    return fetch_absent_na_stat(attendance_db)


@router.get("/stats/active-employee", response_model=SuccessResponse)
def get_active_employees_top_stat(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    _: None = Depends(
        require_permission("Dashboard - Active Employees Tile", "View")
    ),
) -> SuccessResponse:
    """Return the "Active Employees" tile displayed at the top of the dashboard.

    Counts distinct employees who have a check-in recorded in the
    attendance table for today.
    """
    return fetch_active_employees_stat(attendance_db)


@router.get("/stats/expenses", response_model=SuccessResponse)
def get_expenses_top_stat(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    salary_db: Session = Depends(get_salary_db),
    _: None = Depends(require_permission("Dashboard - Expenses Tile", "View")),
) -> SuccessResponse:
    """Return the "Expenses" tile displayed at the top of the dashboard.

    Current-month total expenses (rupees), aligned with the Income vs
    Expense chart's expense series.
    """
    return fetch_expenses_stat(
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
    )


@router.get("/stats/wd", response_model=SuccessResponse)
def get_work_done_top_stat(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    salary_db: Session = Depends(get_salary_db),
    _: None = Depends(require_permission("Dashboard - Work Done Tile", "View")),
) -> SuccessResponse:
    """Return the "Work Done" tile displayed at the top of the dashboard.

    Current-month Work-Done income (rupees), aligned with the Income
    vs Expense chart's income series.
    """
    return fetch_work_done_stat(
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
    )


@router.get("/stats/wcc-aging", response_model=SuccessResponse)
def get_wcc_aging_top_stat(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    _: None = Depends(require_permission("Dashboard - WCC Aging Tile", "View")),
) -> SuccessResponse:
    """Return the "WCC Aging 15 Days" tile displayed at the top of the dashboard.

    Counts pending WCCs whose age is ≥ 15 days.
    """
    return fetch_wcc_aging_15_days_stat(attendance_db)


@router.get("/pending-approvals", response_model=SuccessResponse)
def get_pending_approvals(
    current_user: SuccessResponse = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    _: None = Depends(require_permission("Dashboard - Pending Approvals", "View")),
) -> SuccessResponse:
    """Return the four pending-approval queue counts for the logged-in user.

    The counts are role-scoped (PM only sees their reportees, OPS
    sees what PM approved, etc.) so the tile matches the items the
    user can actually act on in each module's approval inbox.
    """
    return fetch_pending_approvals(
        current_user=current_user.data,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        roles_db=roles_db,
    )


@router.get("/pending-approvals/details", response_model=SuccessResponse)
def get_pending_approvals_details(
    current_user: SuccessResponse = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    roles_db: Session = Depends(get_roles_db),
    _: None = Depends(require_permission("Dashboard - Pending Approvals", "View")),
) -> SuccessResponse:
    """Return drill-down logs for each pending-approval queue.

    Same role gating as ``/pending-approvals`` — the totals here match
    the tile counts, broken down by employee/vendor with site and
    amount information for the detail page.
    """
    return fetch_pending_approvals_details(
        current_user=current_user.data,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        roles_db=roles_db,
    )


@router.get("/charts/wd-plan-vs-actual", response_model=SuccessResponse)
def get_work_done_plan_vs_actual(
    date_filter: DateFilter = Query(
        DateFilter.LAST_6_MONTHS,
        description="Date range filter for the chart.",
    ),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    _: None = Depends(require_permission("Dashboard - WD Plan vs Actual", "View")),
) -> SuccessResponse:
    """Work Done (Plan vs Actual) dual bar chart.

    `data` is shaped for `react-apexcharts`:
        - `categories` → `options.xaxis.categories`
        - `series`     → `<ReactApexChart series={...} />`
    """
    return fetch_work_done_plan_vs_actual(date_filter, attendance_db, projects_db)


@router.get("/charts/income-vs-expense", response_model=SuccessResponse)
def get_income_vs_expense(
    filters: Annotated[IncomeVsExpenseFilter, Query()],
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    salary_db: Session = Depends(get_salary_db),
    _: None = Depends(require_permission("Dashboard - Income vs Expense", "View")),
) -> SuccessResponse:
    """Income (WD) vs Expense dual bar chart.

    `data` is shaped for `react-apexcharts`:
        - `categories` → `options.xaxis.categories`
        - `series`     → `<ReactApexChart series={...} />`
    """
    return fetch_income_vs_expense(
        filters, attendance_db, projects_db, reimbursement_db, salary_db
    )


@router.get("/charts/portfolio-health", response_model=SuccessResponse)
def get_portfolio_health(
    date_filter: DateFilter = Query(
        DateFilter.LAST_6_MONTHS,
        description="Date range filter for the chart.",
    ),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    _: None = Depends(require_permission("Dashboard - Portfolio Health", "View")),
) -> SuccessResponse:
    """Portfolio Health pie chart \u2014 project counts by status.

    Slices: ``On Track``, ``At Risk``, ``Critical``, ``On Hold``.

    Status comes from an EVM-style dual-index model
    (revenue + site progress) compared against the project's ACTIVE
    budget, prorated onto the selected filter window. See
    :mod:`app.crud.dashboard.portfolio_health` for the math.

    `data` is shaped for `react-apexcharts`:
        - `labels` \u2192 `options.labels`
        - `series` \u2192 `<ReactApexChart series={...} />` (flat number list)
        - `total`  \u2192 convenience count to render in the chart header
        - `projects` \u2192 per-project breakdown for the drill-down view
    """
    return fetch_portfolio_health(date_filter, attendance_db, projects_db)


@router.get("/charts/pending-wcc-ageing", response_model=SuccessResponse)
def get_pending_wcc_ageing(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    _: None = Depends(require_permission("Dashboard - Pending WCC Ageing", "View")),
) -> SuccessResponse:
    """Pending WCC Ageing chart \u2014 snapshot of WCCs currently sitting in
    the ``Pending`` (``READY_FOR_SUBMISSION``) state, bucketed by how
    long each one has been waiting.

    No ``date_filter`` is accepted: aging is always evaluated "as of
    now". Buckets: ``0\u20137 days``, ``8\u201314``, ``15\u201330``, ``31\u201360``, ``60+``.

    `data` is shaped for `react-apexcharts` (use ``type="bar"``,
    ``"line"`` or ``"area"`` on the frontend):
        - `categories` \u2192 `options.xaxis.categories`
        - `series`     \u2192 `<ReactApexChart series={...} />`
        - `total`      \u2192 total pending WCCs right now
    """
    return fetch_pending_wcc_ageing(attendance_db)


@router.get("/charts/wcc-pipeline", response_model=SuccessResponse)
def get_wcc_pipeline(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    _: None = Depends(require_permission("Dashboard - WCC Pipeline", "View")),
) -> SuccessResponse:
    """Sign-off / WCC Pipeline horizontal bar chart.

    Overall counts per pipeline stage: ``Pending``, ``Submitted``,
    ``Accepted``, ``Rejected``, ``Rejected with modification``.

    `data` is shaped for `react-apexcharts` — render as a horizontal
    bar by setting ``options.plotOptions.bar.horizontal = true``:
        - `categories` → `options.xaxis.categories`
        - `series`     → `<ReactApexChart series={...} />`
    """
    return fetch_wcc_pipeline(attendance_db)


@router.get("/headcount-on-site", response_model=SuccessResponse)
def get_headcount_on_site(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    _: None = Depends(require_permission("Dashboard - Headcount on Site", "View")),
) -> SuccessResponse:
    """Headcount on Site (Live) widget.

    Site-wise count of employees who checked in as present today,
    plus a headline grand total. "On site" is resolved via each
    present employee's currently-active work-assignment.
    """
    return fetch_headcount_on_site(attendance_db, projects_db)


@router.get("/charts/attendance-trend", response_model=SuccessResponse)
def get_attendance_trend(
    month: int = Query(
        default_factory=lambda: date.today().month,
        ge=1,
        le=12,
        description="Month (1–12). Defaults to current month.",
    ),
    year: int = Query(
        default_factory=lambda: date.today().year,
        ge=2000,
        le=2100,
        description="Four-digit year. Defaults to current year.",
    ),
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    employees_db: Session = Depends(get_employees_db),
    _: None = Depends(require_permission("Dashboard - Attendance Trend", "View")),
) -> SuccessResponse:
    """Attendance Trend chart — daily Submitted % and Approved % trend lines.

    `data` is shaped for `react-apexcharts` (use ``type="line"`` or
    ``"area"`` on the frontend):
        - `categories` → `options.xaxis.categories` (day numbers)
        - `series`     → `<ReactApexChart series={...} />`
        - `summary`    → headline % shown above the chart
    """
    return fetch_attendance_trend(
        attendance_db=attendance_db,
        employees_db=employees_db,
        month=month,
        year=year,
    )


@router.get("/ot-ood", response_model=SuccessResponse)
def get_ot_ood(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    _: None = Depends(require_permission("Dashboard - OT & OOD", "View")),
) -> SuccessResponse:
    """OT & Out-on-Duty widget (this ISO week).

    Returns two trend stats — ``OT Hours`` and ``OOD Hours`` — each
    with the headline number plus week-over-week percentage change and
    direction (``up`` / ``down`` / ``flat``).
    """
    return fetch_ot_ood_this_week(attendance_db)


@router.get("/critical-alerts", response_model=SuccessResponse)
def get_critical_alerts(
    current_user: dict = Depends(get_current_user),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    salary_db: Session = Depends(get_salary_db),
    _: None = Depends(require_permission("Dashboard - Critical Alerts", "View")),
) -> SuccessResponse:
    """Critical Alerts tile — four leadership-level counters.

    Buckets:
        * ``attendance`` — Attendance NA rows for the previous day
                           (latest finalised tally from the cron)
        * ``project``    — ACTIVE-budget projects whose lifetime actual
                           cost exceeds ``projected_total_cost``
        * ``wcc``        — pending WCCs aged ≥ 15 days
        * ``claims``     — unapproved claims older than 15 days
    """
    return fetch_critical_alerts(
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
    )
