"""Fetchers for the Reports module.

Thin wrappers that call into per-report services and wrap the result
in a :class:`SuccessResponse`. Mirrors the dashboard pattern
(``app/crud/dashboard/fetchers.py``).
"""

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.reports.builders import (
    build_eac_etc_forecast,
    build_earned_value,
    build_expense_by_category,
    build_expense_by_employee,
    build_late_early_departure,
    build_monthly_attendance_summary,
    build_out_on_duty,
    build_pnl_by_project,
    build_site_headcount,
    build_vendor_balance,
    build_work_done_vs_billed,
    build_workforce_cost,
)
from app.crud.reports.finance.pnl_by_project.service import (
    compute_pnl_by_project,
)
from app.crud.reports.attendance.monthly_summary.service import (
    compute_monthly_attendance_summary,
)
from app.crud.reports.attendance.site_wise_headcount.service import (
    compute_site_wise_headcount,
)
from app.crud.reports.attendance.out_on_duty.service import (
    compute_out_on_duty,
)
from app.crud.reports.attendance.late_early_departure.service import (
    compute_late_early_departure,
)
from app.crud.reports.attendance.workforce_cost.service import (
    compute_workforce_cost,
)
from app.crud.reports.vendor.work_done_vs_billed.service import (
    compute_work_done_vs_billed,
)
from app.crud.reports.expense.by_employee.service import (
    compute_expense_reports_by_employee,
)
from app.crud.reports.expense.by_category.service import (
    compute_expenses_by_category,
)
from app.crud.reports.projects.earned_value.service import (
    compute_earned_value,
)
from app.crud.reports.projects.eac_etc_forecast.service import (
    compute_eac_etc_forecast,
)
from app.crud.reports.projects.comparison.service import (
    compute_project_comparison,
)
from app.crud.reports.projects.plan_vs_actual_revenue.service import (
    compute_plan_vs_actual_revenue,
)
from app.crud.reports.projects.plan_vs_actual_cost.service import (
    compute_plan_vs_actual_cost,
)
from app.crud.reports.projects.monthly_trend_revenue_margin.service import (
    compute_monthly_trend_revenue_margin,
)
from app.schemas.reports._common import (
    EmployeeRef,
    ProjectRef,
    SiteRef,
    VendorRef,
)
from app.schemas.reports.attendance import (
    LateEarlyDepartureFilter,
    LateEarlyDepartureRecord,
    MonthlyAttendanceFilter,
    MonthlyAttendanceRecord,
    OutOnDutyFilter,
    OutOnDutyRecord,
    SiteHeadcountFilter,
    SiteHeadcountRecord,
    WorkforceCostFilter,
    WorkforceCostRecord,
)
from app.schemas.reports.expense import (
    ExpenseByCategoryFilter,
    ExpenseByCategoryRecord,
    ExpenseByEmployeeFilter,
    ExpenseByEmployeeRecord,
    ExpenseReportStatus,
)
from app.schemas.reports.finance import (
    PnLByProjectFilter,
    VendorBalanceFilter,
    VendorBalanceRecord,
)
from app.schemas.reports.projects import (
    EacEtcForecastFilter,
    EacEtcForecastRecord,
    EacFormula,
    EarnedValueFilter,
    EarnedValueRecord,
    MonthlyTrendRevenueMarginFilter,
    PlanVsActualCostFilter,
    PlanVsActualRevenueFilter,
    ProjectComparisonFilter,
)
from app.schemas.reports.vendor import (
    WorkDoneVsBilledFilter,
    WorkDoneVsBilledRecord,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import get_date_range_from_filter


# ---------------------------------------------------------------------------
# Mock data
# ---------------------------------------------------------------------------

# Each tuple: (employee_id, name, designation, site, department,
#              present, absent, leave, out_on_duty, late)
_MONTHLY_ATTENDANCE_MOCK: list = [
    (2849856, "Ravi Kumar",      "Site Engineer",   "Site-A Steelplant", "Civil",       21, 4, 0, 0, 3),
    (2849857, "Anita Sharma",    "Project Manager", "Site-B Refinery",   "Operations",  23, 1, 1, 0, 0),
    (2849858, "Mohammed Iqbal",  "Supervisor",      "Site-C Highway",    "Civil",       20, 2, 2, 1, 1),
    (2849859, "Priya Nair",      "Quality Engineer","Site-D Metro",      "QA/QC",       24, 0, 0, 1, 2),
    (2849860, "Sandeep Singh",   "Foreman",         "Site-E Bridge",     "Civil",       18, 5, 1, 0, 4),
    (2849861, "Lakshmi Iyer",    "HR Executive",    "Site-F Mall",       "HR",          22, 1, 2, 0, 1),
]


def _matches(record: tuple, site: Optional[str], department: Optional[str],
             designation: Optional[str]) -> bool:
    """Case-insensitive equality match on the three free-text filters."""
    _, _, rec_designation, rec_site, rec_department, *_ = record
    if site and rec_site.lower() != site.lower():
        return False
    if department and rec_department.lower() != department.lower():
        return False
    if designation and rec_designation.lower() != designation.lower():
        return False
    return True


def _to_record(row: tuple) -> MonthlyAttendanceRecord:
    (
        employee_id, name, designation, _site, _department,
        present, absent, leave_count, out_on_duty, late,
    ) = row
    working_days = present + absent + leave_count + out_on_duty
    pct = round((present / working_days) * 100) if working_days else 0
    return MonthlyAttendanceRecord(
        employee_id=employee_id,
        name=name,
        designation=designation,
        present=present,
        absent=absent,
        leave=leave_count,
        out_on_duty=out_on_duty,
        late=late,
        attendance_percentage=f"{pct}%",
    )


def fetch_monthly_attendance_summary(
    filters: MonthlyAttendanceFilter,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
) -> SuccessResponse:
    """Return a paginated Monthly Attendance Summary for the given month.

    Delegates the real cross-DB aggregation to
    :func:`app.crud.reports.attendance.monthly_summary.service.compute_monthly_attendance_summary`.
    """
    payload = compute_monthly_attendance_summary(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )
    return SuccessResponse(
        code=200,
        message="Monthly attendance summary fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Site-wise Headcount
# ---------------------------------------------------------------------------

# Each tuple: (id, site_id, site_name, region, designation,
#              supervisors, workers)
_SITE_HEADCOUNT_MOCK: list = [
    (949494, "X1", "Site-A Steelplant", "North", "Site Engineer",   13, 133),
    (949495, "X2", "Site-B Refinery",   "North", "Project Manager", 18, 266),
    (949496, "X3", "Site-C Highway",    "East",  "Supervisor",      11, 187),
    (949497, "X4", "Site-D Metro",      "West",  "Quality Engineer",16, 240),
    (949498, "X5", "Site-E Bridge",     "South", "Foreman",          7,  87),
    (949499, "X6", "Site-F Mall",       "West",  "HR Executive",     8,  95),
]


def _site_matches(
    row: tuple,
    site: Optional[str],
    region: Optional[str],
    designation: Optional[str],
) -> bool:
    """Case-insensitive equality match. ``site`` matches either site_id or name."""
    _, site_id, site_name, rec_region, rec_designation, *_ = row
    if site and site.lower() not in (site_id.lower(), site_name.lower()):
        return False
    if region and rec_region.lower() != region.lower():
        return False
    if designation and rec_designation.lower() != designation.lower():
        return False
    return True


def _to_site_headcount_record(row: tuple, date_str: str) -> SiteHeadcountRecord:
    (
        site_pk, site_id, site_name, _region, _designation,
        supervisors, workers,
    ) = row
    return SiteHeadcountRecord(
        site=SiteRef(id=site_pk, site_id=site_id, site_name=site_name),
        date=date_str,
        head_count=supervisors + workers,
        supervisors=supervisors,
        workers=workers,
    )


def fetch_site_wise_headcount(
    filters: SiteHeadcountFilter,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
) -> SuccessResponse:
    """Return a paginated Site-wise Headcount report.

    Delegates the real cross-DB aggregation to
    :func:`app.crud.reports.attendance.site_wise_headcount.service.compute_site_wise_headcount`.
    """
    payload = compute_site_wise_headcount(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )
    return SuccessResponse(
        code=200,
        message="Site-wise headcount fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Out-on-Duty (OOD) Report
# ---------------------------------------------------------------------------

# Each tuple: (employee_id, name, designation, location,
#              ood_count, total_hours, purposes)
_OOD_MOCK: list = [
    (2849856, "Ravi Kumar",     "Site Engineer",    "Site-A Steelplant", 6, 38.5, ["Client Visit", "Material Pickup"]),
    (2849857, "Anita Sharma",   "Project Manager",  "Site-B Refinery",   9, 61.0, ["Client Visit", "Vendor Meeting", "Inspection"]),
    (2849858, "Mohammed Iqbal", "Supervisor",       "Site-C Highway",    3, 14.5, ["Material Pickup"]),
    (2849859, "Priya Nair",     "Quality Engineer", "Site-D Metro",      5, 28.0, ["Inspection", "Audit"]),
    (2849860, "Sandeep Singh",  "Foreman",          "Site-E Bridge",     2,  9.0, ["Material Pickup"]),
    (2849861, "Lakshmi Iyer",   "HR Executive",     "Site-F Mall",       4, 18.5, ["Government Office", "Vendor Meeting"]),
]


def _ood_matches(
    row: tuple,
    purpose: Optional[str],
    location: Optional[str],
    min_frequency: Optional[int],
) -> bool:
    """Substring/threshold match on the OOD filters."""
    _, _, _, rec_location, ood_count, _total, purposes = row
    if purpose:
        needle = purpose.lower()
        if not any(needle in p.lower() for p in purposes):
            return False
    if location and location.lower() not in rec_location.lower():
        return False
    if min_frequency is not None and ood_count < min_frequency:
        return False
    return True


def _to_ood_record(row: tuple) -> OutOnDutyRecord:
    (
        employee_id, name, designation, _location,
        ood_count, total_hours, purposes,
    ) = row
    avg = round(total_hours / ood_count, 2) if ood_count else 0.0
    return OutOnDutyRecord(
        employee=EmployeeRef(
            employee_id=employee_id, name=name, designation=designation,
        ),
        ood_count=ood_count,
        total_hours=total_hours,
        avg_hours_per_ood=avg,
        purposes=purposes,
    )


def fetch_out_on_duty_report(
    filters: OutOnDutyFilter,
    employees_db: Session,
    attendance_db: Session,
) -> SuccessResponse:
    """Return a paginated Out-on-Duty report.

    Delegates the real aggregation to
    :func:`app.crud.reports.attendance.out_on_duty.service.compute_out_on_duty`.
    """
    payload = compute_out_on_duty(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
    )
    return SuccessResponse(
        code=200,
        message="Out-on-duty report fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Late Arrival / Early Departure Report
# ---------------------------------------------------------------------------

_MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

# Each tuple: (employee_id, name, designation, site,
#              late_days, early_departures, present)
_LATE_EARLY_MOCK: list = [
    (2849856, "Ravi Kumar",     "Site Engineer",    "Site-A Steelplant", 3, 1, 21),
    (2849857, "Anita Sharma",   "Project Manager",  "Site-B Refinery",   0, 0, 23),
    (2849858, "Mohammed Iqbal", "Supervisor",       "Site-C Highway",    1, 2, 20),
    (2849859, "Priya Nair",     "Quality Engineer", "Site-D Metro",      2, 0, 24),
    (2849860, "Sandeep Singh",  "Foreman",          "Site-E Bridge",     4, 3, 18),
    (2849861, "Lakshmi Iyer",   "HR Executive",     "Site-F Mall",       1, 1, 22),
]


def _punctuality_pct(present: int, late_days: int) -> int:
    """Punctuality % = on-time present days / present days. 0 when no present."""
    if present <= 0:
        return 0
    on_time = max(present - late_days, 0)
    return round((on_time / present) * 100)


def _late_early_matches(
    row: tuple,
    employee: Optional[str],
    site: Optional[str],
    min_late_days: Optional[int],
    min_early_departures: Optional[int],
    min_present: Optional[int],
    min_punctuality_percentage: Optional[int],
) -> bool:
    """Substring match (employee/site) + min-value thresholds."""
    (
        employee_id, name, _designation, rec_site,
        late_days, early_dep, present,
    ) = row
    if employee:
        needle = employee.lower()
        if needle not in str(employee_id) and needle not in name.lower():
            return False
    if site and site.lower() not in rec_site.lower():
        return False
    if min_late_days is not None and late_days < min_late_days:
        return False
    if min_early_departures is not None and early_dep < min_early_departures:
        return False
    if min_present is not None and present < min_present:
        return False
    if min_punctuality_percentage is not None:
        if _punctuality_pct(present, late_days) < min_punctuality_percentage:
            return False
    return True


def _to_late_early_record(row: tuple, period_label: str) -> LateEarlyDepartureRecord:
    (
        employee_id, name, designation, rec_site,
        late_days, early_departures, present,
    ) = row
    return LateEarlyDepartureRecord(
        employee=EmployeeRef(
            employee_id=employee_id, name=name, designation=designation,
        ),
        month=period_label,
        site=rec_site,
        late_days=late_days,
        early_departures=early_departures,
        present=present,
        punctuality_percentage=_punctuality_pct(present, late_days),
    )


def fetch_late_early_departure_report(
    filters: LateEarlyDepartureFilter,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
) -> SuccessResponse:
    """Return a paginated Late Arrival / Early Departure report.

    Delegates the real aggregation to
    :func:`app.crud.reports.attendance.late_early_departure.service.compute_late_early_departure`.
    """
    payload = compute_late_early_departure(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )
    return SuccessResponse(
        code=200,
        message="Late arrival / early departure report fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Workforce Cost by Project
# ---------------------------------------------------------------------------

# Each tuple: (project_id, project_code, project_name,
#              employee_id, name, designation, department,
#              allocated_hours, hourly_rate)
_WORKFORCE_COST_MOCK: list = [
    (701, "PRJ-001", "Steelplant Phase 1",   2849856, "Ravi Kumar",     "Site Engineer",    "Civil",      168.0, 450.0),
    (701, "PRJ-001", "Steelplant Phase 1",   2849858, "Mohammed Iqbal", "Supervisor",       "Civil",      152.0, 380.0),
    (702, "PRJ-002", "Refinery Expansion",   2849857, "Anita Sharma",   "Project Manager",  "Operations", 184.0, 850.0),
    (703, "PRJ-003", "Highway NH-44",        2849860, "Sandeep Singh",  "Foreman",          "Civil",      176.0, 320.0),
    (704, "PRJ-004", "Metro Line 3",         2849859, "Priya Nair",     "Quality Engineer", "QA/QC",      160.0, 520.0),
    (705, "PRJ-005", "Mall Construction",    2849861, "Lakshmi Iyer",   "HR Executive",     "HR",          88.0, 290.0),
]


def _workforce_cost_matches(
    row: tuple,
    project: Optional[str],
    department: Optional[str],
) -> bool:
    """Substring match on project (code or name) and department."""
    (
        _project_id, project_code, project_name,
        _employee_id, _name, _designation, rec_department,
        _allocated_hours, _hourly_rate,
    ) = row
    if project:
        needle = project.lower()
        if needle not in project_code.lower() and needle not in project_name.lower():
            return False
    if department and department.lower() not in rec_department.lower():
        return False
    return True


def _to_workforce_cost_record(row: tuple) -> WorkforceCostRecord:
    (
        project_id, project_code, project_name,
        employee_id, name, designation, _department,
        allocated_hours, hourly_rate,
    ) = row
    labor_cost = round(allocated_hours * hourly_rate, 2)
    return WorkforceCostRecord(
        project=ProjectRef(
            id=project_id,
            project_code=project_code,
            project_name=project_name,
        ),
        employee=EmployeeRef(
            employee_id=employee_id, name=name, designation=designation,
        ),
        allocated_hours=allocated_hours,
        labor_cost=labor_cost,
    )


def fetch_workforce_cost_by_project(
    filters: WorkforceCostFilter,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    salary_db: Session,
) -> SuccessResponse:
    """Return a paginated Workforce Cost by Project report.

    Delegates the real aggregation to
    :func:`app.crud.reports.attendance.workforce_cost.service.compute_workforce_cost`.
    """
    payload = compute_workforce_cost(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        salary_db=salary_db,
    )
    return SuccessResponse(
        code=200,
        message="Workforce cost by project fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Earned Value / EAC-ETC Forecast (shared mock data)
# ---------------------------------------------------------------------------

# Each tuple: (project_id, project_code, project_name, bac, pv, ev, ac)
#   BAC = Budget At Completion
#   PV  = Planned Value to date
#   EV  = Earned Value to date
#   AC  = Actual Cost to date
_PROJECT_FINANCE_MOCK: list = [
    (701, "PRJ-001", "Steelplant Phase 1", 12_000_000.0, 4_800_000.0, 4_320_000.0, 4_500_000.0),
    (702, "PRJ-002", "Refinery Expansion", 25_500_000.0, 9_180_000.0, 9_690_000.0, 9_300_000.0),
    (703, "PRJ-003", "Highway NH-44",       8_750_000.0, 3_500_000.0, 3_150_000.0, 3_650_000.0),
    (704, "PRJ-004", "Metro Line 3",       18_200_000.0, 5_460_000.0, 5_460_000.0, 5_200_000.0),
    (705, "PRJ-005", "Mall Construction",   6_400_000.0, 2_560_000.0, 2_240_000.0, 2_400_000.0),
]


def _project_matches(row: tuple, project: Optional[str]) -> bool:
    """Case-insensitive substring match on project code or name."""
    _, project_code, project_name, *_ = row
    if not project:
        return True
    needle = project.lower()
    return needle in project_code.lower() or needle in project_name.lower()


def _safe_div(a: float, b: float) -> float:
    """Return ``a / b`` rounded to 4 dp, or 0.0 when ``b`` is zero."""
    return round(a / b, 4) if b else 0.0


def _to_earned_value_record(
    row: tuple,
    as_of_date: str,
    wbs_level: int,
) -> EarnedValueRecord:
    project_id, project_code, project_name, bac, pv, ev, ac = row
    sv = round(ev - pv, 2)
    cv = round(ev - ac, 2)
    return EarnedValueRecord(
        project=ProjectRef(
            id=project_id,
            project_code=project_code,
            project_name=project_name,
        ),
        as_of_date=as_of_date,
        wbs_level=wbs_level,
        bac=bac,
        pv=pv,
        ev=ev,
        ac=ac,
        sv=sv,
        cv=cv,
        spi=_safe_div(ev, pv),
        cpi=_safe_div(ev, ac),
    )


def fetch_earned_value_report(
    filters: EarnedValueFilter,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
):
    """Return a paginated Earned Value report.

    BAC is sourced from the latest active :class:`ProjectBudget`
    revision; AC from service-type vendor bills allocated to the
    project via ``vendor_bill_assignments``; PV from the elapsed
    schedule fraction; and EV from the completed-vs-total worksite
    ratio. Derived indices (SV, CV, SPI, CPI) follow PMBOK.
    """
    payload = compute_earned_value(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )
    return SuccessResponse(
        code=200,
        message="Earned value report fetched successfully",
        data=payload,
    )


def _compute_eac_etc(
    bac: float, pv: float, ev: float, ac: float, formula: EacFormula,
) -> tuple:
    """Return ``(eac, etc, cpi)`` for the given formula variant.

    Formulas (PMBOK):
        * ``cpi``     — EAC = BAC / CPI;       ETC = EAC − AC.
        * ``average`` — EAC = AC + (BAC − EV); ETC = BAC − EV.
        * ``spi_cpi`` — EAC = AC + (BAC − EV) / (CPI × SPI); ETC = EAC − AC.
    Any divide-by-zero collapses to ``EAC = BAC`` and ``ETC = BAC − AC``.
    """
    cpi = _safe_div(ev, ac)
    spi = _safe_div(ev, pv)

    if formula == EacFormula.AVERAGE:
        eac = ac + (bac - ev)
        etc = bac - ev
    elif formula == EacFormula.SPI_CPI:
        denom = cpi * spi
        if denom <= 0:
            eac = bac
            etc = bac - ac
        else:
            eac = ac + (bac - ev) / denom
            etc = eac - ac
    else:  # EacFormula.CPI (default)
        if cpi <= 0:
            eac = bac
            etc = bac - ac
        else:
            eac = bac / cpi
            etc = eac - ac

    return round(eac, 2), round(etc, 2), cpi


def _to_eac_etc_record(
    row: tuple,
    as_of_label: str,
    formula: EacFormula,
) -> EacEtcForecastRecord:
    project_id, project_code, project_name, bac, pv, ev, ac = row
    eac, etc, cpi = _compute_eac_etc(bac, pv, ev, ac, formula)
    vac = round(bac - eac, 2)
    return EacEtcForecastRecord(
        project=ProjectRef(
            id=project_id,
            project_code=project_code,
            project_name=project_name,
        ),
        as_of_month=as_of_label,
        formula_variant=formula.value,
        bac=bac,
        ev=ev,
        ac=ac,
        cpi=cpi,
        etc=etc,
        eac=eac,
        vac=vac,
    )


def fetch_eac_etc_forecast(
    filters: EacEtcForecastFilter,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
):
    """Return a paginated EAC / ETC Forecast report.

    Snapshots are taken as of the last day of the requested
    ``as_of_month`` / ``as_of_year``. EAC / ETC are computed via the
    selected PMBOK formula variant and shared with the Earned Value
    report's underlying (BAC, PV, EV, AC) snapshot.
    """
    payload = compute_eac_etc_forecast(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )
    return SuccessResponse(
        code=200,
        message="EAC / ETC forecast fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Vendor Balance Summary
# ---------------------------------------------------------------------------


def fetch_vendor_balance_summary(
    filters: VendorBalanceFilter,
    employees_db,
    attendance_db,
    reimbursement_db,
    projects_db,
):
    """Return a paginated Vendor Balance Summary report.

    Real implementation lives in
    ``app.crud.reports.finance.vendor_balance.compute_vendor_balance_summary``.
    This thin wrapper exists so the router stays decoupled from the
    service-layer import.
    """
    from app.crud.reports.finance.vendor_balance import (  # noqa: E402
        compute_vendor_balance_summary,
    )

    payload = compute_vendor_balance_summary(
        filters=filters,
        employees_db=employees_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
        projects_db=projects_db,
    )
    return SuccessResponse(
        code=200,
        message="Vendor balance summary fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# P&L by Project
# ---------------------------------------------------------------------------


def fetch_pnl_by_project(
    filters: PnLByProjectFilter,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
    employees_db: Session,
):
    """Return a paginated Plan vs Actual by Project report.

    Date-range handling:
        * ``date_filter`` preset overrides ``from_date`` / ``to_date``.
        * Otherwise both ``from_date`` and ``to_date`` are required
          together — supplying only one returns an :class:`ErrorResponse`.
        * When no date filter is supplied, all historical actuals are
          aggregated.

    The ``status`` filter restricts results to projects whose latest
    active budget is in the requested ``BudgetStatus``.

    Delegates the cross-DB query work to
    :func:`app.crud.reports.finance.pnl_by_project.service.compute_pnl_by_project`.
    """
    from_raw, to_raw = filters.from_date, filters.to_date

    if filters.date_filter:
        preset_from, preset_to = get_date_range_from_filter(filters.date_filter)
        from_raw = preset_from.isoformat() if preset_from else None
        to_raw = preset_to.isoformat() if preset_to else None

    if (from_raw and not to_raw) or (to_raw and not from_raw):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
        )

    from_date = date.fromisoformat(from_raw) if from_raw else None
    to_date = date.fromisoformat(to_raw) if to_raw else None

    try:
        payload = compute_pnl_by_project(
            filters=filters,
            from_date=from_date,
            to_date=to_date,
            projects_db=projects_db,
            attendance_db=attendance_db,
            reimbursement_db=reimbursement_db,
            employees_db=employees_db,
        )
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc))

    return SuccessResponse(
        code=200,
        message="Plan vs Actual by project fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Project Comparison (Plan vs Actual aggregate snapshot)
# ---------------------------------------------------------------------------


def fetch_project_comparison(
    filters: ProjectComparisonFilter,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
):
    """Return the aggregate Project Comparison snapshot.

    Date-range handling mirrors :func:`fetch_pnl_by_project`:

        * ``date_filter`` preset overrides ``from_date`` / ``to_date``.
        * Otherwise both ``from_date`` and ``to_date`` are required
          together -- supplying only one returns an :class:`ErrorResponse`.
        * When no date filter is supplied, all historical actuals are
          aggregated.
    """
    from_raw, to_raw = filters.from_date, filters.to_date

    if filters.date_filter:
        preset_from, preset_to = get_date_range_from_filter(filters.date_filter)
        from_raw = preset_from.isoformat() if preset_from else None
        to_raw = preset_to.isoformat() if preset_to else None

    if (from_raw and not to_raw) or (to_raw and not from_raw):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
        )

    from_date_val = date.fromisoformat(from_raw) if from_raw else None
    to_date_val = date.fromisoformat(to_raw) if to_raw else None

    try:
        payload = compute_project_comparison(
            from_date=from_date_val,
            to_date=to_date_val,
            projects_db=projects_db,
            attendance_db=attendance_db,
            reimbursement_db=reimbursement_db,
        )
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc))

    return SuccessResponse(
        code=200,
        message="Project comparison fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Plan vs Actual Revenue by Project (dual-bar chart)
# ---------------------------------------------------------------------------


def fetch_plan_vs_actual_revenue(
    filters: PlanVsActualRevenueFilter,
    projects_db: Session,
    attendance_db: Session,
):
    """Return the Plan vs Actual Revenue by Project payload for one month."""

    try:
        payload = compute_plan_vs_actual_revenue(
            month=filters.month,
            year=filters.year,
            projects_db=projects_db,
            attendance_db=attendance_db,
        )
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc))

    return SuccessResponse(
        code=200,
        message="Plan vs actual revenue fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Plan vs Actual Cost by Project (dual-bar chart)
# ---------------------------------------------------------------------------


def fetch_plan_vs_actual_cost(
    filters: PlanVsActualCostFilter,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
):
    """Return the Plan vs Actual Cost by Project payload for one month."""

    try:
        payload = compute_plan_vs_actual_cost(
            month=filters.month,
            year=filters.year,
            projects_db=projects_db,
            attendance_db=attendance_db,
            reimbursement_db=reimbursement_db,
        )
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc))

    return SuccessResponse(
        code=200,
        message="Plan vs actual cost fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Monthly Trend -- Plan vs Actual Revenue & Margin %
# ---------------------------------------------------------------------------


def fetch_monthly_trend_revenue_margin(
    filters: MonthlyTrendRevenueMarginFilter,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
):
    """Return the Monthly Trend (Revenue & Margin %) chart payload."""

    try:
        payload = compute_monthly_trend_revenue_margin(
            year=filters.year,
            projects_db=projects_db,
            attendance_db=attendance_db,
            reimbursement_db=reimbursement_db,
        )
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc))

    return SuccessResponse(
        code=200,
        message="Monthly trend fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Work Done vs Billed
# ---------------------------------------------------------------------------

# Each tuple: (vendor_id, vendor_code, vendor_name, vendor_type,
#              project_code, project_name, work_done, billed)
_WORK_DONE_VS_BILLED_MOCK: list = [
    (3101, "V-001", "BluePeak Subcontractors",      "subcontractor",    "PRJ-001", "Steelplant Phase 1", 4_500_000.00, 3_980_000.00),
    (3102, "V-002", "Apex Steel Supplies",          "supplier",         "PRJ-002", "Refinery Expansion", 2_100_000.00, 2_100_000.00),
    (3103, "V-003", "Helix Engineering Consultants","consultant",       "PRJ-004", "Metro Line 3",         850_000.00,   620_000.00),
    (3104, "V-004", "FleetWorks Equipment Rental",  "equipment_rental", "PRJ-001", "Steelplant Phase 1", 1_320_000.00, 1_480_000.00),
    (3105, "V-005", "Northwind Logistics",          "service_provider", "PRJ-003", "Highway NH-44",        540_000.00,   540_000.00),
    (3106, "V-006", "Zenith Cement Co.",            "supplier",         "PRJ-002", "Refinery Expansion", 3_750_000.00, 3_200_000.00),
]


def _wdvb_matches(
    row: tuple,
    project: Optional[str],
    vendor_type: Optional[str],
) -> bool:
    """Filter by project (substring on code or name) + vendor type."""
    (
        _vendor_id, _vendor_code, _vendor_name, rec_type,
        rec_project_code, rec_project_name,
        _work_done, _billed,
    ) = row
    if vendor_type and rec_type != vendor_type:
        return False
    if project:
        needle = project.lower()
        if (
            needle not in rec_project_code.lower()
            and needle not in rec_project_name.lower()
        ):
            return False
    return True


def _to_wdvb_record(row: tuple) -> WorkDoneVsBilledRecord:
    (
        vendor_id, vendor_code, vendor_name, vendor_type,
        _project_code, _project_name,
        work_done, billed,
    ) = row
    gap = round(work_done - billed, 2)
    gap_pct = round((gap / work_done) * 100, 2) if work_done else 0.0
    return WorkDoneVsBilledRecord(
        vendor=VendorRef(
            id=vendor_id, vendor_code=vendor_code, vendor_name=vendor_name,
        ),
        type=vendor_type,
        work_done=work_done,
        billed=billed,
        gap=gap,
        gap_percentage=gap_pct,
    )


def fetch_work_done_vs_billed(
    filters: WorkDoneVsBilledFilter,
    employees_db: Session,
    reimbursement_db: Session,
):
    """Return a paginated Work Done vs Billed vendor report.

    Date-range follows the standard preset > explicit > today rule and
    rejects partial ranges with a 400. ``gap_threshold`` filters rows
    by ``abs(gap_percentage) >= threshold`` after derivation. The real
    aggregation lives in
    :func:`app.crud.reports.vendor.work_done_vs_billed.service.compute_work_done_vs_billed`.
    """
    # Reject partial explicit ranges early; presets bypass this check.
    if not filters.date_filter and (
        (filters.from_date and not filters.to_date)
        or (filters.to_date and not filters.from_date)
    ):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
        )

    payload = compute_work_done_vs_billed(
        filters=filters,
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
    )
    return SuccessResponse(
        code=200,
        message="Work done vs billed fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Expense Reports by Employee
# ---------------------------------------------------------------------------

# Each tuple: (employee_id, name, designation, department,
#              reports, approved, pending, rejected)
_EXPENSE_BY_EMPLOYEE_MOCK: list = [
    (5001, "Aarav Mehta",     "Site Engineer",       "Engineering",  6, 18_500.00,  4_200.00,    0.00),
    (5002, "Priya Iyer",      "Project Manager",     "Engineering", 11, 42_300.00,  8_100.00, 1_500.00),
    (5003, "Rohan Kapoor",    "Procurement Lead",    "Procurement",  4,  9_750.00,     0.00,   600.00),
    (5004, "Sneha Pillai",    "HR Manager",          "HR",           3,  5_200.00,  1_800.00,    0.00),
    (5005, "Vikram Singh",    "Sr. Site Engineer",   "Engineering",  8, 27_400.00,     0.00, 2_100.00),
    (5006, "Neha Gupta",      "Finance Analyst",     "Finance",      2,  3_900.00,     0.00,    0.00),
    (5007, "Karthik Rao",     "QA/QC Engineer",      "Engineering",  5, 12_600.00,  3_400.00,    0.00),
    (5008, "Anjali Sharma",   "Admin Executive",     "Admin",        7,     0.00,  6_800.00,   900.00),
]


def _expense_emp_matches(
    row: tuple,
    status: str,
    department: Optional[str],
) -> bool:
    """Filter by department + bucket status.

    ``status='all'`` keeps every employee with at least one report; the
    other values require a non-zero amount in the matching bucket.
    """
    (
        _emp_id, _name, _desig, rec_dept,
        reports, approved, pending, rejected,
    ) = row
    if department and department.lower() not in rec_dept.lower():
        return False
    if reports <= 0:
        return False
    if status == "approved" and approved <= 0:
        return False
    if status == "pending" and pending <= 0:
        return False
    if status == "rejected" and rejected <= 0:
        return False
    return True


def _to_expense_emp_record(row: tuple) -> ExpenseByEmployeeRecord:
    (
        emp_id, name, desig, dept,
        reports, approved, pending, rejected,
    ) = row
    total_claimed = round(approved + pending + rejected, 2)
    return ExpenseByEmployeeRecord(
        employee=EmployeeRef(employee_id=emp_id, name=name, designation=desig),
        department=dept,
        reports=reports,
        total_claimed=total_claimed,
        approved=approved,
        pending=pending,
        rejected=rejected,
    )


def fetch_expense_reports_by_employee(
    filters: ExpenseByEmployeeFilter,
    employees_db: Session,
    reimbursement_db: Session,
):
    """Return a paginated Expense Reports by Employee report.

    Delegates the real cross-DB aggregation to
    :func:`app.crud.reports.expense.by_employee.service.compute_expense_reports_by_employee`.
    Partial explicit ranges are rejected with a 400.
    """
    if not filters.date_filter and (
        (filters.from_date and not filters.to_date)
        or (filters.to_date and not filters.from_date)
    ):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
        )

    payload = compute_expense_reports_by_employee(
        filters=filters,
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
    )
    return SuccessResponse(
        code=200,
        message="Expense reports by employee fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Expenses by Category
# ---------------------------------------------------------------------------

# Each tuple: (category, department, project_code, project_name,
#              claim_count, total)
_EXPENSE_BY_CATEGORY_MOCK: list = [
    ("Travel",          "Engineering", "PRJ-001", "Steelplant Phase 1", 42, 184_500.00),
    ("Accommodation",   "Engineering", "PRJ-001", "Steelplant Phase 1", 28, 142_800.00),
    ("Meals",           "Engineering", "PRJ-002", "Refinery Expansion", 65,  78_900.00),
    ("Fuel",            "Procurement", "PRJ-002", "Refinery Expansion", 31,  52_400.00),
    ("Office Supplies", "Admin",       "PRJ-003", "Highway NH-44",      18,  21_600.00),
    ("Client Entertainment", "Finance","PRJ-004", "Metro Line 3",        9,  46_300.00),
    ("Training",        "HR",          "PRJ-001", "Steelplant Phase 1", 12,  64_000.00),
    ("Communication",   "Admin",       "PRJ-003", "Highway NH-44",      22,  18_900.00),
    ("Misc",            "Engineering", "PRJ-004", "Metro Line 3",       15,  12_750.00),
]


def _expense_cat_matches(
    row: tuple,
    department: Optional[str],
    project: Optional[str],
) -> bool:
    """Filter by department + project (substring on code or name)."""
    (
        _cat, rec_dept, rec_project_code, rec_project_name,
        _count, _total,
    ) = row
    if department and department.lower() not in rec_dept.lower():
        return False
    if project:
        needle = project.lower()
        if (
            needle not in rec_project_code.lower()
            and needle not in rec_project_name.lower()
        ):
            return False
    return True


def fetch_expenses_by_category(
    filters: ExpenseByCategoryFilter,
    employees_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
):
    """Return a paginated Expenses by Category report.

    Delegates the cross-DB aggregation to
    :func:`app.crud.reports.expense.by_category.service.compute_expenses_by_category`.
    Partial explicit ranges are rejected with a 400.
    """
    if not filters.date_filter and (
        (filters.from_date and not filters.to_date)
        or (filters.to_date and not filters.from_date)
    ):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
        )

    payload = compute_expenses_by_category(
        filters=filters,
        employees_db=employees_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
    )
    return SuccessResponse(
        code=200,
        message="Expenses by category fetched successfully",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Purchase-order reports
# ---------------------------------------------------------------------------

from sqlalchemy.orm import Session  # noqa: E402  (kept local to the section)

from app.crud.reports.po.open_commitments import (  # noqa: E402
    compute_open_commitments_by_project,
)
from app.schemas.reports.po import (  # noqa: E402
    OpenCommitmentsByProjectFilter,
)


def fetch_open_commitments_by_project(
    filters: OpenCommitmentsByProjectFilter,
    projects_db: Session,
    attendance_db: Session,
) -> SuccessResponse:
    """Open Commitments by Project — real data, modular service."""
    payload = compute_open_commitments_by_project(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
    )
    return SuccessResponse(
        code=200,
        message="Open commitments by project fetched successfully.",
        data=payload,
    )


# ---------------------------------------------------------------------------
# WCC / Sign-off pipeline reports
# ---------------------------------------------------------------------------

from app.crud.reports.wcc.pipeline import compute_wcc_pipeline  # noqa: E402
from app.schemas.reports.wcc import WccPipelineFilter  # noqa: E402


def fetch_wcc_pipeline_report(
    filters: WccPipelineFilter,
    projects_db: Session,
    attendance_db: Session,
) -> SuccessResponse:
    """WCC / Sign-off Pipeline — real data, modular service."""
    payload = compute_wcc_pipeline(
        filters=filters,
        projects_db=projects_db,
        attendance_db=attendance_db,
    )
    return SuccessResponse(
        code=200,
        message="WCC pipeline fetched successfully.",
        data=payload,
    )


# ---------------------------------------------------------------------------
# Reports visibility (client-bootstrap)
# ---------------------------------------------------------------------------

from app.schemas.reports.visibility import (  # noqa: E402  -- grouped with visibility helpers
    ReportsVisibilityResponse,
    ReportVisibility,
)
from app.utils.permissions import get_user_feature_codes  # noqa: E402


# Schema field -> feature_code seeded in alembic_roles migration
# i7g8h9i0j1k2 (reports). Adding a new report is just: add the field
# on the schema, add the (field, code) tuple here, seed the feature
# row in the migration, attach require_permission(...) to the route.
_REPORT_CODES: list[tuple[str, str]] = [
    # Attendance
    ("monthly_attendance",          "reports.attendance.monthly_summary"),
    ("headcount_site_wise",         "reports.attendance.headcount_site_wise"),
    ("ood",                         "reports.attendance.ood"),
    ("late_early_departure",        "reports.attendance.late_early_departure"),
    ("workforce_cost_by_project",   "reports.attendance.workforce_cost_by_project"),
    # Projects
    ("earned_value",                "reports.projects.earned_value"),
    ("eac_etc_forecast",            "reports.projects.eac_etc_forecast"),
    # Finance
    ("vendor_balance_summary",      "reports.finance.vendor_balance_summary"),
    ("pnl_by_project",              "reports.finance.pnl_by_project"),
    # Vendor
    ("work_done_vs_billed",         "reports.vendor.work_done_vs_billed"),
    # Work Done
    ("work_done_summary",           "reports.work_done.summary"),
    # Expense
    ("expense_by_employee",         "reports.expense.by_employee"),
    ("expense_by_category",         "reports.expense.by_category"),
    # PO
    ("open_commitments_by_project", "reports.po.open_commitments_by_project"),
    # WCC
    ("wcc_pipeline",                "reports.wcc.pipeline"),
]

_REPORTS_PARENT_CODE = "reports"


def fetch_reports_visibility(
    current_user: dict,
    roles_db: Session,
) -> SuccessResponse:
    """Return per-report show/hide flags for the Reports landing page.

    Single-query bootstrap: the frontend calls this once on the
    reports page mount, then only fires the report endpoints whose
    ``show`` is ``True``. Avoids a fan-out of 14 report requests
    followed by 403s for the ones the user can't see.
    """
    codes = get_user_feature_codes(roles_db, current_user)

    report_kwargs = {
        field: ReportVisibility(show=code in codes)
        for field, code in _REPORT_CODES
    }
    data = ReportsVisibilityResponse(
        show=_REPORTS_PARENT_CODE in codes,
        **report_kwargs,
    )
    return SuccessResponse(
        code=200,
        message="Reports visibility fetched successfully",
        data=data,
    )
