from io import BytesIO
from typing import Optional

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.bulk_employee_upload import (
    get_bulk_upload_columns as get_employee_bulk_upload_columns,
)
from app.crud.bulk_employee_upload import (
    import_bulk_employees,
    preview_bulk_employees,
    validate_employee_uploaded_file,
)
from app.schemas.projects import UtilsFilter
from app.crud.employee import (
    delete_employee,
    get_all_employees,
    get_employee_by_id,
    get_employees_with_non_employee_role,
    get_team_for_manager,
    get_welcome_data,
    update_employee,
    update_employee_role,
)
from app.crud.geo_tracking import get_active_employees_with_location
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_geo_tracking_db,
    get_projects_db,
    get_reimbursement_db,
    get_roles_db,
    get_salary_db,
)
from app.models.model import (
    Employee,
    EmployeeAddress,
    EmployeeDetails,
    EmployeeJobDetail,
    EmployeeRole,
    Role,
)
from app.schemas.employee import (
    CompleteEmployeeDetails,
    EmployeeBulkImport,
    EmployeeBulkPreview,
    EmployeeFilters,
    UpdateEmployeeDetails,
    UpdateEmployeeRoleRequest,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission  # Import the permission dependency
from app.utils.response import ErrorResponse, SuccessResponse

from app.utils.utils import (
    generate_random_digit_id,
    generate_secure_password,
    is_all_fields_empty,
    register_supabase_user,
)

router = APIRouter()


@router.get("/me")
async def get_me_data_route(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    projects_db: Session = Depends(get_projects_db),
):
    if not current_user.data:
        return current_user
    return await get_welcome_data(
        current_user=current_user.data,
        db=db,
        roles_db=roles_db,
        projects_db=projects_db,
    )


@router.post("/manual")
async def add_employee(
    payload: CompleteEmployeeDetails,
    db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    roles_db: Session = Depends(get_roles_db),
    salary_db: Session = Depends(get_salary_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("employee deck", "create")),
):
    """
    Create a new employee with:
    - Core details (Employee table)
    - Personal details (EmployeeDetails table)
    - Two addresses (present and permanent)
    - Optional salary (encrypted, normalized into salary DB)
    """

    if not current_user.data:
        return current_user
    from app.crud.employee import add_employee_crud

    return await add_employee_crud(
        payload=payload,
        db=db,
        roles_db=roles_db,
        projects_db=projects_db,
        salary_db=salary_db,
        current_user=current_user.data,
    )


# Helper function to safely get value or None


def safe(row, col):
    val = row.get(col)
    if pd.isna(val) or val == "":
        return None
    return val


@router.get("/all", response_model=SuccessResponse)
async def get_all_employees_route(
    filters: EmployeeFilters = Depends(),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    projects_db: Session = Depends(get_projects_db),
    salary_db: Session = Depends(get_salary_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("employee deck", "view")),
):
    if not current_user.data:
        return current_user
    return await get_all_employees(
        db=db,
        roles_db=roles_db,
        projects_db=projects_db,
        salary_db=salary_db,
        current_user=current_user,
        reimbursement_db=reimbursement_db,
        filters=filters.dict(),
    )


@router.get("/{id:int}")
async def get_employee_by_id_route(
    id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    projects_db: Session = Depends(get_projects_db),
    salary_db: Session = Depends(get_salary_db),
    permission: None = Depends(require_permission("employee deck", "view")),
):
    if not current_user.data:
        return current_user
    return await get_employee_by_id(
        employee_id=id,
        db=db,
        roles_db=roles_db,
        projects_db=projects_db,
        salary_db=salary_db,
        current_user=current_user,
    )


@router.put("/{id:int}")
async def update_employee_router(
    id: int,
    payload: UpdateEmployeeDetails,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    projects_db: Session = Depends(get_projects_db),
    salary_db: Session = Depends(get_salary_db),
    permission: None = Depends(require_permission("employee deck", "edit")),
):
    if not current_user.data:
        return current_user
    return await update_employee(
        employee_id=id,
        payload=payload,
        db=db,
        roles_db=roles_db,
        projects_db=projects_db,
        salary_db=salary_db,
    )


@router.delete("/{id:int}")
async def delete_employee_route(
    id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    permission: None = Depends(require_permission("employee deck", "delete")),
):
    if not current_user.data:
        return current_user
    return await delete_employee(employee_id=id, db=db, roles_db=roles_db)


@router.put("/update-role/{id:int}")
async def update_employee_role_route(
    id: int,  # Employee ID
    payload: UpdateEmployeeRoleRequest,  # Accept request body
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    permission: None = Depends(require_permission("employee deck", "edit")),
):
    if not current_user.data:
        return current_user
    return await update_employee_role(
        employee_id=id,
        role_id=payload.role_id,
        db=db,
        roles_db=roles_db,
        current_user=current_user,
    )


@router.post("/bulk", response_model=SuccessResponse)
async def bulk_upload_employees(
    role_id: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("employee deck", "create")),
):
    """
    Bulk upload employees from an XLSX file. All required and optional fields are validated as per schema and /manual logic.
    """
    if not current_user.data:
        return current_user

    # Only accept Excel files for bulk upload
    if not (file.filename.endswith(".xlsx") or file.filename.endswith(".xls")):
        return ErrorResponse(
            code=400,
            message="Only Excel files (.xlsx, .xls) are accepted for bulk upload.",
        )

    # Manual validation for role_id
    if not role_id or str(role_id).strip() == "":
        return ErrorResponse(code=400, message="role_id is required.")

    try:
        role_id_int = int(role_id)
    except Exception:
        return ErrorResponse(code=400, message="Invalid role_id. Must be an integer.")

    contents = await file.read()
    df = pd.read_excel(BytesIO(contents), dtype={"Phone": str})
    # Map DataFrame columns to expected keys
    column_map = {
        # Core fields
        "Emp Code": "employee_code",
        "First Name": "first_name",
        "Middle Name": "middle_name",
        "Last Name": "last_name",
        "Short Name": "short_name",
        "Fathers Name": "fathers_name",
        "Aadhar No.": "adhar_no",
        "E - Mail ID": "email",
        "Phone": "phone",
        "Date of Birth": "date_of_birth",
        "Sex": "gender",
        # Job details
        "Circle": "circle",
        "Designation": "designation",
        "Department": "department",
        "Branch": "branch",
        "Division": "division",
        "Date of Joining": "date_of_joining",
        "Date of Leaving": "date_of_leaving",
        # Employee details
        "Mothers Name": "mothers_name",
        "Marital Status": "marital_status",
        "Spouse Name": "spouse_name",
        "Alternate Phone": "alternate_phone",
        "PAN No.": "pan_no",
        # Address fields (example, adjust as per your sheet)
        "Res. No.": "present_res_no",
        "Res. Name": "present_res_name",
        "Road/Street": "present_road_street",
        "Locality/Area": "present_locality_area",
        "City/District": "present_city",
        "State": "present_state",
        "Pincode": "present_pincode",
        "Permanent Res. No.": "permanent_res_no",
        "Permanent Res. Name": "permanent_res_name",
        "Permanent Road/Street": "permanent_road_street",
        "Permanent Locality/Area": "permanent_locality_area",
        "Permanent City/District": "permanent_city",
        "Permanent State": "permanent_state",
        "Permanent Pincode": "permanent_pincode",
        # Add any other mappings as needed
    }
    df = df.rename(columns=column_map)

    # Convert all NaN and empty values in DataFrame to None for safe processing
    df = df.where(pd.notna(df), None)
    df = df.replace({"": None})

    # Check for required columns before row processing
    required_columns = [
        "employee_code",
        "email",
        "first_name",
        "last_name",
        "phone",
        "circle",
        "designation",
        "department",
        "branch",
        "division",
        "date_of_joining",
    ]
    missing_columns = [col for col in required_columns if col not in df.columns]
    if missing_columns:
        return ErrorResponse(
            code=400,
            message=f"Missing required columns in uploaded file: {', '.join(missing_columns)}",
        )

    # Check if there are no data rows after header
    if df.shape[0] == 0:
        return ErrorResponse(
            code=400, message="The uploaded file contains no data rows."
        )

    results = []
    for idx, row in df.iterrows():
        # Build the row dict for CompleteEmployeeDetails
        core_data = {
            "email": safe(row, "email"),
            "employee_code": safe(row, "employee_code"),
            "first_name": safe(row, "first_name"),
            "middle_name": safe(row, "middle_name"),
            "last_name": safe(row, "last_name"),
            "short_name": safe(row, "short_name"),
            "phone": safe(row, "phone"),
            "date_of_birth": safe(row, "date_of_birth"),
            "gender": safe(row, "gender"),
        }
        job_data = {
            "circle": safe(row, "circle"),
            "designation": safe(row, "designation"),
            "department": safe(row, "department"),
            "branch": safe(row, "branch"),
            "division": safe(row, "division"),
            "date_of_joining": safe(row, "date_of_joining"),
            "date_of_leaving": safe(row, "date_of_leaving"),
        }
        emp_details_data = {
            "fathers_name": safe(row, "fathers_name"),
            "mothers_name": safe(row, "mothers_name"),
            "marital_status": safe(row, "marital_status"),
            "spouse_name": safe(row, "spouse_name"),
            "alternate_phone": safe(row, "alternate_phone"),
            "pan_no": (
                str(safe(row, "pan_no")).strip()
                if safe(row, "pan_no") is not None
                else None
            ),
            # Ensure adhar_no is always a 12-digit string, even if Excel/Pandas reads it as float/int
            "adhar_no": (
                str(safe(row, "adhar_no")).replace(".0", "").zfill(12)
                if safe(row, "adhar_no") is not None
                else None
            ),
        }
        addresses = []
        for addr_type in ["present", "permanent"]:
            if safe(row, f"{addr_type}_res_no") or safe(row, f"{addr_type}_city"):
                addr = {
                    "type": addr_type,
                    "res_no": (
                        str(safe(row, f"{addr_type}_res_no"))
                        if safe(row, f"{addr_type}_res_no") is not None
                        else None
                    ),
                    "res_name": (
                        str(safe(row, f"{addr_type}_res_name"))
                        if safe(row, f"{addr_type}_res_name") is not None
                        else None
                    ),
                    "road_street": (
                        str(safe(row, f"{addr_type}_road_street"))
                        if safe(row, f"{addr_type}_road_street") is not None
                        else None
                    ),
                    "locality_area": (
                        str(safe(row, f"{addr_type}_locality_area"))
                        if safe(row, f"{addr_type}_locality_area") is not None
                        else None
                    ),
                    "city": (
                        str(safe(row, f"{addr_type}_city"))
                        if safe(row, f"{addr_type}_city") is not None
                        else None
                    ),
                    "state": (
                        str(safe(row, f"{addr_type}_state"))
                        if safe(row, f"{addr_type}_state") is not None
                        else None
                    ),
                    "pincode": safe(
                        row, f"{addr_type}_pincode"
                    ),  # keep as int if model expects int
                }
                addresses.append(addr)
        # Build the full CompleteEmployeeDetails dict
        row_dict = {
            "role_id": role_id_int,
            "core": core_data,
            "job_details": job_data,
            "emp_details": (
                emp_details_data if not is_all_fields_empty(emp_details_data) else None
            ),
            "addresses": addresses if addresses else None,
        }
        try:
            payload = CompleteEmployeeDetails(**row_dict)
        except ValidationError as ve:
            error_msgs = [{"message": f"{err['msg']}"} for err in ve.errors()]
            results.append(
                {
                    "row": idx + 1,
                    "status": "failed",
                    "error_code": "VALIDATION_ERROR",
                    "reason": error_msgs,
                }
            )
            continue
        except Exception:
            results.append(
                {
                    "row": idx + 1,
                    "status": "failed",
                    "error_code": "UNKNOWN_ERROR",
                    "reason": [
                        {
                            "message": "An unexpected error occurred while processing this row."
                        }
                    ],
                }
            )
            continue
        # --- Check for existing employee ---
        core_email = payload.core.email.lower()
        existing_employee = (
            db.query(Employee)
            .filter(
                (func.lower(Employee.email) == core_email)
                | (
                    func.lower(Employee.employee_code)
                    == payload.core.employee_code.lower()
                )
            )
            .first()
        )
        if existing_employee:
            if existing_employee.email.lower() == core_email:
                results.append(
                    {
                        "row": idx + 1,
                        "status": "failed",
                        "error_code": "EMPLOYEE_EMAIL_EXISTS",
                        "reason": [
                            {
                                "message": f"Employee with the email '{core_email}' already exists."
                            }
                        ],
                    }
                )
                continue
            if (
                existing_employee.employee_code.lower()
                == payload.core.employee_code.lower()
            ):
                results.append(
                    {
                        "row": idx + 1,
                        "status": "failed",
                        "error_code": "EMPLOYEE_CODE_EXISTS",
                        "reason": [
                            {
                                "message": f"Employee with the employee code '{payload.core.employee_code}' already exists."
                            }
                        ],
                    }
                )
                continue
        # --- Register user in Supabase ---
        password = generate_secure_password()
        result = register_supabase_user(email=core_email, password=password)
        if isinstance(result, ErrorResponse):
            results.append(
                {
                    "row": idx + 1,
                    "status": "failed",
                    "error_code": "SUPABASE_ERROR",
                    "reason": [
                        {"message": "Failed to register user. Please try again later."}
                    ],
                }
            )
            continue
        auth_user_id = result.data["user_id"]
        employee_id = generate_random_digit_id(db)
        payload.core.short_name = (
            payload.core.short_name
            or f"{payload.core.first_name} {payload.core.last_name}"
        )
        employee_data = payload.core.model_dump()
        employee_data["id"] = auth_user_id
        employee_data["employee_id"] = employee_id
        employee_data["email"] = core_email
        db_employee = Employee(**employee_data)
        db.add(db_employee)
        db.flush()
        if payload.emp_details:
            detail_data = payload.emp_details.model_dump()
            detail_data["employee_id"] = employee_id
            db.add(EmployeeDetails(**detail_data))
        if payload.addresses:
            for addr_obj in payload.addresses:
                addr_data = addr_obj.model_dump()
                addr_data["employee_id"] = employee_id
                db.add(EmployeeAddress(**addr_data))
        job_details_data = payload.job_details.model_dump()
        job_details_data["employee_id"] = employee_id
        db.add(EmployeeJobDetail(**job_details_data))
        role = (
            roles_db.query(Role)
            .filter(Role.id == role_id_int, Role.is_active == 1)
            .first()
        )
        if not role:
            db.rollback()
            results.append(
                {
                    "row": idx + 1,
                    "status": "failed",
                    "error_code": "ROLE_NOT_FOUND",
                    "reason": [{"message": "Role not found or inactive"}],
                }
            )
            continue
        new_role = EmployeeRole(
            employee_id=employee_id,
            role_id=role_id_int,
            assigned_by=current_user.data["employee_id"],
            is_active=1,
        )
        roles_db.add(new_role)
        roles_db.commit()
        results.append(
            {
                "row": idx + 1,
                "status": "success",
                "employee_id": employee_id,
                "email": core_email,
            }
        )

    success_count = sum(1 for r in results if r.get("status") == "success")
    error_count = sum(1 for r in results if r.get("status") == "failed")

    if success_count == 0:
        message = "Bulk upload failed. No records were added."
    elif error_count == 0:
        record_word = "record" if success_count == 1 else "records"
        message = f"Bulk upload completed successfully. {success_count} {record_word} inserted."
    else:
        record_word = "record" if success_count == 1 else "records"
        message = f"Bulk upload completed. {success_count} {record_word} inserted, {error_count} failed."

    return SuccessResponse(code=200, message=message, data=results)


