"""
Employee list for the Claims Summary screen.

Listing-only endpoint — no filters, no cache. Mirrors the response shape of
``GET /employees/all`` (same envelope, same per-employee keys including
``total_claims`` / ``total_claims_amount`` / ``all_details``) so the FE can
keep its renderer.

Visibility:
- HR / OPS / ADMIN  → see every employee.
- PM                → see only employees whose
                      ``EmployeeJobDetail.reporting_manager`` equals the
                      PM's own ``employee_id``.
- Anything else     → restricted to the caller themselves
                      (defensive default).

This intentionally does not call ``get_all_employees`` — keeping the
employee-deck CRUD untouched.
"""

from sqlalchemy import distinct, func
from sqlalchemy.orm import Session

from app.models.model import (
    Circle,
    Claims,
    ClaimExpense,
    Employee,
    EmployeeAddress,
    EmployeeDetails,
    EmployeeJobDetail,
    EmployeeOfficialLocation,
    EmployeeRole,
    Role,
)
from app.utils.response import SuccessResponse
from app.utils.utils import search_filter

# Hardcoded masked salary block. Same shape ``enrich_employees_with_salary``
# returns when the caller has no active grant — we reproduce it here so the
# FE mappings keep working without us having to touch Redis. See
# ``app/crud/salary/salary_view.py::_masked_salary_block``.
_MASKED_SALARY_BLOCK = {"monthly_ctc": "********", "currency": "********"}


