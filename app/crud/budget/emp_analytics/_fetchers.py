"""Cross-DB data fetchers for employee budget analytics.

Each function does one round-trip and is scoped to the request -- no N+1.
"""

from datetime import date

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.budget.constants import RoleType
from app.models.model import (
    AssignWork,
    Attendance,
    BudgetPO,
    BudgetSiteTarget,
    BudgetTeamMember,
    Circle,
    Employee,
    EmployeeJobDetail,
    Project,
    ProjectBudget,
    WorkSite,
)

from ._period import _budget_overlaps_month

# WCC ACCEPTED -- a site is "approved/completed" for billing when the
# Work Completion Certificate is accepted. See model comment on AssignWork.
_WCC_ACCEPTED = 3


def _fetch_active_budgets(
    db: Session, month_start: date, month_end: date
) -> list[ProjectBudget]:
    """All active budgets whose date window overlaps the requested month."""
    rows = db.query(ProjectBudget).filter(ProjectBudget.is_active == 1).all()
    return [b for b in rows if _budget_overlaps_month(b, month_start, month_end)]


def _fetch_site_targets_for_budgets(
    db: Session, budget_ids: list[int]
) -> list[BudgetSiteTarget]:
    if not budget_ids:
        return []
    return (
        db.query(BudgetSiteTarget)
        .filter(
            BudgetSiteTarget.budget_id.in_(budget_ids),
            BudgetSiteTarget.is_active == 1,
        )
        .all()
    )


def _fetch_team_members_for_budgets(
    db: Session, budget_ids: list[int]
) -> list[BudgetTeamMember]:
    if not budget_ids:
        return []
    return (
        db.query(BudgetTeamMember)
        .filter(
            BudgetTeamMember.budget_id.in_(budget_ids),
            BudgetTeamMember.is_active == 1,
        )
        .all()
    )


def _fetch_per_site_subtotals(
    db: Session, budget_ids: list[int]
) -> dict[int, float]:
    """{budget_id: SUM(BudgetPO.per_site_subtotal)} for active POs."""
    if not budget_ids:
        return {}
    rows = (
        db.query(
            BudgetPO.budget_id,
            func.coalesce(func.sum(BudgetPO.per_site_subtotal), 0),
        )
        .filter(BudgetPO.budget_id.in_(budget_ids))
        .group_by(BudgetPO.budget_id)
        .all()
    )
    return {bid: float(amt or 0) for bid, amt in rows}


def _fetch_employee_basics(
    employees_db: Session, employee_ids: set[int]
) -> dict[int, dict]:
    """{employee_id: {id, name, designation}}."""
    if not employee_ids:
        return {}
    emps = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(employee_ids))
        .all()
    )
    designations = {
        eid: title
        for eid, title in employees_db.query(
            EmployeeJobDetail.employee_id, EmployeeJobDetail.designation
        )
        .filter(
            EmployeeJobDetail.employee_id.in_(employee_ids),
            EmployeeJobDetail.is_active == 1,
        )
        .all()
    }
    out: dict[int, dict] = {}
    for e in emps:
        name = " ".join(
            p for p in [e.first_name, e.middle_name, e.last_name] if p
        ) or (e.short_name or "")
        out[e.employee_id] = {
            "id": e.employee_id,
            "name": name,
            "short_name": e.short_name or "",
            "designation": designations.get(e.employee_id) or "",
        }
    return out


def _fetch_projects(db: Session, project_ids: set[int]) -> dict[int, str]:
    if not project_ids:
        return {}
    return {
        pid: name
        for pid, name in db.query(Project.id, Project.name)
        .filter(Project.id.in_(project_ids))
        .all()
    }


def _fetch_circles(db: Session, circle_ids: set[int]) -> dict[int, Circle]:
    if not circle_ids:
        return {}
    rows = db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    return {c.id: c for c in rows}


def _count_approved_sites_by_emp_pair(
    attendance_db: Session,
    employee_ids: set[int],
    project_circle_pairs: set[tuple[int, int]],
    month_start: date,
    month_end: date,
) -> dict[tuple[int, int, int], int]:
    """{(employee_id, project_id, circle_id): approved-site count}.

    Distinct work_site to avoid double counting sites that have multiple
    activities. Single round-trip across the attendance DB.
    """
    if not employee_ids or not project_circle_pairs:
        return {}
    project_ids = {p for p, _ in project_circle_pairs}
    circle_ids = {c for _, c in project_circle_pairs}

    rows = (
        attendance_db.query(
            AssignWork.employee_id,
            WorkSite.project_id,
            WorkSite.circle_id,
            func.count(func.distinct(AssignWork.work_site_id)),
        )
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .filter(
            AssignWork.employee_id.in_(employee_ids),
            AssignWork.wcc_status == _WCC_ACCEPTED,
            AssignWork.completed_at.isnot(None),
            func.date(AssignWork.completed_at) >= month_start,
            func.date(AssignWork.completed_at) <= month_end,
            WorkSite.project_id.in_(project_ids),
            WorkSite.circle_id.in_(circle_ids),
        )
        .group_by(
            AssignWork.employee_id, WorkSite.project_id, WorkSite.circle_id
        )
        .all()
    )
    counts: dict[tuple[int, int, int], int] = {}
    for emp_id, pid, cid, n in rows:
        if (pid, cid) in project_circle_pairs:
            counts[(emp_id, pid, cid)] = int(n or 0)
    return counts