@router.get("/bulk-upload/template")
def bulk_upload_employee_columns(
    permission: None = Depends(require_permission("employee deck", "create")),
):
    """
    API to get all columns for employee bulk upload.
    """
    return get_employee_bulk_upload_columns()


@router.post("/bulk/upload", response_model=SuccessResponse)
async def bulk_validate_employees_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("employee deck", "create")),
):
    """
    Step 1: Receive file, store it temporarily, and return columns for mapping.
    """
    if not current_user.data:
        return current_user
    return await validate_employee_uploaded_file(
        file=file, current_user=current_user.data
    )


@router.post("/bulk/preview", response_model=SuccessResponse)
async def bulk_preview_employees(
    payload: EmployeeBulkPreview,
    current_user: dict = Depends(get_current_user),
    employee_db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    projects_db: Session = Depends(get_projects_db),
    permission: None = Depends(require_permission("employee deck", "create")),
):
    """
    Step 2: Preview bulk employee upload.
    """
    if not current_user.data:
        return current_user
    return await preview_bulk_employees(
        payload=payload,
        employee_db=employee_db,
        roles_db=roles_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.post("/bulk/import", response_model=SuccessResponse)
async def import_bulk_employees_api(
    payload: EmployeeBulkImport,
    employee_db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    projects_db: Session = Depends(get_projects_db),
    salary_db: Session = Depends(get_salary_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("employee deck", "create")),
):
    """
    Step 3: Import the validated and previewed bulk employees into the database.
    """
    if not current_user.data:
        return current_user
    return await import_bulk_employees(
        payload=payload,
        employee_db=employee_db,
        roles_db=roles_db,
        projects_db=projects_db,
        salary_db=salary_db,
        current_user=current_user.data,
    )


@router.get("/my-team", response_model=SuccessResponse)
async def get_my_team(
    employee_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    filters:UtilsFilter = Depends(),  # Add filters for team members
):
    """
    Returns the list of employees who report to the current authenticated user.
    """
    if not current_user.data:
        return current_user
    return await get_team_for_manager(db=employee_db, current_user=current_user.data, filters=filters)


@router.get("/management/emp", response_model=SuccessResponse)
async def get_employees_with_non_employee_role_route(
    employee_db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
    current_user: dict = Depends(get_current_user),
    filters: UtilsFilter = Depends(),  # Add filters for team members
):
    """
    Get all employees whose active role is not 'employee'.
    """
    if not current_user.data:
        return current_user
    return await get_employees_with_non_employee_role(
        employee_db=employee_db, roles_db=roles_db, filters=filters
    )


@router.get("/active-employees", response_model=SuccessResponse)
def get_active_employees_route(
    limit: int = Query(
        30,
        ge=1,
        le=100,
        description=(
            "Page size for cursor pagination. "
            "Number of records returned per call (1-100, default 30). "
            "Keep this consistent across calls in the same scroll session."
        ),
    ),
    cursor: Optional[str] = Query(
        None,
        description=(
            "Opaque keyset cursor used for infinite-scroll pagination.\n\n"
            "How to use:\n"
            "1. First call: do NOT send `cursor` (or send empty). Server returns "
            "the first page sorted by `last_seen_at DESC, employee_id ASC` and "
            "includes a `next_cursor` in the response.\n"
            "2. Next call: pass the value of `next_cursor` from the previous "
            "response as `cursor`. Keep the same `limit` and filters (e.g. "
            "`search`).\n"
            "3. Stop when the response returns `next_cursor: null` or "
            "`has_more: false`.\n\n"
            "Notes:\n"
            "- The cursor encodes the last row's (last_seen_at, employee_id), "
            "so it is filter-specific. Changing `search` invalidates a cursor "
            "from a previous query; restart from page 1 in that case.\n"
            "- Cursors are opaque — do not parse or construct them on the "
            "client. Treat them as a black-box token."
        ),
    ),
    search: Optional[str] = Query(
        None,
        description=(
            "Optional case-insensitive partial search across employee "
            "short_name, employee_code, first_name and last_name."
        ),
    ),
    current_user: dict = Depends(get_current_user),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    geo_tracking_db: Session = Depends(get_geo_tracking_db),
    permission: None = Depends(require_permission("Attendance", "View")),
):
    """
    GET /employee/active-employees

    Generic cursor-paginated feed of employees who are "active today" — i.e.
    they marked attendance today and have at least one stored location.
    Returns the latest location for each so the same payload powers the
    left-side list and the map pins on the live tracking screen, and any
    other screen that needs an active-employees roster.

    Sort
    ----
    last_seen_at DESC, employee_id ASC (deterministic tie-breaker).

    Cursor pagination (infinite scroll)
    -----------------------------------
    1. First page: call without `cursor`.
       GET /employee/active-employees?limit=30
    2. Use `next_cursor` from the response for the next page.
       GET /employee/active-employees?limit=30&cursor=<next_cursor>
    3. Stop when `has_more=false` or `next_cursor=null`.

    Keep `limit` and any filters (e.g. `search`) identical across calls in
    the same scroll session, otherwise restart from page 1.
    """
    if not current_user.data:
        return current_user

    return get_active_employees_with_location(
        current_user=current_user.data,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        geo_tracking_db=geo_tracking_db,
        limit=limit,
        cursor=cursor,
        search=search,
    )