async def get_employees_for_claims(
    *,
    db: Session,
    roles_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    current_user: dict | None = None,
    page: int = 1,
    page_size: int = 10,
    is_all: bool = False,
    search: str | None = None,
):
    """Role-scoped employee listing for the Claims Summary screen.

    Args:
        db / roles_db / projects_db / reimbursement_db: per-DB sessions.
        current_user: authenticated user dict. Must contain ``employee_id``
            and ``role`` for PM scoping to apply.
        page / page_size / is_all: standard pagination, matching the shape
            of ``/employees/all``.
        search: partial-match search across employee_code / first_name /
            last_name / short_name / email. Same fields as ``/employees/all``.

    Returns:
        ``SuccessResponse`` with the same data envelope as
        ``/employees/all`` (minus the column-selection metadata, which is
        only useful when filtering is supported).
    """
    # ----- Role-based visibility -----
    user_role = str((current_user or {}).get("role", "")).lower()
    user_id = (current_user or {}).get("employee_id")

    restricted_ids: set | None = None
    if user_role == "pm" and user_id is not None:
        # Only direct reports. Empty set is preserved (not None) so a PM
        # with no reports gets an empty list — never "everyone".
        restricted_ids = {
            row.employee_id
            for row in db.query(EmployeeJobDetail.employee_id)
            .filter(EmployeeJobDetail.reporting_manager == user_id)
            .all()
        }
    elif user_role not in ("hr", "admin", "ops") and user_id is not None:
        # Defensive fallback — anyone else with the View permission only
        # sees their own row.
        restricted_ids = {int(user_id)}

    # ----- Base query -----
    employee_query = db.query(
        Employee.employee_id,
        Employee.employee_code,
        Employee.first_name,
        Employee.middle_name,
        Employee.last_name,
        Employee.short_name,
        Employee.date_of_birth,
        Employee.gender,
        Employee.email,
        Employee.phone,
        Employee.is_active,
        Employee.created_at,
        Employee.updated_at,
    )
    if restricted_ids is not None:
        if restricted_ids:
            employee_query = employee_query.filter(
                Employee.employee_id.in_(restricted_ids)
            )
        else:
            employee_query = employee_query.filter(False)

    # Search — partial match across the same columns ``/employees/all`` uses,
    # so the FE search box behaves identically on both screens.
    employee_query = search_filter(
        employee_query,
        search,
        Employee.employee_code,
        Employee.first_name,
        Employee.last_name,
        Employee.short_name,
        Employee.email,
    )

    total_filtered_records = employee_query.count()

    # total_count: full universe count, scoped to the same visibility rule
    # so PMs see "X of <team-size>" instead of "X of <company-size>".
    total_count_q = db.query(func.count(Employee.employee_id))
    if restricted_ids is not None:
        if restricted_ids:
            total_count_q = total_count_q.filter(
                Employee.employee_id.in_(restricted_ids)
            )
        else:
            total_count_q = total_count_q.filter(False)
    total_count = total_count_q.scalar() or 0

    # ----- Pagination (mirrors /employees/all) -----
    page = page or 1
    page_size = page_size or 10
    if is_all:
        employees = employee_query.order_by(Employee.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(employees) or 1
    else:
        offset = (page - 1) * page_size
        employees = (
            employee_query.order_by(Employee.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )
        total_pages = (
            (total_filtered_records + page_size - 1) // page_size
            if page_size
            else 1
        )

    employee_ids = [emp.employee_id for emp in employees]
    if not employee_ids:
        return SuccessResponse(
            code=200,
            message="Employees fetched successfully",
            data={
                "page": page,
                "page_size": page_size,
                "total_count": total_count,
                "total_records": 0,
                "total_pages": total_pages,
                "salary_visible": False,
                "employees": [],
            },
            success=True,
        )

    # ----- Bulk fetch roles (separate DB — cannot be joined with employees_db) -----
    emp_roles = (
        roles_db.query(EmployeeRole.employee_id, Role.role_name)
        .join(Role, EmployeeRole.role_id == Role.id)
        .filter(EmployeeRole.employee_id.in_(employee_ids))
        .filter(EmployeeRole.is_active == 1)
        .filter(Role.is_active == 1)
        .all()
    )
    roles_map = {emp_id: role_name for emp_id, role_name in emp_roles}

    # ----- Bulk fetch all 1:1 sub-resources for these employees in ONE query -----
    # employees_db has Employee + JobDetail + Details + OfficialLocation as 1:1.
    # LEFT OUTER JOIN keeps employees that don't have all child rows yet.
    # Was 4 separate round trips; now it's 1.
    sub_rows = (
        db.query(
            Employee.employee_id,
            EmployeeJobDetail,
            EmployeeDetails,
            EmployeeOfficialLocation,
        )
        .outerjoin(
            EmployeeJobDetail,
            Employee.employee_id == EmployeeJobDetail.employee_id,
        )
        .outerjoin(
            EmployeeDetails,
            Employee.employee_id == EmployeeDetails.employee_id,
        )
        .outerjoin(
            EmployeeOfficialLocation,
            Employee.employee_id == EmployeeOfficialLocation.employee_id,
        )
        .filter(Employee.employee_id.in_(employee_ids))
        .all()
    )

    job_details_map: dict = {}
    emp_details_map: dict = {}
    official_location_map: dict = {}
    reporting_manager_id_by_emp: dict = {}
    circle_id_set: set = set()
    for emp_id, jd, details, loc in sub_rows:
        if jd is not None:
            job_details_map[emp_id] = {
                "designation": jd.designation,
                "circle_id": jd.circle_id,  # filled in with code below
                "branch": jd.branch,
                "department": jd.department,
                "division": jd.division,
                "date_of_joining": jd.date_of_joining,
                "date_of_leaving": jd.date_of_leaving,
            }
            if jd.circle_id:
                circle_id_set.add(jd.circle_id)
            if jd.reporting_manager:
                reporting_manager_id_by_emp[emp_id] = jd.reporting_manager
        if details is not None:
            emp_details_map[emp_id] = details
        if loc is not None:
            official_location_map[emp_id] = loc

    # Circles live in projects_db — must remain a separate query (different DB).
    circle_map: dict = {}
    if circle_id_set:
        circle_rows = (
            projects_db.query(Circle.id, Circle.code)
            .filter(Circle.id.in_(circle_id_set))
            .all()
        )
        circle_map = {c.id: c.code for c in circle_rows}

    # Resolve circle codes onto job_details_map.
    for jd_dict in job_details_map.values():
        jd_dict["circle"] = circle_map.get(jd_dict.pop("circle_id"))

    # Reporting managers — their IDs only become known after job_details land.
    # Same DB, but a different IN-set, so it stays as one extra round trip.
    manager_ids = set(reporting_manager_id_by_emp.values())
    manager_map: dict = {}
    if manager_ids:
        manager_rows = (
            db.query(
                Employee.employee_id,
                Employee.short_name,
                Employee.employee_code,
                Employee.email,
            )
            .filter(Employee.employee_id.in_(manager_ids))
            .all()
        )
        manager_map = {
            row.employee_id: {
                "id": row.employee_id,
                "name": row.short_name,
                "code": row.employee_code,
                "email": row.email,
            }
            for row in manager_rows
        }

    # ----- Cross-DB: claim count + total in ONE grouped query -----
    # LEFT JOIN to ClaimExpense so claims with no expenses still count;
    # COUNT(DISTINCT Claims.id) because the join multiplies rows.
    claim_rows = (
        reimbursement_db.query(
            Claims.employee_id,
            func.count(distinct(Claims.id)).label("cnt"),
            func.coalesce(
                func.sum(ClaimExpense.amount_of_expense), 0
            ).label("total"),
        )
        .outerjoin(ClaimExpense, ClaimExpense.claim_id == Claims.id)
        .filter(Claims.employee_id.in_(employee_ids))
        .group_by(Claims.employee_id)
        .all()
    )
    claims_count_map = {row.employee_id: row.cnt for row in claim_rows}
    claims_amount_map = {
        row.employee_id: float(row.total or 0) for row in claim_rows
    }

    # ----- Addresses (1:N — must stay separate to avoid row multiplication) -----
    addresses_map: dict = {}
    for addr in (
        db.query(EmployeeAddress)
        .filter(EmployeeAddress.employee_id.in_(employee_ids))
        .all()
    ):
        addresses_map.setdefault(addr.employee_id, []).append(addr)

    # ----- Build response -----
    response = []
    for emp in employees:
        job = job_details_map.get(emp.employee_id, {})
        emp_data = {
            "employee_id": emp.employee_id,
            "employee_code": emp.employee_code,
            "first_name": emp.first_name,
            "middle_name": emp.middle_name,
            "last_name": emp.last_name,
            "name": f"{emp.first_name or ''} {emp.last_name or ''}".strip(),
            "short_name": emp.short_name,
            "date_of_birth": emp.date_of_birth,
            "gender": emp.gender,
            "phone_number": emp.phone,
            "email": emp.email,
            "is_active": emp.is_active,
            "created_at": emp.created_at,
            "updated_at": emp.updated_at,
            "role": roles_map.get(emp.employee_id),
            "designation": job.get("designation"),
            "circle": job.get("circle"),
            "branch": job.get("branch"),
            "department": job.get("department"),
            "division": job.get("division"),
            "date_of_joining": job.get("date_of_joining"),
            "date_of_leaving": job.get("date_of_leaving"),
            "job_details": job,
            "total_claims": claims_count_map.get(emp.employee_id, 0),
            "total_claims_amount": claims_amount_map.get(emp.employee_id, 0.0),
        }

        all_details = {
            "personal_details": None,
            "addresses": [],
            "official_location": None,
            "reporting_manager": None,
        }
        details = emp_details_map.get(emp.employee_id)
        if details:
            all_details["personal_details"] = {
                k: getattr(details, k)
                for k in details.__table__.columns.keys()
                if k != "employee_id"
            }
        for addr in addresses_map.get(emp.employee_id, []):
            all_details["addresses"].append(
                {
                    k: getattr(addr, k)
                    for k in addr.__table__.columns.keys()
                    if k != "employee_id"
                }
            )
        loc = official_location_map.get(emp.employee_id)
        if loc:
            all_details["official_location"] = {
                k: getattr(loc, k)
                for k in loc.__table__.columns.keys()
                if k != "employee_id"
            }
        # Reporting manager from prefetched maps — was an N+1 hit per
        # employee, which made the endpoint hang on large teams.
        manager_id = reporting_manager_id_by_emp.get(emp.employee_id)
        if manager_id:
            all_details["reporting_manager"] = manager_map.get(manager_id)
        emp_data["all_details"] = all_details
        # Salary block — always masked here. The Claims Summary screen does
        # not surface salary, but we keep the keys so any FE mapping that
        # blindly reads ``employee.salary.monthly_ctc`` does not crash. To
        # actually unmask, the user would have to come through
        # ``/employees/all`` after the OTP grant flow.
        emp_data["salary"] = dict(_MASKED_SALARY_BLOCK)
        response.append(emp_data)

    response_data = {
        "page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_records": len(response),
        "total_pages": total_pages,
        "salary_visible": False,
        "employees": response,
    }

    # No salary enrichment / Redis here — see _MASKED_SALARY_BLOCK above.
    # The endpoint is fully Redis-free by design.
    return SuccessResponse(
        code=200,
        message="Employees fetched successfully",
        data=response_data,
        success=True,
    )
