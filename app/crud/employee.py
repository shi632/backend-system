from sqlalchemy import Date, and_, cast, func, or_
from sqlalchemy.orm import Session, aliased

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
    Vendor,
)
from app.crud.vendors.constants import VendorType
from app.schemas.employee import (
    CompleteEmployeeDetails,
    EmployeeOfficialLocationResponse,
    UpdateEmployeeDetails,
)
from app.utils.email_service import send_email
from app.utils.email_templates import account_setup_template
from app.utils.firebase import notify_employee
from app.utils.utils import csv_filter, search_filter
from app.utils.permissions import get_role_features_with_access
from app.utils.redis_utils import cache_get, cache_set, invalidate_cache_by_pattern
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    csv_filter,
    generate_random_digit_id,
    generate_secure_password,
    is_all_fields_empty,
    register_supabase_user,
    update_supabase_auth_email,
)

# All functions that accept db: Session should expect a session from get_employees_db
# (No change needed in function signatures, just document expectation)


async def get_welcome_data(
    *, current_user: dict, db: Session, roles_db: Session, projects_db: Session
):
    # Step 1: Auth check
    employee_id = current_user.get("employee_id")

    # Vendor short-circuit — vendors authenticate via Supabase and our
    # authentication layer surfaces them with is_vendor=True. They don't
    # exist in the employees table, so the employee join below would 404.
    if current_user.get("is_vendor") or current_user.get("vendor_id"):
        vendor_id = current_user.get("vendor_id") or employee_id
        vendor = (
            db.query(Vendor)
            .filter(Vendor.id == vendor_id, Vendor.is_active == 1)
            .first()
        )
        if not vendor:
            return ErrorResponse(code=404, message="Vendor not found")
        if vendor.is_enabled != 1:
            return ErrorResponse(
                code=403,
                message="Login is disabled for this vendor account.",
            )

        vendor_role_row = (
            roles_db.query(EmployeeRole.id, Role.role_name, Role.id.label("role_id"))
            .join(Role, EmployeeRole.role_id == Role.id)
            .filter(
                EmployeeRole.employee_id == vendor.id,
                EmployeeRole.is_active == 1,
                Role.is_active == 1,
            )
            .first()
        )
        vendor_role_name = vendor_role_row.role_name if vendor_role_row else "vendor"
        vendor_role_id = vendor_role_row.role_id if vendor_role_row else None
        vendor_permissions = (
            get_role_features_with_access(db=roles_db, role_id=vendor_role_id)
            if vendor_role_id
            else []
        )

        return SuccessResponse(
            code=200,
            message="Vendor data fetched successfully",
            data={
                "employee_id": vendor.id,
                "employee_code": vendor.vendor_code,
                "name": vendor.display_name,
                "short_name": vendor.display_name,
                "dob": None,
                "gender": None,
                "email": vendor.email,
                "role": vendor_role_name,
                "permissions": vendor_permissions,
                "team": None,
                "circle": None,
                "designation": None,
                "reporting_manager": None,
                "date_of_joining": None,
                "official_location": None,
                "vendor_id": vendor.id,
                "vendor_code": vendor.vendor_code,
                "vendor_type": VendorType.block(vendor.vendor_type_id),
            },
        )

    # Join Employee and EmployeeOfficialLocation in one query
    emp_with_location = (
        db.query(Employee, EmployeeOfficialLocation)
        .outerjoin(
            EmployeeOfficialLocation,
            Employee.employee_id == EmployeeOfficialLocation.employee_id,
        )
        .filter(Employee.employee_id == employee_id)
        .first()
    )
    if not emp_with_location:
        return ErrorResponse(code=404, message="Employee not found")

    employee, official_location = emp_with_location
    employee_id = employee.employee_id

    # Step 3: Get active employee role (from roles DB)
    emp_role = (
        roles_db.query(EmployeeRole)
        .filter(
            EmployeeRole.employee_id == employee_id,
            EmployeeRole.is_active == 1,
        )
        .first()
    )
    role_name = None
    permissions = []
    if emp_role:
        role = (
            roles_db.query(Role)
            .filter(Role.id == emp_role.role_id, Role.is_active == 1)
            .first()
        )
        if role:
            role_name = role.role_name
            permissions = get_role_features_with_access(db=roles_db, role_id=role.id)

    # --- Team logic ---
    team_members = (
        db.query(Employee, EmployeeJobDetail)
        .join(EmployeeJobDetail, Employee.employee_id == EmployeeJobDetail.employee_id)
        .filter(EmployeeJobDetail.reporting_manager == employee_id)
        .all()
    )
    team = (
        [
            {
                "id": emp.employee_id,
                "name": emp.short_name,
            }
            for emp, _ in team_members
        ]
        if team_members
        else None
    )

    # --- Employment details ---
    job_detail = (
        db.query(EmployeeJobDetail)
        .filter(EmployeeJobDetail.employee_id == employee_id)
        .first()
    )

    circle_code = None
    designation = None
    reporting_manager = None
    date_of_joining = None

    if job_detail:
        designation = job_detail.designation
        date_of_joining = job_detail.date_of_joining
        reporting_manager_id = job_detail.reporting_manager

        # Get circle code and name from projects DB
        if job_detail.circle_id:
            circle_obj = (
                projects_db.query(Circle)
                .filter(Circle.id == job_detail.circle_id)
                .first()
            )
            if circle_obj:
                circle_code = circle_obj.code

        # Get reporting manager name from employees table
        if reporting_manager_id:
            manager = (
                db.query(Employee)
                .filter(Employee.employee_id == reporting_manager_id)
                .first()
            )
            if manager:
                reporting_manager = {
                    "id": manager.employee_id,
                    "name": manager.short_name,
                }

    location_data = None
    if official_location:
        location_data = EmployeeOfficialLocationResponse(
            latitude=official_location.latitude,
            longitude=official_location.longitude,
        )

    # Step 6: Final response (role and permissions can be empty)
    response_data = {
        "employee_id": employee.employee_id,
        "employee_code": employee.employee_code,
        "name": f"{employee.first_name} {employee.last_name}".strip(),
        "short_name": employee.short_name,
        "dob": employee.date_of_birth,
        "gender": employee.gender,
        "email": employee.email,
        "role": role_name,
        "permissions": permissions,
        "team": team,
        "circle": circle_code,
        "designation": designation,
        "reporting_manager": reporting_manager,
        "date_of_joining": date_of_joining,
        "official_location": location_data,
    }

    return SuccessResponse(
        code=200, message="Employee data fetched successfully", data=response_data
    )


