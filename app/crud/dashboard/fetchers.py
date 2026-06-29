"""Fetchers for the Dashboard module.

Fetchers are responsible for pulling raw data from the database / other
services. For now they return mock values so the frontend can integrate
against a stable response contract.
"""

from app.crud.dashboard.builders import (
    build_bar_chart,
    build_pie_chart,
    build_top_stat,
)
from app.crud.dashboard.attendance_trend import compute_attendance_trend
from app.crud.dashboard.critical_alerts import compute_critical_alerts
from app.crud.dashboard.headcount_on_site import compute_headcount_on_site
from app.crud.dashboard.income_vs_expense import compute_income_vs_expense
from app.crud.dashboard.income_vs_expense.expense import (
    compute_expense_by_work_site,
)
from app.crud.dashboard.income_vs_expense.queries import (
    fetch_completed_work_sites,
)
from app.crud.work_done.wip_po_activity import compute_wip_po_activity_total
from app.crud.dashboard.ot_ood import compute_ot_ood
from app.crud.dashboard.pending_approvals import compute_pending_approvals
from app.crud.dashboard.pending_approvals.service import (
    compute_pending_approvals_details,
)
from app.crud.dashboard.portfolio_health import compute_portfolio_health
from app.crud.dashboard.pending_wcc_ageing import compute_pending_wcc_ageing
from app.crud.dashboard.pending_wcc_ageing.queries import (
    fetch_pending_assignments,
)
from app.crud.dashboard.wcc_pipeline import compute_wcc_pipeline
from app.crud.dashboard.wd_plan_vs_actual import compute_wd_plan_vs_actual
from app.models.model import Attendance
from app.schemas.attendance import AttendanceStatus
from app.schemas.dashboard import (
    BarChartResponse,
    ChartSeries,
    DashboardVisibilityResponse,
    DateFilter,
    IncomeVsExpenseFilter,
    PendingApprovalsDetailsResponse,
    PendingApprovalsResponse,
    PendingApprovalsVisibility,
    PieChartResponse,
    TopStat,
    WidgetVisibility,
)
from app.utils.permissions import get_user_feature_codes
from app.utils.response import SuccessResponse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session


# Pending-WCC age in days that flips a row into the "aging" tile. Kept
# at the module level so tweaking the SLA only touches one line.
_WCC_AGING_THRESHOLD_DAYS = 15


def _month_to_date_window() -> tuple[datetime, datetime]:
    """Return ``(start, end)`` for first-of-month .. end-of-today (UTC).

    ``end`` is the start of tomorrow so the window is half-open and
    naturally caps at "today". On day 12 this yields a 12-day window,
    not a 30-day rolling window from the previous month.
    """
    today = datetime.utcnow().date()
    start = datetime(today.year, today.month, 1, tzinfo=timezone.utc)
    tomorrow = today + timedelta(days=1)
    end = datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=timezone.utc)
    return start, end


# ---------------------------------------------------------------------------
# Mock data helpers
# ---------------------------------------------------------------------------

# Project counts per health status, per filter. Slice order is fixed:
# On Track, At Risk, Critical, Hold.
_PORTFOLIO_HEALTH_MOCK: dict = {
    DateFilter.LAST_6_MONTHS: [42, 14, 6, 8],
    DateFilter.THIS_MONTH:    [18, 5, 2, 3],
    DateFilter.PREVIOUS_MONTH:[20, 6, 3, 4],
    DateFilter.PREVIOUS_QUARTER: [35, 11, 5, 7],
    DateFilter.THIS_YEAR:     [50, 17, 8, 10],
}


def fetch_absent_na_stat(attendance_db: Session) -> SuccessResponse:
    """Return the "Absent NA" top stat tile (overall, all-time).

    Total number of attendance rows finalized as ``ABSENT_NA`` across
    the entire history — a running organisation-wide tally, not a
    snapshot of today's absences.
    """
    count = (
        attendance_db.query(func.count(Attendance.id))
        .filter(Attendance.status == AttendanceStatus.ABSENT_NA)
        .scalar()
        or 0
    )
    return SuccessResponse(
        code=200,
        message="Absent NA stat fetched successfully",
        data=build_top_stat(label="Absent NA", value=int(count)),
    )


def fetch_active_employees_stat(attendance_db: Session) -> SuccessResponse:
    """Return the "Active Employees" top stat tile.

    Count of distinct employees who have a check-in recorded in the
    attendance table for today (``checkin_time::date == today``).
    """
    today = date.today()
    count = (
        attendance_db.query(func.count(func.distinct(Attendance.employee_id)))
        .filter(
            Attendance.checkin_time.isnot(None),
            cast(Attendance.checkin_time, Date) == today,
        )
        .scalar()
        or 0
    )
    return SuccessResponse(
        code=200,
        message="Active employees stats fetched successfully",
        data=build_top_stat(label="Active Employees", value=int(count)),
    )


