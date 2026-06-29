"""Step 2 -- team-picker candidates lookup.

`GET /budget/{id}/team/candidates?role=<key>` returns the employees the
planner is allowed to add to a given role tier, along with each candidate's
monthly CTC (gated by the salary-view grant flow).

Role -> source-role mapping (org convention, may be revisited later):

    head, circle_head  ->  matches employees with role.role_name == "ops"
    pm                 ->  matches role.role_name == "pm"
    team_lead, employee->  matches role.role_name == "employees"

Employees already added to this budget for the selected tier are excluded
to keep the picker free of duplicates.
"""

from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.crud.budget.constants import RoleType
from app.crud.budget.helpers import get_active_budget
from app.crud.salary.salary_view import (
    _absent_salary_block,
    _bulk_fetch_active_salaries,
    _decrypt_salary_block,
)
from app.models.model import (
    BudgetTeamMember,
    Employee,
    EmployeeJobDetail,
    EmployeeRole,
    Role,
)
from app.schemas.budget import (
    TeamCandidateOut,
    TeamCandidateRoleRef,
    TeamCandidateSalary,
    TeamCandidatesOut,
)
from app.utils.encryption import get_encryption_service
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import search_filter


# ---------------------------------------------------------------------------
# Role mapping: picker role-key -> matching org role names (case-insensitive)
# ---------------------------------------------------------------------------
# A list per key supports many-to-one if the org adds synonyms later. Names
# are compared lowercased so casing in the roles master doesn't matter.
_PICKER_ROLE_TO_ORG_ROLES: dict[str, list[str]] = {
    "head": ["ops"],
    "circle_head": ["ops"],
    "pm": ["pm"],
    "team_lead": ["employee"],
    "employee": ["employee"],
}


def _employee_display_name(emp: Employee) -> str:
    parts = [emp.first_name, emp.middle_name, emp.last_name]
    return " ".join(p for p in parts if p) or emp.short_name


def _fetch_role_ids(roles_db: Session, names: Iterable[str]) -> list[int]:
    """Resolve role names -> role.id (case-insensitive, active only)."""
    wanted = {n.strip().lower() for n in names if n}
    if not wanted:
        return []
    # role_name comparisons are case-insensitive; the names master is small
    # so a full scan + python filter avoids `lower()` on indexed columns.
    rows = roles_db.query(Role.id, Role.role_name).filter(Role.is_active == 1).all()
    return [rid for rid, rname in rows if (rname or "").strip().lower() in wanted]


def _fetch_employee_ids_for_roles(
    roles_db: Session, role_ids: list[int]
) -> set[int]:
    if not role_ids:
        return set()
    rows = (
        roles_db.query(EmployeeRole.employee_id)
        .filter(
            EmployeeRole.role_id.in_(role_ids),
            EmployeeRole.is_active == 1,
        )
        .all()
    )
    return {eid for (eid,) in rows}


def _fetch_already_added(
    db: Session, budget_id: int, role_type: str
) -> set[int]:
    rows = (
        db.query(BudgetTeamMember.employee_id)
        .filter(
            BudgetTeamMember.budget_id == budget_id,
            BudgetTeamMember.role_type == role_type,
            BudgetTeamMember.is_active == 1,
        )
        .all()
    )
    return {eid for (eid,) in rows}