# --- Cross-Database Manual Join Pattern ---
# This function demonstrates the industry-standard approach for cross-database relationships:
# 1. Fetch all needed foreign keys (role_ids) from the main DB (employees DB).
# 2. Fetch all related records (roles) from the secondary DB (roles DB) in a single IN query.
# 3. Build a mapping in memory (role_id -> role_name).
# 4. Map results in Python (application-level join).
# This avoids N+1 queries and is the best practice for cross-database relationships.


async def get_all_employees(
    *,
    db: Session,
    roles_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    filters: dict,
    salary_db: Session = None,
    current_user: dict = None,
):
    is_active = filters.get("is_active")
    circle = filters.get("circle")
    designation = filters.get("designation")
    role_id = filters.get("role_id")
    search = filters.get("search")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    columns = filters.get("columns")
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)

    # --- Redis cache key construction ---
    columns_param = (
        filters.get("columns") if filters and "columns" in filters else columns
    )
    cache_key = (
        f"employees:page={page or 1}:size={page_size or 'all'}:active={is_active if is_active is not None else 'all'}"
        f":columns={columns_param or 'all'}"
        f":filters={str(filters) if filters else 'none'}"
    )

    # --- Only use cache if NO filters, NO is_all, and NO pagination are applied ---
    filters_applied = any([circle, designation, role_id, from_date, to_date])
    pagination_applied = page is not None or page_size is not None
    use_cache = (
        not filters_applied and "is_all" not in filters and not pagination_applied
    )
    if use_cache:
        cached_data = await cache_get(cache_key)
        if cached_data:
            from app.crud.salary.salary_view import enrich_employees_with_salary

            enriched = await enrich_employees_with_salary(
                response_data=cached_data["data"],
                salary_db=salary_db,
                current_user=current_user or {},
            )
            return SuccessResponse(
                code=200,
                message="Employees fetched successfully",
                data=enriched,
                success=True,
            )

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

    # Fix: Always apply is_active filter if provided
    if is_active is not None:
        employee_query = employee_query.filter(Employee.is_active == is_active)

    # --- Search filter (partial match across multiple fields) ---
    employee_query = search_filter(
        employee_query, search, 
        Employee.employee_code, 
        Employee.first_name, 
        Employee.last_name, 
        Employee.short_name, 
        Employee.email
    )

    # --- Date range filter with validation ---
    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            success=False,
        )
    if from_date and to_date:
        employee_query = employee_query.filter(
            cast(Employee.created_at, Date) >= from_date
        )
        employee_query = employee_query.filter(
            cast(Employee.created_at, Date) <= to_date
        )

        # --- Filter by role_id using csv_filter for multiple IDs ---
    if role_id is not None:
        emp_role_query = roles_db.query(EmployeeRole)
        emp_role_query = csv_filter(
            emp_role_query, EmployeeRole.role_id, role_id, func_lower=False
        )
        emp_role_query = emp_role_query.filter(EmployeeRole.is_active == 1)
        emp_ids_with_role = [emp_role.employee_id for emp_role in emp_role_query.all()]
        if emp_ids_with_role:
            employee_query = employee_query.filter(
                Employee.employee_id.in_(emp_ids_with_role)
            )
        else:
            employee_query = employee_query.filter(False)  # No match

    # --- Filter by circle and designation (EmployeeJobDetail) ---
    if circle or designation:
        JobDetail = aliased(EmployeeJobDetail)
        employee_query = employee_query.join(
            JobDetail, Employee.employee_id == JobDetail.employee_id
        )
        if circle:
            circle_codes = [v.strip() for v in str(circle).split(",") if v.strip()]
            circle_ids = [
                c.id
                for c in projects_db.query(Circle)
                .filter(Circle.code.in_(circle_codes), Circle.is_active == 1)
                .all()
            ]
            if circle_ids:
                employee_query = employee_query.filter(
                    JobDetail.circle_id.in_(circle_ids)
                )
            else:
                employee_query = employee_query.filter(False)
        if designation:
            designations = [v.strip() for v in str(designation).split(",") if v.strip()]
            employee_query = employee_query.filter(
                JobDetail.designation.in_(designations)
            )

    total_filtered_records = (
        employee_query.count()
    )  # <-- total after filtering, before pagination
    total_count = db.query(func.count(Employee.employee_id)).scalar()

    # --- Pagination logic with is_all ---
    if is_all:
        employees = employee_query.order_by(Employee.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(employees)
    else:
        offset = (page - 1) * page_size
        employees = (
            employee_query.order_by(Employee.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )
        total_pages = (total_filtered_records + page_size - 1) // page_size

    # Step 3: Prepare employee_id list
    employee_ids = [emp.employee_id for emp in employees]
    if not employee_ids:
        response = []  # <-- add this line
        response_data = {
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": len(response),  # <-- dynamic, not hardcoded
            "total_pages": total_pages,
            "employees": response,
        }
        if not filters_applied:
            await cache_set(cache_key, {"data": response_data}, ttl=300)
        return SuccessResponse(
            code=200,
            message="Employees fetched successfully",
            data=response_data,
            success=True,
        )

    # Step 4: Bulk fetch roles for all employees (optimized with JOIN)
    emp_roles = (
        roles_db.query(EmployeeRole.employee_id, Role.role_name)
        .join(Role, EmployeeRole.role_id == Role.id)
        .filter(EmployeeRole.employee_id.in_(employee_ids))
        .filter(EmployeeRole.is_active == 1)
        .filter(Role.is_active == 1)
        .all()
    )
    roles_map = {emp_id: role_name for emp_id, role_name in emp_roles}

    # Step 5: Bulk fetch job details for all employees
    job_details = (
        db.query(
            EmployeeJobDetail.employee_id,
            EmployeeJobDetail.designation,
            EmployeeJobDetail.circle_id,
            EmployeeJobDetail.branch,
            EmployeeJobDetail.department,
            EmployeeJobDetail.division,
            EmployeeJobDetail.date_of_joining,
            EmployeeJobDetail.date_of_leaving,
        )
        .filter(EmployeeJobDetail.employee_id.in_(employee_ids))
        .all()
    )

    circle_ids = {job.circle_id for job in job_details if job.circle_id}
    circle_map = {}
    if circle_ids:
        circles = (
            projects_db.query(Circle.id, Circle.code)
            .filter(Circle.id.in_(circle_ids))
            .all()
        )
        circle_map = {c.id: c.code for c in circles}

    job_details_map = {
        job.employee_id: {
            "designation": job.designation,
            "circle": circle_map.get(job.circle_id),
            "branch": job.branch,
            "department": job.department,
            "division": job.division,
            "date_of_joining": job.date_of_joining,
            "date_of_leaving": job.date_of_leaving,
        }
        for job in job_details
    }

    # --- Column selection logic ---
    allowed_columns = {
        "employee_id": "employee_id",
        "employee_code": "employee_code",
        "first_name": "first_name",
        "last_name": "last_name",
        "name": "name",  # new key for full name
        "short_name": "short_name",
        "date_of_birth": "date_of_birth",
        "gender": "gender",
        "email": "email",
        "is_active": "is_active",
        "created_at": "created_at",
        "updated_at": "updated_at",
        "role": "role",
        "designation": "designation",
        "circle": "circle",
        "branch": "branch",
        "department": "department",
        "division": "division",
        "date_of_joining": "date_of_joining",
        "date_of_leaving": "date_of_leaving",
        # add more if needed
    }
    columns_list = [
        "employee_code",
        "first_name",
        "last_name",
        "name",  # new key for full name
        "short_name",
        "date_of_birth",
        "gender",
        "email",
        "role",
        "designation",
        "circle",
        "branch",
        "department",
        "division",
        "date_of_joining",
        "date_of_leaving",
    ]
    total_columns = len(columns_list)
    default_columns = ["name", "circle", "designation", "role"]

    columns_param = (
        filters.get("columns") if filters and "columns" in filters else columns
    )
    requested_columns = (
        [col.strip() for col in columns_param.split(",") if col.strip()]
        if columns_param
        else []
    )
    if requested_columns:
        if "employee_id" not in requested_columns:
            requested_columns.insert(0, "employee_id")
        if "is_active" not in requested_columns:
            requested_columns.append("is_active")
    else:
        requested_columns = []

    if requested_columns:
        user_requested = [
            col for col in requested_columns if col not in ("employee_id", "is_active")
        ]
        invalid_columns = [col for col in user_requested if col not in allowed_columns]
        if invalid_columns:
            return ErrorResponse(
                code=400,
                message=f"Invalid columns requested: {', '.join(invalid_columns)}",
                success=False,
            )
    else:
        cached_data = await cache_get(cache_key)
        if cached_data:
            from app.crud.salary.salary_view import enrich_employees_with_salary

            enriched = await enrich_employees_with_salary(
                response_data=cached_data["data"],
                salary_db=salary_db,
                current_user=current_user or {},
            )
            return SuccessResponse(
                code=200,
                message="Employees fetched successfully",
                data=enriched,
                success=True,
            )

    # --- Cross-DB: bulk fetch claim totals (count + sum of expenses) per employee ---
    # Claims live in reimbursement DB; sum expense amounts via ClaimExpense join.
    claims_count_map = {}
    claims_amount_map = {}
    if employee_ids:
        # Total claims count per employee
        claim_count_rows = (
            reimbursement_db.query(
                Claims.employee_id, func.count(Claims.id).label("cnt")
            )
            .filter(Claims.employee_id.in_(employee_ids))
            .group_by(Claims.employee_id)
            .all()
        )
        claims_count_map = {row.employee_id: row.cnt for row in claim_count_rows}

        # Total claim amount per employee (sum of all expense amounts on their claims)
        claim_amount_rows = (
            reimbursement_db.query(
                Claims.employee_id,
                func.coalesce(func.sum(ClaimExpense.amount_of_expense), 0).label("total"),
            )
            .join(ClaimExpense, ClaimExpense.claim_id == Claims.id)
            .filter(Claims.employee_id.in_(employee_ids))
            .group_by(Claims.employee_id)
            .all()
        )
        claims_amount_map = {row.employee_id: float(row.total or 0) for row in claim_amount_rows}

    response = []
    # Bulk fetch all details for each employee
    emp_details_map = {d.employee_id: d for d in db.query(EmployeeDetails).filter(EmployeeDetails.employee_id.in_(employee_ids)).all()}
    addresses_map = {}
    for addr in db.query(EmployeeAddress).filter(EmployeeAddress.employee_id.in_(employee_ids)).all():
        addresses_map.setdefault(addr.employee_id, []).append(addr)
    official_location_map = {l.employee_id: l for l in db.query(EmployeeOfficialLocation).filter(EmployeeOfficialLocation.employee_id.in_(employee_ids)).all()}

    for emp in employees:
        job = job_details_map.get(emp.employee_id, {})
        emp_data = {
            "employee_id": emp.employee_id,
            "employee_code": emp.employee_code,
            "first_name": emp.first_name,
            "middle_name": emp.middle_name,  # Assuming middle_name is stored in first_name for this example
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
        # Insert all_details object after job_details
        all_details = {
            "personal_details": None,
            "addresses": [],
            "official_location": None,
            "reporting_manager": None,
        }
        # Personal details
        details = emp_details_map.get(emp.employee_id)
        if details:
            all_details["personal_details"] = {k: getattr(details, k) for k in details.__table__.columns.keys() if k != "employee_id"}
        # Addresses
        addr_list = addresses_map.get(emp.employee_id, [])
        for addr in addr_list:
            all_details["addresses"].append({k: getattr(addr, k) for k in addr.__table__.columns.keys() if k != "employee_id"})
        # Official location
        loc = official_location_map.get(emp.employee_id)
        if loc:
            all_details["official_location"] = {k: getattr(loc, k) for k in loc.__table__.columns.keys() if k != "employee_id"}
        # Reporting manager (object)
        jd = db.query(EmployeeJobDetail).filter(EmployeeJobDetail.employee_id == emp.employee_id).first()
        if jd and getattr(jd, "reporting_manager", None):
            manager = db.query(Employee).filter(Employee.employee_id == jd.reporting_manager).first()
            if manager:
                all_details["reporting_manager"] = {
                    "id": manager.employee_id,
                    "name": manager.short_name,
                    "code": manager.employee_code,
                    "email": manager.email,
                }
                
        emp_data["all_details"] = all_details
        response.append(emp_data)
    response_data = {
        "page": page,
        "page_size": page_size,
        "total_count": total_count,
        "total_records": len(response),
        "total_pages": total_pages,
        "columns": columns_list,
        "total_columns": total_columns,
        "default_columns": default_columns,
        "employees": response,
    }
    if not filters_applied:
        try:
            await cache_set(cache_key, {"data": response_data}, ttl=300)
        except Exception as e:
            print(f"Error caching data: {e}")

    # Enrich AFTER caching so plaintext salary is never persisted to Redis.
    from app.crud.salary.salary_view import enrich_employees_with_salary

    response_data = await enrich_employees_with_salary(
        response_data=response_data,
        salary_db=salary_db,
        current_user=current_user or {},
    )

    return SuccessResponse(
        code=200,
        message="Employees fetched successfully",
        data=response_data,
        success=True,
    )


async def get_employee_by_id(
    *,
    employee_id: int,
    db: Session,
    roles_db: Session,
    projects_db: Session,
    salary_db: Session = None,
    current_user: dict = None,
):
    PresentAddress = aliased(EmployeeAddress)
    PermanentAddress = aliased(EmployeeAddress)

    query = (
        db.query(
            Employee,
            EmployeeDetails,
            PresentAddress,
            PermanentAddress,
            EmployeeJobDetail,
            EmployeeOfficialLocation,  # <-- Add this
        )
        .outerjoin(EmployeeDetails, Employee.employee_id == EmployeeDetails.employee_id)
        .outerjoin(
            PresentAddress,
            and_(
                Employee.employee_id == PresentAddress.employee_id,
                PresentAddress.type == "present",
            ),
        )
        .outerjoin(
            PermanentAddress,
            and_(
                Employee.employee_id == PermanentAddress.employee_id,
                PermanentAddress.type == "permanent",
            ),
        )
        .outerjoin(
            EmployeeJobDetail, Employee.employee_id == EmployeeJobDetail.employee_id
        )
        .outerjoin(
            EmployeeOfficialLocation,
            Employee.employee_id == EmployeeOfficialLocation.employee_id,
        )  # <-- Add this join
        .filter(Employee.employee_id == employee_id)
    )

    result = query.first()
    if not result:
        return ErrorResponse(code=404, message="Employee not found", success=False)

    (
        employee,
        employee_details,
        present_address,
        permanent_address,
        employee_job_details,
        official_location,
    ) = result

    # --- Manual join for role ---
    emp_role = (
        roles_db.query(EmployeeRole)
        .filter(EmployeeRole.employee_id == employee_id, EmployeeRole.is_active == 1)
        .first()
    )
    role_data = None
    if emp_role:
        role = (
            roles_db.query(Role)
            .filter(Role.id == emp_role.role_id, Role.is_active == 1)
            .first()
        )
        if role:
            role_data = {"role_id": emp_role.role_id, "role_name": role.role_name}

    from app.schemas.employee import build_employee_details_response

    # Fetch circle code from projects_db using circle_id
    if employee_job_details and getattr(employee_job_details, "circle_id", None):
        circle_obj = (
            projects_db.query(Circle)
            .filter(Circle.id == employee_job_details.circle_id)
            .first()
        )
        if circle_obj:
            employee_job_details.circle = circle_obj.code
        else:
            employee_job_details.circle = None

    # --- Add reported_to info ---
    reported_to = None
    if employee_job_details and getattr(
        employee_job_details, "reporting_manager", None
    ):
        manager_id = employee_job_details.reporting_manager
        manager = db.query(Employee).filter(Employee.employee_id == manager_id).first()
        if manager:
            reported_to = {
                "id": manager.employee_id,
                "name": manager.short_name,
                "code": manager.employee_code,
                "email": manager.email,
            }

    response = build_employee_details_response(
        employee,
        employee_details,
        present_address,
        permanent_address,
        employee_job_details,
        role_data,
        official_location,
    ).model_dump()

    # Add reported_to to the response
    response["reported_to"] = reported_to

    # Attach detailed salary block (masked unless caller has an active grant).
    from app.crud.salary.salary_view import get_full_salary_for_employee

    response["salary"] = await get_full_salary_for_employee(
        employee_id=employee_id,
        salary_db=salary_db,
        current_user=current_user or {},
    )

    return SuccessResponse(
        code=200, message="Employee Fetched Successfully", data=response, success=True
    )


async def update_employee(
    *,
    employee_id: int,
    payload: UpdateEmployeeDetails,
    db: Session,
    roles_db: Session,
    projects_db: Session,
    salary_db: Session = None,
):
    # 1. Check if employee exists
    employee = db.query(Employee).filter(Employee.employee_id == employee_id).first()
    if not employee:
        return ErrorResponse(code=404, message="Employee not found", success=False)

    # Update employee core details
    core_data = payload.core.model_dump()

    # Single query to check for duplicate employee_code or email (case-insensitive)
    code = core_data.get("employee_code")
    email = core_data.get("email")
    if code or email:
        conflict = (
            db.query(Employee)
            .filter(
                Employee.employee_id != employee_id,
                or_(
                    (
                        func.lower(Employee.employee_code) == code.lower()
                        if code
                        else False
                    ),
                    func.lower(Employee.email) == email.lower() if email else False,
                ),
            )
            .first()
        )
        if conflict:
            if code and conflict.employee_code.lower() == code.lower():
                return ErrorResponse(
                    code=400, message="Employee code already exists.", success=False
                )
            if email and conflict.email.lower() == email.lower():
                return ErrorResponse(
                    code=400, message="Email already exists.", success=False
                )

    # Update employee email in Supabase Auth if changed
    if core_data.get("email") and core_data.get("email") != employee.email:
        resp = update_supabase_auth_email(employee.id, core_data["email"])
        if isinstance(resp, ErrorResponse):
            return resp

    for key, value in core_data.items():
        setattr(employee, key, value)

    # 2. Update or create employee details (do not delete if missing)
    details = (
        db.query(EmployeeDetails)
        .filter(EmployeeDetails.employee_id == employee_id)
        .first()
    )
    emp_details_data = payload.emp_details.model_dump() if payload.emp_details else None
    if emp_details_data:
        if is_all_fields_empty(emp_details_data):
            # Skip updating/adding employee details if all fields are empty or None
            pass
        elif details:
            for key, value in emp_details_data.items():
                setattr(details, key, value)
        else:
            emp_details_data["employee_id"] = employee_id
            db.add(EmployeeDetails(**emp_details_data))
    # If emp_details is missing, do nothing (do not delete)

    # 3. Update or create addresses (do not delete if missing)
    if payload.addresses:
        for addr in payload.addresses:
            addr_data = addr.model_dump()
            address_record = (
                db.query(EmployeeAddress)
                .filter(
                    and_(
                        EmployeeAddress.employee_id == employee_id,
                        EmployeeAddress.type == addr.type,
                    )
                )
                .first()
            )
            if is_all_fields_empty(addr_data):
                # Skip updating/adding this address if all fields are empty or None
                continue
            if address_record:
                for key, value in addr_data.items():
                    setattr(address_record, key, value)
            else:
                addr_data["employee_id"] = employee_id
                db.add(EmployeeAddress(**addr_data))
    # If addresses is missing, do nothing (do not delete)

    # 4. Update job details
    job_details = (
        db.query(EmployeeJobDetail)
        .filter(EmployeeJobDetail.employee_id == employee_id)
        .first()
    )
    job_data = payload.job_details.model_dump() if payload.job_details else None
    if job_data:
        if is_all_fields_empty(job_data):
            return ErrorResponse(
                code=400,
                message="All fields in job details cannot be null.",
                success=False,
            )
        # Convert circle code to circle_id
        circle_code = job_data.pop("circle")
        circle = (
            projects_db.query(Circle)
            .filter(Circle.code == circle_code, Circle.is_active == 1)
            .first()
        )
        if not circle:
            return ErrorResponse(
                code=400,
                message=f"Circle with code '{circle_code}' not found or inactive.",
                success=False,
            )
        job_data["circle_id"] = circle.id

        if job_details:
            for key, value in job_data.items():
                setattr(job_details, key, value)
        else:
            job_data["employee_id"] = employee_id
            db.add(EmployeeJobDetail(**job_data))

    # --- Update official location if provided and not empty ---
    official_location = payload.official_location
    if official_location and not is_all_fields_empty(official_location.model_dump()):
        location_record = (
            db.query(EmployeeOfficialLocation)
            .filter(EmployeeOfficialLocation.employee_id == employee_id)
            .first()
        )
        loc_data = official_location.model_dump()
        if location_record:
            for key, value in loc_data.items():
                setattr(location_record, key, value)
        else:
            loc_data["employee_id"] = employee_id
            db.add(EmployeeOfficialLocation(**loc_data))

    # ---- Optional salary update / create -----------------------------------
    # Stage encrypted salary records BEFORE committing the employees DB so that
    # if salary preparation fails we can rollback both. The salary DB itself is
    # committed only after the employees DB commit succeeds (see below).
    salary_payload = payload.salary
    salary_will_save = False
    if salary_payload is not None:
        if salary_db is None:
            db.rollback()
            return ErrorResponse(
                code=500,
                message="Salary database session not available; cannot save salary.",
                success=False,
            )

        from datetime import date as _date_type, timedelta as _timedelta

        from app.crud.salary.data_fetchers import fetch_current_salary
        from app.crud.salary.salary_creation import (
            build_salary_records_for_employee,
        )

        try:
            # Deactivate the current active salary (if any) — preserves history
            current_salary = fetch_current_salary(
                db=salary_db, employee_id=employee_id
            )

            new_effective_from = (
                salary_payload.effective_from or _date_type.today()
            )

            if current_salary is not None:
                current_salary.is_active = 0
                # Set effective_to to the day before the new salary takes effect,
                # unless the new effective_from equals the existing effective_from
                # (in which case we just close it on that same day).
                close_date = new_effective_from - _timedelta(days=1)
                if close_date < current_salary.effective_from:
                    close_date = current_salary.effective_from
                current_salary.effective_to = close_date

            build_salary_records_for_employee(
                db=db,
                salary_db=salary_db,
                employee_id=employee_id,
                payload=salary_payload,
                effective_from=new_effective_from,
            )
            salary_will_save = True
        except Exception as exc:
            db.rollback()
            try:
                salary_db.rollback()
            except Exception:
                pass
            return ErrorResponse(
                code=500,
                message=f"Failed to prepare salary records: {exc}",
                success=False,
            )

    db.commit()

    # Persist salary only after employees DB commit succeeds
    salary_saved = False
    if salary_will_save:
        try:
            salary_db.commit()
            salary_saved = True
        except Exception as exc:
            salary_db.rollback()
            await invalidate_cache_by_pattern("employees:*")
            return SuccessResponse(
                code=200,
                message=(
                    "Employee updated successfully, but salary could not be saved: "
                    f"{exc}"
                ),
                data={"employee_id": employee_id, "salary_saved": False},
                success=True,
            )

    # Invalidate employee list cache after update
    await invalidate_cache_by_pattern("employees:*")

    # Fetch and return the full updated employee details
    employee_details_response = await get_employee_by_id(
        employee_id=employee_id, db=db, roles_db=roles_db, projects_db=projects_db
    )

    if isinstance(employee_details_response, ErrorResponse):
        return employee_details_response

    # --- Send push notification to employee about profile update ---
    try:
        notify_employee(
            db=db,
            employee_id=employee_id,
            title="Profile Updated",
            body="Your employee profile information has been updated.",
            data={"employee_id": employee_id},
        )
    except Exception:
        pass

    return SuccessResponse(
        code=200,
        message="Employee updated successfully",
        data=employee_details_response.data,
        success=True,
    )


async def delete_employee(*, employee_id: int, db: Session, roles_db: Session):
    from app.utils.utils import delete_user_from_supabase

    employee = (
        db.query(Employee)
        .filter(Employee.employee_id == employee_id)
        .filter(Employee.is_active == 1)
        .first()
    )

    if not employee:
        return ErrorResponse(code=404, message="Employee not found", success=False)

    # Delete from Supabase Auth if auth_uid is present
    if getattr(employee, "id", None):
        deleted = delete_user_from_supabase(employee.id)
        if not deleted:
            return ErrorResponse(
                code=500,
                message="Failed to delete user from Supabase Auth.",
                success=False,
            )

    # Soft delete the employee
    employee.is_active = 0

    # Soft delete the employee role if any
    emp_role = (
        roles_db.query(EmployeeRole)
        .filter(EmployeeRole.employee_id == employee_id)
        .first()
    )
    if emp_role:
        emp_role.is_active = 0

    db.commit()
    roles_db.commit()

    # Invalidate employee list cache after delete
    await invalidate_cache_by_pattern("employees:*")

    return SuccessResponse(
        code=200,
        message="Employee deleted successfully",
        data={
            "employee_id": employee_id,
            "email": employee.email,
            "employee_code": employee.employee_code,
            "first_name": employee.first_name,
            "last_name": employee.last_name,
            "short_name": employee.short_name,
        },
        success=True,
    )


def build_employee_role_response(*, employee, role, employee_role_obj):
    return {
        "employee_id": employee.employee_id,
        "employee_name": employee.short_name,
        "role": {
            "id": employee_role_obj.role_id,
            "name": role.role_name,
        },
        "created_at": employee_role_obj.created_at,
    }


async def update_employee_role(
    *,
    employee_id: int,
    role_id: int,
    db: Session,
    roles_db: Session,
    current_user: dict,
):
    # Check if employee exists
    employee = (
        db.query(Employee)
        .filter(Employee.employee_id == employee_id, Employee.is_active == 1)
        .first()
    )
    if not employee:
        return ErrorResponse(code=404, message="Employee not found", success=False)

    # Check if role exists (use roles_db)
    role = roles_db.query(Role).filter(Role.id == role_id, Role.is_active == 1).first()
    if not role:
        return ErrorResponse(code=404, message="Role not found", success=False)

    # Check if the role is already assigned (active or inactive)
    existing_role = (
        roles_db.query(EmployeeRole)
        .filter(
            EmployeeRole.employee_id == employee_id,
            EmployeeRole.role_id == role_id,
            EmployeeRole.is_active == 1,
        )
        .first()
    )

    if existing_role:
        return SuccessResponse(
            code=200,
            message="The role is already assigned to the employee.",
            data=build_employee_role_response(
                employee=employee, role=role, employee_role_obj=existing_role
            ),
            success=True,
        )

    # Deactivate the current active role (if any)
    current_role = (
        roles_db.query(EmployeeRole)
        .filter(
            EmployeeRole.employee_id == employee_id,
            EmployeeRole.is_active == 1,
        )
        .first()
    )
    if current_role:
        current_role.is_active = 0

    # Assign the new role to the employee
    new_employee_role = EmployeeRole(
        id=generate_random_digit_id(db),
        employee_id=employee_id,
        role_id=role_id,
        is_active=1,
        assigned_by=current_user.data["employee_id"],
    )
    roles_db.add(new_employee_role)
    roles_db.commit()

    # Invalidate employee list cache after delete
    await invalidate_cache_by_pattern("employees:*")

    # --- Send push notification to employee about role update ---
    try:
        notify_employee(
            db=db,
            employee_id=employee_id,
            title="Role Updated",
            body="Your role has been updated",
            data={"role_id": role.id},
        )
    except Exception:
        pass

    # Return the updated role information
    return SuccessResponse(
        code=200,
        message="Employee role updated successfully",
        data=build_employee_role_response(
            employee=employee, role=role, employee_role_obj=new_employee_role
        ),
        success=True,
    )



   

async def get_team_for_manager(*, db: Session, current_user: dict, filters):
    """
    Returns a SuccessResponse with the team list or ErrorResponse if no team members found.
    Accepts filters: search (on short_name), is_active.
    """
    from app.utils.utils import search_filter
    from app.schemas.projects import UtilsFilter

    # Accept both dict and Pydantic for filters
    if filters is None:
        filters = UtilsFilter()
    elif isinstance(filters, dict):
        filters = UtilsFilter(**filters)

    manager_employee_id = current_user["employee_id"]
    query = (
        db.query(Employee)
        .join(
            EmployeeJobDetail,
            Employee.employee_id == EmployeeJobDetail.employee_id,
        )
        .filter(EmployeeJobDetail.reporting_manager == manager_employee_id)
    )

    if filters:
        if filters.is_active is not None:
            query = query.filter(Employee.is_active == filters.is_active)
        else:
            query = query.filter(Employee.is_active == 1)
        if filters.search:
            query = search_filter(query, filters.search, Employee.short_name)
    else:
        query = query.filter(Employee.is_active == 1)

    team = query.all()

    if not team:
        return ErrorResponse(
            code=404,
            message="No team members found for this manager.",
        )

    team_list = [
        {
            "id": emp.employee_id,
            "code": emp.employee_code,
            "name": emp.short_name,
            "email": emp.email,
        }
        for emp in team
    ]

    return SuccessResponse(
        code=200,
        message="Team fetched successfully.",
        data=team_list,
        success=True,
    )




async def get_employees_with_non_employee_role(
    *, employee_db: Session, roles_db: Session, filters = None
):
    """
    Returns employees whose active role is not 'employee'.
    """
    # Get all active EmployeeRole records
    emp_roles = (
        roles_db.query(EmployeeRole.employee_id, EmployeeRole.role_id)
        .filter(EmployeeRole.is_active == 1)
        .all()
    )

    if not emp_roles:
        return ErrorResponse(
            code=404,
            message="No employees found.",
            data=[],
            success=True,
        )

    # Get all unique role_ids
    role_ids = list({role_id for _, role_id in emp_roles})
    # Fetch all roles from roles_db in one query
    roles = (
        roles_db.query(Role.id, Role.role_name)
        .filter(Role.id.in_(role_ids), Role.is_active == 1)
        .all()
    )
    # Build mapping role_id -> role_name
    role_id_to_name = {r.id: r.role_name for r in roles}
    # Filter employee_ids whose role_name is not 'employee'
    non_employee_ids = [
        emp_id
        for emp_id, role_id in emp_roles
        if role_id_to_name.get(role_id, "").lower() != "employee"
    ]
    if not non_employee_ids:
        return SuccessResponse(
            code=200,
            message="No employees with non-employee role found.",
            data=[],
            success=True,
        )

    from app.schemas.projects import UtilsFilter
    from app.utils.utils import search_filter

    # Accept both dict and Pydantic for filters
    if filters is None:
        filters = UtilsFilter()
    elif isinstance(filters, dict):
        filters = UtilsFilter(**filters)

    query = employee_db.query(Employee).filter(
        Employee.employee_id.in_(non_employee_ids)
    )

    if filters:
        if filters.is_active is not None:
            query = query.filter(Employee.is_active == filters.is_active)
        else:
            query = query.filter(Employee.is_active == 1)
        if filters.search:
            query = search_filter(query, filters.search, Employee.short_name)
    else:
        query = query.filter(Employee.is_active == 1)

    employees = query.all()

    employee_list = [
        {
            "id": emp.employee_id,
            "code": emp.employee_code,
            "name": emp.short_name,
            "email": emp.email,
            "role": role_id_to_name.get(
                next(
                    (role_id for eid, role_id in emp_roles if eid == emp.employee_id),
                    None,
                ),
                None,
            ),
        }
        for emp in employees
    ]
    return SuccessResponse(
        code=200,
        message="Employees with non-employee role fetched successfully.",
        data=employee_list,
        success=True,
    )


async def add_employee_crud(
    *,
    payload: CompleteEmployeeDetails,
    db: Session,
    projects_db: Session,
    roles_db: Session,
    salary_db: Session = None,
    current_user: dict,
):
    """
    Create a new employee with:
    - Core details (Employee table)
    - Personal details (EmployeeDetails table)
    - Two addresses (present and permanent)
    - Official location (latitude/longitude) [REQUIRED]
    - Optional salary (encrypted, stored in salary DB)
    """

    core = payload.core
    job_details = payload.job_details
    emp_details = payload.emp_details
    addresses = payload.addresses
    official_location = payload.official_location  # REQUIRED
    salary_payload = payload.salary  # OPTIONAL

    password = generate_secure_password()

    # Convert email to lowercase before storing
    core.email = core.email.lower()

    # Check if employee already exists
    existing_employee = (
        db.query(Employee)
        .filter(
            (func.lower(Employee.email) == core.email.lower())
            | (func.lower(Employee.employee_code) == core.employee_code.lower())
        )
        .filter(Employee.is_active == 1)
        .first()
    )

    if existing_employee:
        if existing_employee.email.lower() == core.email.lower():
            return ErrorResponse(
                code=400,
                message=f"Employee with the email '{core.email}' already exists.",
            )
        if existing_employee.employee_code.lower() == core.employee_code.lower():
            return ErrorResponse(
                code=400,
                message=f"Employee with the employee code '{core.employee_code}' already exists.",
            )

    # Convert circle code to circle_id
    job_details_data = job_details.model_dump()
    circle_code = job_details_data.pop("circle")

    circle = (
        projects_db.query(Circle)
        .filter(Circle.code == circle_code, Circle.is_active == 1)
        .first()
    )

    if not circle:
        db.rollback()
        return ErrorResponse(
            code=400,
            message=f"Circle with code '{circle_code}' does not exist.",
        )

    job_details_data["circle_id"] = circle.id

    # Register User in Supabase Authentication Database
    result = register_supabase_user(email=core.email, password=password)
    if isinstance(result, ErrorResponse):
        return result

    auth_user_id = result.data["user_id"]
    # Generate employee_id
    employee_id = generate_random_digit_id(db)

    core.short_name = (
        core.short_name or f"{core.first_name} {core.last_name}"
        if core.last_name
        else core.first_name
    )

    # 1. Insert into Employee
    employee_data = core.model_dump()
    employee_data["id"] = auth_user_id
    employee_data["employee_id"] = employee_id
    employee_data["email"] = core.email
    db_employee = Employee(**employee_data)
    db.add(db_employee)
    db.flush()

    # 2. Insert into EmployeeDetails
    if emp_details and not is_all_fields_empty(emp_details.model_dump()):
        detail_data = emp_details.model_dump()
        detail_data["employee_id"] = employee_id
        db.add(EmployeeDetails(**detail_data))

    # 3. Insert into EmployeeAddress
    if addresses:
        for addr in addresses:
            if not is_all_fields_empty(addr.model_dump()):
                addr_data = addr.model_dump()
                addr_data["employee_id"] = employee_id
                db.add(EmployeeAddress(**addr_data))

    # 4. Insert into EmployeeJobDetails
    job_details_data["employee_id"] = employee_id
    db.add(EmployeeJobDetail(**job_details_data))

    db.add(
        EmployeeOfficialLocation(
            id=generate_random_digit_id(db),
            employee_id=employee_id,
            latitude=official_location.latitude,
            longitude=official_location.longitude,
            is_active=1,
        )
    )

    # 5. Optional salary — stage encrypted records in the salary DB.
    # We commit the salary DB only after the employees DB commit succeeds.
    if salary_payload is not None:
        if salary_db is None:
            db.rollback()
            return ErrorResponse(
                code=500,
                message="Salary database session not available; cannot save salary.",
            )

        from app.crud.salary.salary_creation import (
            build_salary_records_for_employee,
        )

        salary_effective_from = (
            salary_payload.effective_from or job_details.date_of_joining
        )
        try:
            build_salary_records_for_employee(
                db=db,
                salary_db=salary_db,
                employee_id=employee_id,
                payload=salary_payload,
                effective_from=salary_effective_from,
            )
        except Exception as exc:
            db.rollback()
            try:
                salary_db.rollback()
            except Exception:
                pass
            return ErrorResponse(
                code=500,
                message=f"Failed to prepare salary records: {exc}",
            )

    db.commit()

    # Persist salary only after employees DB commit succeeds
    salary_saved = False
    if salary_payload is not None and salary_db is not None:
        try:
            salary_db.commit()
            salary_saved = True
        except Exception as exc:
            salary_db.rollback()
            # Employee was created successfully; surface a clear warning
            await invalidate_cache_by_pattern("employees:*")
            return SuccessResponse(
                code=200,
                message=(
                    "Employee added successfully, but salary could not be saved: "
                    f"{exc}"
                ),
                data={
                    "employee_id": employee_id,
                    "email": core.email,
                    "employee_code": core.employee_code,
                    "salary_saved": False,
                },
            )

    # Invalidate employee list cache after create
    await invalidate_cache_by_pattern("employees:*")

    # send account setup email to the new registered employee
    subject, html_content = account_setup_template(
        core.short_name, core.email, password
    )
    send_email(
        to_email=core.email,
        to_name=core.first_name,
        subject=subject,
        html_content=html_content,
    )
    res_data = {
        "employee_id": employee_id,
        "email": core.email,
        "employee_code": core.employee_code,
        "first_name": core.first_name,
        "last_name": core.last_name,
        "short_name": core.short_name,
        "role_id": None,
        "role_name": None,
        "salary_saved": salary_saved,
        "official_location": EmployeeOfficialLocationResponse(
            latitude=official_location.latitude,
            longitude=official_location.longitude,
        ),
    }
    # Fetch the official location details for the response
    official_location_data = (
        db.query(EmployeeOfficialLocation)
        .filter(
            EmployeeOfficialLocation.employee_id == employee_id,
            EmployeeOfficialLocation.is_active == 1,
        )
        .first()
    )
    if official_location_data:
        res_data["official_location"] = {
            "latitude": official_location_data.latitude,
            "longitude": official_location_data.longitude,
        }
    # 6. Assign role to employee
    if payload.role_id:
        # Validate Role (must be active) and must be present in the DB
        role = (
            roles_db.query(Role)
            .filter(Role.id == payload.role_id, Role.is_active == 1)
            .first()
        )
        if not role:
            return SuccessResponse(
                code=200,
                message="Employee added successfully, but no role assigned as the specified role was not found.",
                data=res_data,
            )

        # get role name from role variable
        res_data["role_id"] = role.id
        res_data["role_name"] = role.role_name

        new_role = EmployeeRole(
            id=generate_random_digit_id(db),
            employee_id=employee_id,
            role_id=payload.role_id,
            assigned_by=current_user["employee_id"],
            is_active=1,
        )
        roles_db.add(new_role)
        roles_db.commit()

    return SuccessResponse(
        code=200, message="Employee added successfully", data=res_data
    )