def fetch_expenses_stat(
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
) -> SuccessResponse:
    """Return the "Expenses" top stat tile for the current month (rupees).

    Month-to-date window: first-of-month .. end-of-today. Aggregates
    material + vendor + misc + manpower costs across every work-site
    whose derived completion date falls in that window.
    """
    start, end = _month_to_date_window()

    sites = fetch_completed_work_sites(attendance_db, start, end)
    if not sites:
        total_expense = Decimal("0")
    else:
        site_meta = {s.id: (s.project_id, s.site_id) for s in sites}
        expense_by_ws = compute_expense_by_work_site(
            sites=sites,
            site_meta=site_meta,
            attendance_db=attendance_db,
            projects_db=projects_db,
            reimbursement_db=reimbursement_db,
            salary_db=salary_db,
        )
        total_expense = sum(expense_by_ws.values(), Decimal("0"))

    return SuccessResponse(
        code=200,
        message="Expenses stat fetched successfully",
        data=build_top_stat(label="Expenses", value=int(round(total_expense))),
    )


def fetch_work_done_stat(
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
) -> SuccessResponse:
    """Return the "Work Done" top stat tile for the current month (rupees).

    Sum of ``po_type_activities.amount`` across every assignment that
    is currently in WIP status and whose ``started_at`` falls in the
    month-to-date window (first-of-month .. end-of-today) — i.e., the
    in-flight PO-activity value of work executed so far this month.

    ``reimbursement_db`` and ``salary_db`` are accepted to keep the
    fetcher signature stable for the router; they are unused here.
    """
    del reimbursement_db, salary_db  # signature parity with router

    start, end = _month_to_date_window()

    total_income = compute_wip_po_activity_total(
        attendance_db=attendance_db,
        projects_db=projects_db,
        start=start,
        end=end,
    )
    return SuccessResponse(
        code=200,
        message="Work Done stat fetched successfully",
        data=build_top_stat(label="Work Done", value=int(round(total_income))),
    )


def fetch_wcc_aging_15_days_stat(attendance_db: Session) -> SuccessResponse:
    """Return the "WCC Aging 15 Days" top stat tile.

    Count of currently-pending WCCs whose age is at or beyond the
    :data:`_WCC_AGING_THRESHOLD_DAYS` SLA. Reuses the pending-WCC
    snapshot query so the tile, the aging chart and the SLA all share
    the same definition of "pending".
    """
    rows = fetch_pending_assignments(attendance_db)
    now = datetime.now(timezone.utc)

    aged = 0
    for row in rows:
        pending_at = row.pending_at
        # Postgres timestamptz returns tz-aware datetimes; the guard
        # protects us if a row ever lands without tz info.
        if pending_at.tzinfo is None:
            pending_at = pending_at.replace(tzinfo=timezone.utc)
        if (now - pending_at).days >= _WCC_AGING_THRESHOLD_DAYS:
            aged += 1

    return SuccessResponse(
        code=200,
        message="WCC Aging stat fetched successfully",
        data=build_top_stat(
            label=f"WCC Aging {_WCC_AGING_THRESHOLD_DAYS} Days",
            value=aged,
        ),
    )


def fetch_pending_approvals(
    current_user: dict,
    attendance_db: Session,
    reimbursement_db: Session,
    employees_db: Session,
    roles_db: Session,
) -> SuccessResponse:
    """Return per-queue pending-approval counts for the logged-in user.

    Counts are role-scoped (PM sees only their reportees, etc.) so the
    tile matches what the user would actually find in each module's
    approval inbox.
    """
    data: PendingApprovalsResponse = compute_pending_approvals(
        current_user=current_user,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        roles_db=roles_db,
    )
    return SuccessResponse(
        code=200,
        message="Pending approvals fetched successfully",
        data=data,
    )


def fetch_pending_approvals_details(
    current_user: dict,
    attendance_db: Session,
    reimbursement_db: Session,
    employees_db: Session,
    projects_db: Session,
    roles_db: Session,
) -> SuccessResponse:
    """Return per-queue pending-approval drill-down logs for the user.

    Same role gating as the counts endpoint — the totals here equal the
    counts surfaced on the tile, broken down by employee/vendor and
    enriched with site / amount information for the detail page.
    """
    data: PendingApprovalsDetailsResponse = compute_pending_approvals_details(
        current_user=current_user,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        roles_db=roles_db,
    )
    return SuccessResponse(
        code=200,
        message="Pending approvals details fetched successfully",
        data=data,
    )