def _count_active_days_bulk(
    attendance_db: Session,
    employee_ids: set[int],
    month_start: date,
    month_end: date,
) -> dict[int, int]:
    """{employee_id: distinct check-in days in the month}."""
    if not employee_ids:
        return {}
    rows = (
        attendance_db.query(
            Attendance.employee_id,
            func.count(func.distinct(func.date(Attendance.checkin_time))),
        )
        .filter(
            Attendance.employee_id.in_(employee_ids),
            Attendance.checkin_time.isnot(None),
            func.date(Attendance.checkin_time) >= month_start,
            func.date(Attendance.checkin_time) <= month_end,
        )
        .group_by(Attendance.employee_id)
        .all()
    )
    return {eid: int(n or 0) for eid, n in rows}


def _build_pm_by_budget(
    team_members: list[BudgetTeamMember],
) -> dict[int, int]:
    """{budget_id: employee_id of first active PROJECT_MANAGER row}.

    Skips dummy rows (employee_id is None) so the resolved PM is always a
    real employee that can be looked up in the employees DB.
    """
    pm_by_budget: dict[int, int] = {}
    for m in sorted(team_members, key=lambda r: r.id):
        if m.employee_id is None:
            continue
        if m.role_type == RoleType.PROJECT_MANAGER:
            pm_by_budget.setdefault(m.budget_id, m.employee_id)
    return pm_by_budget


# ---------------------------------------------------------------------------
# Mobile dashboard fetchers -- additive (GET /budget/emp/my-targets|projects)
# ---------------------------------------------------------------------------
from datetime import datetime  # noqa: E402  (additive import for mobile)

from app.models.model import Client  # noqa: E402  (additive import for mobile)


def _sum_worked_seconds(
    attendance_db: Session,
    employee_id: int,
    month_start: date,
    month_end: date,
) -> float:
    """Total worked seconds for the employee in the month.

    Only rows with both a check-in and a check-out contribute (an open
    shift can't be honestly measured). Single round-trip; negative spans
    are clamped to zero.
    """
    start_dt = datetime.combine(month_start, datetime.min.time())
    end_dt = datetime.combine(month_end, datetime.max.time())
    rows = (
        attendance_db.query(Attendance.checkin_time, Attendance.checkout_time)
        .filter(
            Attendance.employee_id == employee_id,
            Attendance.checkin_time.isnot(None),
            Attendance.checkout_time.isnot(None),
            Attendance.checkin_time >= start_dt,
            Attendance.checkin_time <= end_dt,
        )
        .all()
    )
    total = 0.0
    for checkin, checkout in rows:
        if checkin is None or checkout is None:
            continue
        total += max(0.0, (checkout - checkin).total_seconds())
    return total


def _fetch_reporting_manager_name(
    employees_db: Session, employee_id: int
) -> str:
    """Resolve the employee's active reporting manager to a display name."""
    row = (
        employees_db.query(EmployeeJobDetail.reporting_manager)
        .filter(
            EmployeeJobDetail.employee_id == employee_id,
            EmployeeJobDetail.is_active == 1,
        )
        .first()
    )
    if not row or not row.reporting_manager:
        return ""
    basics = _fetch_employee_basics(employees_db, {row.reporting_manager})
    return (basics.get(row.reporting_manager) or {}).get("name", "")


def _fetch_clients(db: Session, client_ids: set[int]) -> dict[int, Client]:
    """{client_id: Client} -- powers the client subtitle on project cards."""
    if not client_ids:
        return {}
    rows = db.query(Client).filter(Client.id.in_(client_ids)).all()
    return {c.id: c for c in rows}


def _fetch_project_client_ids(
    db: Session, project_ids: set[int]
) -> dict[int, int]:
    """{project_id: client_id} (client_id may be None for Zoho-only rows)."""
    if not project_ids:
        return {}
    return {
        pid: cid
        for pid, cid in db.query(Project.id, Project.client_id)
        .filter(Project.id.in_(project_ids))
        .all()
    }