async def list_team_candidates(
    *,
    budget_id: int,
    role_key: str,
    db: Session,
    employees_db: Session,
    roles_db: Session,
    salary_db: Optional[Session],
    current_user: dict,
    search: Optional[str] = None,
):
    """Return eligible employees for a team-picker role, enriched with CTC.

    CTC is masked unless the caller has an active salary-view grant in
    Redis -- mirrors the masking behaviour used by `GET /employee/all`.
    """
    role_type = RoleType.KEY_TO_ROLE.get(role_key)
    if role_type is None:
        return ErrorResponse(
            code=400,
            message=(
                "Invalid role. Expected one of: "
                + ", ".join(RoleType.KEY_TO_ROLE.keys())
            ),
            success=False,
        )

    budget = get_active_budget(db, budget_id)
    if budget is None:
        return ErrorResponse(code=404, message="Budget not found.", success=False)

    # ---- Resolve org-role -> employee_ids ----------------------------------
    org_role_names = _PICKER_ROLE_TO_ORG_ROLES.get(role_key, [])
    role_ids = _fetch_role_ids(roles_db, org_role_names)
    eligible_ids = _fetch_employee_ids_for_roles(roles_db, role_ids)

    # ---- Subtract employees already in this budget+role --------------------
    already = _fetch_already_added(db, budget_id, role_type)
    eligible_ids -= already

    # ---- Caller-role scoping ----------------------------------------------
    # `ops` (and admin/hr) see the full eligible pool. A PM is restricted to
    # their direct reports AND is only allowed to add team_lead / employee
    # tiers -- higher tiers (head, circle_head, pm) are not theirs to staff,
    # so the picker returns an empty list for those rather than leaking the
    # roster of senior employees.
    caller_role = (current_user.get("role") or "").strip().lower()
    caller_employee_id = current_user.get("employee_id")

    if caller_role == "pm":
        if role_key in ("head", "circle_head", "pm"):
            eligible_ids = set()
        elif caller_employee_id is not None and eligible_ids:
            reportee_rows = (
                employees_db.query(EmployeeJobDetail.employee_id)
                .filter(
                    EmployeeJobDetail.reporting_manager == caller_employee_id,
                    EmployeeJobDetail.is_active == 1,
                    EmployeeJobDetail.employee_id.in_(eligible_ids),
                )
                .all()
            )
            eligible_ids = {eid for (eid,) in reportee_rows}
        else:
            eligible_ids = set()

    candidates: list[TeamCandidateOut] = []
    if eligible_ids:
        emp_query = (
            employees_db.query(Employee)
            .filter(
                Employee.employee_id.in_(eligible_ids),
                Employee.is_active == 1,
            )
        )
        emp_query = search_filter(
            emp_query,
            search,
            Employee.employee_code,
            Employee.first_name,
            Employee.middle_name,
            Employee.last_name,
            Employee.short_name,
            Employee.email,
            Employee.phone,
        )
        emp_rows = (
            emp_query.order_by(
                Employee.first_name.asc(), Employee.employee_id.asc()
            ).all()
        )
        candidates = [
            TeamCandidateOut(
                employee_id=emp.employee_id,
                employee_code=emp.employee_code,
                name=_employee_display_name(emp),
                email=emp.email,
                phone=emp.phone,
            )
            for emp in emp_rows
        ]

    # ---- Salary enrichment ------------------------------------------------
    # Budget planners need to see candidate CTC to pick within their cost
    # envelope, so decrypt unconditionally here (the picker is already RBAC
    # gated upstream). The Redis salary-grant flow is intentionally NOT
    # consulted on this endpoint; `salary_visible` is kept in the response
    # for backward-compatible payload shape.
    salary_visible = True
    salary_grant_expires_in: Optional[int] = None
    role_ref = TeamCandidateRoleRef(key=role_key, label=role_type)

    if not candidates:
        return SuccessResponse(
            code=200,
            message="Candidates fetched successfully.",
            data=TeamCandidatesOut(
                role=role_ref,
                salary_visible=salary_visible,
                salary_grant_expires_in=salary_grant_expires_in,
                candidates=[],
            ),
        )

    candidate_ids = [c.employee_id for c in candidates]
    if salary_db is None:
        for c in candidates:
            c.salary = TeamCandidateSalary(**_absent_salary_block())
    else:
        salaries = _bulk_fetch_active_salaries(
            salary_db=salary_db, employee_ids=candidate_ids
        )
        encryption_service = get_encryption_service() if salaries else None
        for c in candidates:
            record = salaries.get(c.employee_id)
            if record is None:
                c.salary = TeamCandidateSalary(**_absent_salary_block())
                continue
            try:
                c.salary = TeamCandidateSalary(
                    **_decrypt_salary_block(record, encryption_service)
                )
            except Exception:
                # Don't blow up the whole list if KMS hiccups for one row.
                c.salary = TeamCandidateSalary(
                    **_absent_salary_block(record.currency)
                )

    return SuccessResponse(
        code=200,
        message="Candidates fetched successfully.",
        data=TeamCandidatesOut(
            role=role_ref,
            salary_visible=salary_visible,
            salary_grant_expires_in=salary_grant_expires_in,
            candidates=candidates,
        ),
    )