def fetch_work_done_plan_vs_actual(
    date_filter: DateFilter,
    attendance_db: Session,
    projects_db: Session,
) -> SuccessResponse:
    """Return Work Done (Plan vs Actual) dual-bar chart data.

    x-axis: month-year (e.g. ``May-2026``)
    y-axis: amount in rupees

    Real implementation lives in
    :mod:`app.crud.dashboard.wd_plan_vs_actual`. This wrapper keeps the
    fetcher surface flat (one function per chart) and shapes the result
    into the universal :class:`SuccessResponse` envelope.
    """
    chart = compute_wd_plan_vs_actual(
        date_filter=date_filter,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )
    return SuccessResponse(
        code=200,
        message="Work Done (Plan vs Actual) fetched successfully",
        data=chart,
    )


def fetch_income_vs_expense(
    filters: IncomeVsExpenseFilter,
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
) -> SuccessResponse:
    """Return Income (WD) vs Expense dual-bar chart data.

    x-axis: month-year (e.g. ``May-2026``)
    y-axis: amount in rupees

    Real implementation lives in
    :mod:`app.crud.dashboard.income_vs_expense`. This wrapper keeps the
    fetcher surface flat (one function per chart) and shapes the result
    into the universal :class:`SuccessResponse` envelope.
    """
    chart = compute_income_vs_expense(
        date_filter=filters.date_filter,
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
    )
    return SuccessResponse(
        code=200,
        message="Income vs Expense fetched successfully",
        data=chart,
    )


def fetch_portfolio_health(
    date_filter: DateFilter,
    attendance_db: Session,
    projects_db: Session,
) -> SuccessResponse:
    """Return Portfolio Health pie-chart data + per-project breakdown.

    Slices: ``On Track``, ``At Risk``, ``Critical``, ``On Hold``.
    ``total`` = total project count for the filter.
    ``projects`` = per-project rows with planned/actual amounts, EVM
    indices and the elapsed ratio used in scoring (drives the
    drill-down view).
    """
    data = compute_portfolio_health(
        date_filter=date_filter,
        today=None,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )
    return SuccessResponse(
        code=200,
        message="Portfolio Health fetched successfully",
        data=data,
    )


def fetch_pending_wcc_ageing(attendance_db: Session) -> SuccessResponse:
    """Return the Pending WCC Ageing chart.

    Snapshot of every WCC currently sitting in
    ``READY_FOR_SUBMISSION``, bucketed by how long it has been waiting.

    x-axis: fixed aging buckets (``0\u20137 days``, ``8\u201314``, ``15\u201330``,
    ``31\u201360``, ``60+``).
    y-axis: count of pending WCCs whose current age falls in the bucket.

    No ``date_filter`` is accepted \u2014 aging is always evaluated "as of
    now". Real implementation lives in
    :mod:`app.crud.dashboard.pending_wcc_ageing`.
    """
    chart = compute_pending_wcc_ageing(attendance_db=attendance_db)
    return SuccessResponse(
        code=200,
        message="Pending WCC Ageing fetched successfully",
        data=chart,
    )


def fetch_wcc_pipeline(attendance_db: Session) -> SuccessResponse:
    """Return Sign-off / WCC Pipeline horizontal bar chart data.

    Real implementation lives in
    :mod:`app.crud.dashboard.wcc_pipeline`. This wrapper keeps the
    fetcher surface flat (one function per chart) and shapes the result
    into the universal :class:`SuccessResponse` envelope.
    """
    chart = compute_wcc_pipeline(attendance_db=attendance_db)
    return SuccessResponse(
        code=200,
        message="WCC Pipeline fetched successfully",
        data=chart,
    )


def fetch_headcount_on_site(
    attendance_db: Session,
    projects_db: Session,
) -> SuccessResponse:
    """Return the live Headcount-on-Site widget data.

    Counts distinct employees who checked in as present today, grouped
    by the work-site of their currently-active assignment. Real
    implementation lives in :mod:`app.crud.dashboard.headcount_on_site`.

    Response shape:
        - ``total_present`` — grand total across all sites (headline number)
        - ``sites``         — list of ``{site_name, headcount}`` sorted
          by headcount descending
    """
    payload = compute_headcount_on_site(
        attendance_db=attendance_db,
        projects_db=projects_db,
    )
    return SuccessResponse(
        code=200,
        message="Headcount on site fetched successfully",
        data=payload,
    )


