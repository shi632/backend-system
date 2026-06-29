"""Per-employee, per-day drill-down for `GET /budget/emp/analytics/daily`.

Returns one record per day in the requested calendar month for a single
employee: working hours, the work sites they touched, the activities they
performed and a derived `attendance_status` bucket.

Data layout (all cross-DB lookups are bulk, no N+1):

    attendance_db                projects_db
    -------------                -----------
    Attendance        ─┐
    AssignWork        ─┤── per employee, per day
    WorkSite          ─┤── joined to AssignWork via work_site_id
    WorkSiteActivity  ─┘── joined to AssignWork via work_id
                                 Site         (by WorkSite.site_id)
                                 Activity     (by WorkSiteActivity.activity_id)
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.budget.constants import DailyAttendanceStatus
from app.models.model import (
    Activity,
    AssignWork,
    Attendance,
    Site,
    WorkProgress,
    WorkSite,
    WorkSiteActivity,
)
from app.schemas.budget import (
    EmployeeDailyActivityRef,
    EmployeeDailyAnalyticsFilters,
    EmployeeDailyAnalyticsOut,
    EmployeeDailyItemOut,
    EmployeeDailySiteRef,
)
from app.utils.response import ErrorResponse, SuccessResponse

from ._fetchers import (
    _build_pm_by_budget,
    _count_active_days_bulk,
    _count_approved_sites_by_emp_pair,
    _fetch_active_budgets,
    _fetch_circles,
    _fetch_employee_basics,
    _fetch_per_site_subtotals,
    _fetch_projects,
    _fetch_site_targets_for_budgets,
    _fetch_team_members_for_budgets,
)
from ._kpi_blocks import (
    _build_revenue_block,
    _build_sites_block,
    _calc_efficiency,
)
from ._period import _parse_month


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _format_hhmmss(seconds: float) -> str:
    """Format a non-negative number of seconds as `HH:MM:SS`."""
    if seconds <= 0:
        return "00:00:00"
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02}:{m:02}:{s:02}"


def _working_seconds(att: Attendance) -> float:
    """Worked seconds for a single attendance row.

    * Both check-in + check-out -> their difference.
    * Only check-in (forgot to checkout / still on shift) -> 0; we
      cannot honestly compute hours without a checkout, and the old
      "elapsed until now, capped at 24h" heuristic was producing the
      misleading `24:00:00` rows on the daily drill-down.
    * No check-in -> 0.
    """
    if att.checkin_time is None or att.checkout_time is None:
        return 0.0
    delta = (att.checkout_time - att.checkin_time).total_seconds()
    return max(0.0, delta)


def _classify_attendance(att: Optional[Attendance]) -> str:
    """Bucket the day as full_day / half_day / absent."""
    if att is None or att.checkin_time is None:
        return DailyAttendanceStatus.ABSENT
    # Checked in but never checked out -> can't certify a full day;
    # treat as half_day so the row stays visible without overstating.
    if att.checkout_time is None:
        return DailyAttendanceStatus.HALF_DAY
    hours = _working_seconds(att) / 3600.0
    if hours >= DailyAttendanceStatus.FULL_DAY_HOURS:
        return DailyAttendanceStatus.FULL_DAY
    if hours >= DailyAttendanceStatus.HALF_DAY_HOURS:
        return DailyAttendanceStatus.HALF_DAY
    # Worked but not enough hours -> still counts as half_day so the day
    # is visible in payroll; absent is reserved for "no check-in at all".
    return DailyAttendanceStatus.HALF_DAY


def _iso(dt) -> Optional[str]:
    """ISO-8601 string for a datetime, or None."""
    if dt is None:
        return None
    return dt.isoformat()


# ---------------------------------------------------------------------------
# Fetchers
# ---------------------------------------------------------------------------
def _fetch_attendance_for_month(
    attendance_db: Session,
    employee_id: int,
    month_start: date,
    month_end: date,
) -> dict[date, Attendance]:
    """{day -> Attendance} for the employee in the month.

    If multiple rows exist for one day (shouldn't, but be safe), the row
    with the earliest check-in wins so we report the actual start of day.
    """
    rows = (
        attendance_db.query(Attendance)
        .filter(
            Attendance.employee_id == employee_id,
            Attendance.checkin_time.isnot(None),
            Attendance.checkin_time >= datetime.combine(
                month_start, datetime.min.time()
            ),
            Attendance.checkin_time <= datetime.combine(
                month_end, datetime.max.time()
            ),
        )
        .order_by(Attendance.checkin_time.asc())
        .all()
    )
    out: dict[date, Attendance] = {}
    for r in rows:
        d = r.checkin_time.date()
        out.setdefault(d, r)
    return out


def _fetch_work_progress_for_month(
    attendance_db: Session,
    employee_id: int,
    month_start: date,
    month_end: date,
) -> list[WorkProgress]:
    """Work-progress rows for the employee actually worked in the month.

    ``work_progress`` is the source of truth for "the employee
    physically started/performed work" -- ``started_at`` is stamped
    when they tap start at the site, ``ended_at`` when they finish.
    Anchoring the daily drill-down on this table (vs. ``work_assignments``)
    keeps assignments that were merely *created* on a day but never
    actually executed from polluting the day's activity list.
    """
    start_dt = datetime.combine(month_start, datetime.min.time())
    end_dt = datetime.combine(month_end, datetime.max.time())
    return (
        attendance_db.query(WorkProgress)
        .filter(
            WorkProgress.employee_id == employee_id,
            WorkProgress.started_at.isnot(None),
            WorkProgress.started_at >= start_dt,
            WorkProgress.started_at <= end_dt,
        )
        .all()
    )


def _fetch_assignments_by_ids(
    attendance_db: Session, assignment_ids: set[int]
) -> dict[int, AssignWork]:
    """Bulk-fetch :class:`AssignWork` rows keyed by id.

    Needed only to resolve each progress row's activity -- the
    activity master sits on ``WorkSiteActivity`` and the FK lives on
    ``AssignWork.work_id``.
    """
    if not assignment_ids:
        return {}
    rows = (
        attendance_db.query(AssignWork)
        .filter(AssignWork.id.in_(assignment_ids))
        .all()
    )
    return {r.id: r for r in rows}


def _fetch_work_sites(
    attendance_db: Session, work_site_ids: set[int]
) -> dict[int, WorkSite]:
    if not work_site_ids:
        return {}
    rows = (
        attendance_db.query(WorkSite)
        .filter(WorkSite.id.in_(work_site_ids))
        .all()
    )
    return {r.id: r for r in rows}


def _fetch_work_site_activities(
    attendance_db: Session, work_ids: set[int]
) -> dict[int, WorkSiteActivity]:
    if not work_ids:
        return {}
    rows = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )
    return {r.id: r for r in rows}


def _fetch_sites(db: Session, site_ids: set[int]) -> dict[int, Site]:
    if not site_ids:
        return {}
    rows = db.query(Site).filter(Site.id.in_(site_ids)).all()
    return {r.id: r for r in rows}


def _fetch_activities(db: Session, activity_ids: set[int]) -> dict[int, Activity]:
    if not activity_ids:
        return {}
    rows = db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
    return {r.id: r for r in rows}


def _assignment_day(a: AssignWork) -> Optional[date]:
    """Pick the canonical "activity day" for an assignment.

    Kept for reference; the daily drill-down now derives day from
    :class:`WorkProgress.started_at` instead, which is the real
    "started work" signal.
    """
    candidates = [a.started_at, a.completed_at, a.created_at]
    real = [c for c in candidates if c is not None]
    if not real:
        return None
    return min(real).date()


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
def get_employee_daily_analytics(
    *,
    filters: EmployeeDailyAnalyticsFilters,
    db: Session,
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    """Per-day activity drill-down for one employee in one calendar month.

    Returns the same per-employee header KPIs surfaced by
    `/budget/emp/analytics` (employee/projects/circles/revenue/sites/
    attendance/efficiency) plus an `employee_activity` list with one
    entry per day -- the day's working hours, sites touched, activities
    performed and an attendance bucket (full_day / half_day / absent).
    """

    try:
        month_start, month_end = _parse_month(filters.month)
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc), success=False)

    employee_id = filters.employee_id

    # -----------------------------------------------------------------
    # Fetch the raw activity first -- we need the work sites the
    # employee actually touched so we can surface their projects and
    # circles in the header even when the employee isn't planned on a
    # budget for those projects/circles.
    # -----------------------------------------------------------------
    attendance_by_day = _fetch_attendance_for_month(
        attendance_db, employee_id, month_start, month_end
    )
    progress_rows = _fetch_work_progress_for_month(
        attendance_db, employee_id, month_start, month_end
    )

    work_site_ids = {p.work_site_id for p in progress_rows if p.work_site_id}
    assignment_ids = {p.work_id for p in progress_rows if p.work_id}

    work_sites = _fetch_work_sites(attendance_db, work_site_ids)
    assignments_by_id = _fetch_assignments_by_ids(
        attendance_db, assignment_ids
    )
    work_site_activity_ids = {
        a.work_id for a in assignments_by_id.values() if a.work_id
    }
    work_site_activities = _fetch_work_site_activities(
        attendance_db, work_site_activity_ids
    )

    # Projects/circles inferred from the work the employee actually did.
    worked_project_ids = {
        ws.project_id for ws in work_sites.values() if ws.project_id
    }
    worked_circle_ids = {
        ws.circle_id for ws in work_sites.values() if ws.circle_id
    }

    # -----------------------------------------------------------------
    # Header KPIs -- mirror /budget/emp/analytics for this one employee
    # -----------------------------------------------------------------
    budgets = _fetch_active_budgets(db, month_start, month_end)
    budget_ids = [b.id for b in budgets]
    budgets_by_id = {b.id: b for b in budgets}

    site_targets = _fetch_site_targets_for_budgets(db, budget_ids)
    team_members = _fetch_team_members_for_budgets(db, budget_ids)
    per_site_by_budget = _fetch_per_site_subtotals(db, budget_ids)
    pm_by_budget = _build_pm_by_budget(team_members)

    # Budgets the employee participates in (either as a site target or a
    # team member; dummy team rows have employee_id is None and skip).
    emp_budget_ids: set[int] = set()
    for t in site_targets:
        if t.employee_id == employee_id:
            emp_budget_ids.add(t.budget_id)
    for m in team_members:
        if m.employee_id == employee_id:
            emp_budget_ids.add(m.budget_id)

    target_by_budget: dict[int, int] = {}
    for t in site_targets:
        if t.employee_id == employee_id:
            target_by_budget[t.budget_id] = int(t.sites_per_month or 0)

    project_ids: set[int] = set(worked_project_ids)
    circle_ids: set[int] = set(worked_circle_ids)
    pair_set: set[tuple[int, int]] = set()
    for b_id in emp_budget_ids:
        b = budgets_by_id.get(b_id)
        if b is None:
            continue
        project_ids.add(b.project_id)
        circle_ids.add(b.circle_id)
        pair_set.add((b.project_id, b.circle_id))

    projects = _fetch_projects(db, project_ids)
    circles = _fetch_circles(db, circle_ids)

    pm_emp_ids = {
        pm_id for b_id, pm_id in pm_by_budget.items() if b_id in emp_budget_ids
    }
    emp_basics = _fetch_employee_basics(
        employees_db, {employee_id} | pm_emp_ids
    )

    approved_by_triple = _count_approved_sites_by_emp_pair(
        attendance_db, {employee_id}, pair_set, month_start, month_end
    )
    active_days_by_emp = _count_active_days_bulk(
        attendance_db, {employee_id}, month_start, month_end
    )

    revenue_target = 0.0
    revenue_achieved = 0.0
    sites_target = 0
    sites_achieved = 0
    projects_for_emp: dict[int, str] = {}
    circles_for_emp: dict = {}
    pms_for_emp: list[str] = []

    for b_id in emp_budget_ids:
        budget = budgets_by_id.get(b_id)
        if budget is None:
            continue
        per_site_rate = per_site_by_budget.get(b_id, 0.0)
        t_sites = target_by_budget.get(b_id, 0)
        a_sites = approved_by_triple.get(
            (employee_id, budget.project_id, budget.circle_id), 0
        )
        revenue_target += float(t_sites) * float(per_site_rate)
        revenue_achieved += float(a_sites) * float(per_site_rate)
        sites_target += t_sites
        sites_achieved += a_sites

        projects_for_emp[budget.project_id] = projects.get(
            budget.project_id, ""
        )
        circle_obj = circles.get(budget.circle_id)
        if circle_obj is not None:
            circles_for_emp[budget.circle_id] = circle_obj

        pm_id = pm_by_budget.get(b_id)
        if pm_id:
            pm_name = (emp_basics.get(pm_id) or {}).get("name", "")
            if pm_name and pm_name not in pms_for_emp:
                pms_for_emp.append(pm_name)

    # Surface projects/circles inferred from actual work, even when the
    # employee isn't planned on a budget for them. KPIs (target/achieved)
    # for those stay zero -- they have no plan attached.
    for pid in worked_project_ids:
        projects_for_emp.setdefault(pid, projects.get(pid, ""))
    for cid in worked_circle_ids:
        if cid in circles_for_emp:
            continue
        circle_obj = circles.get(cid)
        if circle_obj is not None:
            circles_for_emp[cid] = circle_obj

    basic = emp_basics.get(employee_id) or {
        "id": employee_id,
        "name": "",
        "designation": "",
    }
    active_days = int(active_days_by_emp.get(employee_id, 0))

    employee_block = {
        "id": basic.get("id", employee_id),
        "name": basic.get("name", ""),
        "designation": basic.get("designation", ""),
        "pm": ", ".join(pms_for_emp),
    }
    projects_block = [
        {"id": pid, "name": pname}
        for pid, pname in projects_for_emp.items()
    ]
    circles_block = [
        {"id": c.id, "code": c.code, "name": c.name}
        for c in circles_for_emp.values()
    ]
    revenue_block = _build_revenue_block(revenue_target, revenue_achieved)
    sites_block = _build_sites_block(sites_target, sites_achieved)
    efficiency = _calc_efficiency(sites_achieved, sites_target, active_days)

    # -----------------------------------------------------------------
    # Per-day activity (the actual drill-down)
    # -----------------------------------------------------------------
    site_master_ids = {
        ws.site_id for ws in work_sites.values() if ws.site_id
    }
    activity_master_ids = {
        wsa.activity_id
        for wsa in work_site_activities.values()
        if wsa.activity_id
    }

    site_masters = _fetch_sites(db, site_master_ids)
    activity_masters = _fetch_activities(db, activity_master_ids)

    sites_by_day: dict[date, dict[int, EmployeeDailySiteRef]] = {}
    activities_by_day: dict[date, dict[int, EmployeeDailyActivityRef]] = {}
    for p in progress_rows:
        if p.started_at is None:
            continue
        day = p.started_at.date()

        ws = work_sites.get(p.work_site_id)
        if ws is not None:
            site_master = site_masters.get(ws.site_id)
            sites_by_day.setdefault(day, {})[ws.id] = EmployeeDailySiteRef(
                id=ws.id,
                site_id=site_master.site_id if site_master else None,
                name=site_master.name if site_master else None,
            )

        assignment = assignments_by_id.get(p.work_id)
        if assignment is None:
            continue
        wsa = work_site_activities.get(assignment.work_id)
        if wsa is not None:
            activity_master = activity_masters.get(wsa.activity_id)
            activities_by_day.setdefault(day, {})[wsa.activity_id] = (
                EmployeeDailyActivityRef(
                    id=wsa.activity_id,
                    name=activity_master.name if activity_master else None,
                )
            )

    # Emit one row per calendar day in the requested month, capped at
    # today so future days aren't reported as absent. Days with no
    # attendance and no work_progress show up with empty site/activity
    # arrays and `absent` status -- the frontend can render a full
    # month grid without having to backfill blanks itself.
    today = datetime.now(timezone.utc).date()
    last_day = min(month_end, today)
    all_days: list[date] = []
    d_cursor = month_start
    while d_cursor <= last_day:
        all_days.append(d_cursor)
        d_cursor += timedelta(days=1)
    all_days.sort(reverse=True)

    employee_activity: list[EmployeeDailyItemOut] = []
    for d in all_days:
        att = attendance_by_day.get(d)
        status = _classify_attendance(att)
        # If the employee didn't check in, the work-assignment trail
        # for that day (sites/activities) is misleading -- they
        # weren't on duty to perform it. Suppress it on absent rows.
        if status == DailyAttendanceStatus.ABSENT:
            day_sites: list[EmployeeDailySiteRef] = []
            day_activities: list[EmployeeDailyActivityRef] = []
        else:
            day_sites = list(sites_by_day.get(d, {}).values())
            day_activities = list(activities_by_day.get(d, {}).values())

        employee_activity.append(
            EmployeeDailyItemOut(
                date=d.isoformat(),
                checkin_time=_iso(att.checkin_time) if att else None,
                checkout_time=_iso(att.checkout_time) if att else None,
                working_hours=_format_hhmmss(
                    _working_seconds(att) if att else 0.0
                ),
                site=day_sites,
                activity=day_activities,
                attendance_status=status,
            )
        )

    return SuccessResponse(
        code=200,
        message="Employee daily analytics fetched successfully.",
        data=EmployeeDailyAnalyticsOut(
            employee=employee_block,
            projects=projects_block,
            circles=circles_block,
            revenue=revenue_block,
            sites=sites_block,
            attendance={"active_days": active_days},
            efficiency=efficiency,
            employee_activity=employee_activity,
        ),
    )