def fetch_attendance_trend(
    attendance_db: Session,
    employees_db: Session,
    month: int,
    year: int,
) -> SuccessResponse:
    """Return Attendance Trend chart data for the given ``month``/``year``.

    Two trend lines (``Submitted`` and ``Approved``) of daily
    percentages plus a month-to-date headline summary. Real
    implementation lives in :mod:`app.crud.dashboard.attendance_trend`.
    """
    payload = compute_attendance_trend(
        attendance_db=attendance_db,
        employees_db=employees_db,
        month=month,
        year=year,
    )
    return SuccessResponse(
        code=200,
        message="Attendance Trend fetched successfully",
        data=payload,
    )


def fetch_ot_ood_this_week(attendance_db: Session) -> SuccessResponse:
    """Return OT & Out-on-Duty widget data for the current ISO week.

    Two trend stats: ``OT Hours`` and ``OOD Hours`` — each with the
    week's headline value plus week-over-week ``change_pct`` and
    direction. Real implementation lives in
    :mod:`app.crud.dashboard.ot_ood`.
    """
    payload = compute_ot_ood(attendance_db=attendance_db)
    return SuccessResponse(
        code=200,
        message="OT & OOD fetched successfully",
        data=payload,
    )


def fetch_critical_alerts(
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
) -> SuccessResponse:
    """Return the Critical Alerts tile payload.

    Aggregates four leadership-level alerts (Attendance NA today,
    Project Cost Overrun, WCC Aging >= 15d, Claims Aging >= 15d) into
    the bucketed shape consumed by the dashboard.
    """
    payload = compute_critical_alerts(
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        salary_db=salary_db,
    )
    return SuccessResponse(
        code=200,
        message="Critical alerts fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Dashboard visibility (client-bootstrap)
# ---------------------------------------------------------------------------

# Schema field -> feature_code seeded in alembic_roles migrations
# d2b3c4e5f6a7 (pending-approvals) and e3c4d5e6f7b8 (KPIs). The keys
# here mirror :class:`DashboardVisibilityResponse` so adding a new
# widget is just: add the field on the schema, add the (field, code)
# tuple here, seed the feature row.
_KPI_CODES: list[tuple[str, str]] = [
    ("absent_na",          "dashboard.kpi.absent_na"),
    ("active_employees",   "dashboard.kpi.active_employees"),
    ("expenses",           "dashboard.kpi.expenses"),
    ("work_done",          "dashboard.kpi.work_done"),
    ("wcc_aging",          "dashboard.kpi.wcc_aging"),
    ("wd_plan_vs_actual",  "dashboard.chart.wd_plan_vs_actual"),
    ("income_vs_expense",  "dashboard.chart.income_vs_expense"),
    ("portfolio_health",   "dashboard.chart.portfolio_health"),
    ("pending_wcc_ageing", "dashboard.chart.pending_wcc_ageing"),
    ("wcc_pipeline",       "dashboard.chart.wcc_pipeline"),
    ("attendance_trend",   "dashboard.chart.attendance_trend"),
    ("headcount_on_site",  "dashboard.widget.headcount_on_site"),
    ("ot_ood",             "dashboard.widget.ot_ood"),
    ("critical_alerts",    "dashboard.widget.critical_alerts"),
]

_PENDING_APPROVALS_CODES: list[tuple[str, str]] = [
    ("attendance",     "dashboard.pending_approvals.attendance"),
    ("reimbursement",  "dashboard.pending_approvals.reimbursement"),
    ("vendor",         "dashboard.pending_approvals.vendor"),
    ("work_done",      "dashboard.pending_approvals.work_done"),
    ("po",             "dashboard.pending_approvals.po"),
    ("vendor_bill",    "dashboard.pending_approvals.vendor_bill"),
    ("transport_bill", "dashboard.pending_approvals.transport_bill"),
    ("wcc",            "dashboard.pending_approvals.wcc"),
]


def fetch_dashboard_visibility(
    current_user: dict,
    roles_db: Session,
) -> SuccessResponse:
    """Return per-widget show/hide flags for the whole dashboard.

    Single-query bootstrap: the frontend calls this once on dashboard
    mount, then only fires the widget endpoints whose ``show`` is
    ``True``. Avoids a fan-out of 13 widget requests followed by 403s
    for the ones the user can't see.
    """
    codes = get_user_feature_codes(roles_db, current_user)

    kpi_kwargs = {
        field: WidgetVisibility(show=code in codes)
        for field, code in _KPI_CODES
    }
    pending_kwargs = {
        field: WidgetVisibility(show=code in codes)
        for field, code in _PENDING_APPROVALS_CODES
    }
    data = DashboardVisibilityResponse(
        **kpi_kwargs,
        pending_approvals=PendingApprovalsVisibility(
            show="dashboard.pending_approvals" in codes,
            **pending_kwargs,
        ),
    )
    return SuccessResponse(
        code=200,
        message="Dashboard visibility fetched successfully",
        data=data,
    )
