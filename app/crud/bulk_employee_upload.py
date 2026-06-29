import os
import uuid

import pandas as pd
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.employee import add_employee_crud
from app.models.model import Circle, Employee, Role
from app.schemas.employee import CompleteEmployeeDetails
from app.utils.redis_utils import cache_get, cache_set
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    clean_dataframe_missing_values,
    clean_pandas_missing_values,
    format_pydantic_errors,
    normalize_date_columns,
    read_uploaded_file,
)


def get_required_columns():
    # Required columns for CompleteEmployeeDetails
    return [
        "role",
        "email",
        "employee_code",
        "first_name",
        "phone",
        "circle",
        "designation",
        "department",
        "branch",
        "division",
        "date_of_joining",
        "office_address_lat",
        "office_address_long",
        "reporting_manager",
    ]


def get_optional_columns():
    # Optional columns for CompleteEmployeeDetails
    return [
        "middle_name",
        "last_name",
        "short_name",
        "date_of_birth",
        "gender",
        "date_of_leaving",
        "fathers_name",
        "mothers_name",
        "marital_status",
        "spouse_name",
        "alternate_phone",
        "pan_no",
        "adhar_no",
        "present_res_no",
        "present_res_name",
        "present_road_street",
        "present_locality_area",
        "present_city",
        "present_state",
        "present_pincode",
        "permanent_res_no",
        "permanent_res_name",
        "permanent_road_street",
        "permanent_locality_area",
        "permanent_city",
        "permanent_state",
        "permanent_pincode",
        # --- Salary (all optional; whole salary block is optional) ---
        # Earnings
        "salary_basic",
        "salary_hra",
        "salary_conv_allowance",
        "salary_medical_allowance",
        "salary_other_allowances",
        "salary_statutory_bonus",
        "salary_gross",
        # Employer deductions
        "salary_employer_pf",
        "salary_employer_pf_admin_charges",
        "salary_employer_esic",
        "salary_employer_insurance",
        "salary_employer_lwf",
        "salary_employer_total_deduction",
        # Employee deductions
        "salary_employee_pf",
        "salary_employee_esic",
        "salary_employee_tds",
        "salary_employee_lwf",
        "salary_employee_professional_tax",
        "salary_employee_total_deduction",
        # Totals & metadata
        "salary_net_take_home",
        "salary_monthly_ctc",
        "salary_annual_ctc",
        "salary_currency",
        "salary_remarks",
        "salary_effective_from",
        "salary_effective_to",
    ]


def get_column_mapping_obj(*, required_columns, optional_columns, file_columns):
    # Suggest mapping based on possible names (normalize spaces)
    possible_names = {
        "role": [
            "role",
            "role_id",
            "role id",
            "role name",
            "roleName",
        ],  # changed key from "role_id" to "role"
        "email": ["email", "email_id", "email id", "emailId"],
        "employee_code": [
            "employee_code",
            "employee code",
            "emp_code",
            "emp code",
            "employeeCode",
        ],
        "first_name": ["first_name", "first name", "firstname", "firstName"],
        "middle_name": ["middle_name", "middle name", "middlename", "middleName"],
        "last_name": ["last_name", "last name", "lastname", "lastName"],
        "short_name": ["short_name", "short name", "shortname", "shortName"],
        "phone": ["phone", "phone_number", "phone number", "mobile", "mobile_number"],
        "date_of_birth": ["date_of_birth", "dob", "birthdate", "dateofbirth"],
        "gender": ["gender", "sex"],
        "circle": ["circle", "circle_code", "circle code"],
        "designation": ["designation", "job_title", "job title"],
        "department": ["department", "dept"],
        "branch": ["branch"],
        "division": ["division"],
        "date_of_joining": ["date_of_joining", "doj", "joining_date", "dateofjoining"],
        "date_of_leaving": ["date_of_leaving", "dol", "leaving_date", "dateofleaving"],
        "reporting_manager": [
            "reporting_manager",
            "manager_id",
            "manager id",
            "reporting manager",
        ],
        "office_address_lat": [
            "office_address_lat",
            "office address lat",
            "latitude",
            "lat",
        ],
        "office_address_long": [
            "office_address_long",
            "office address long",
            "longitude",
            "long",
            "lng",
        ],
        "fathers_name": ["fathers_name", "father name", "father's name"],
        "mothers_name": ["mothers_name", "mother name", "mother's name"],
        "marital_status": ["marital_status", "marital status", "marital"],
        "spouse_name": ["spouse_name", "spouse name"],
        "alternate_phone": [
            "alternate_phone",
            "alternate phone",
            "alt_phone",
            "alt phone",
        ],
        "pan_no": ["pan_no", "pan no", "pan"],
        "adhar_no": ["adhar_no", "aadhar_no", "aadhar no", "adhar no", "aadhar"],
        "present_res_no": ["present_res_no", "present res no", "present_residence_no"],
        "present_res_name": [
            "present_res_name",
            "present res name",
            "present_residence_name",
        ],
        "present_road_street": ["present_road_street", "present road street"],
        "present_locality_area": ["present_locality_area", "present locality area"],
        "present_city": ["present_city", "present city"],
        "present_state": ["present_state", "present state"],
        "present_pincode": ["present_pincode", "present pincode"],
        "permanent_res_no": [
            "permanent_res_no",
            "permanent res no",
            "permanent_residence_no",
        ],
        "permanent_res_name": [
            "permanent_res_name",
            "permanent res name",
            "permanent_residence_name",
        ],
        "permanent_road_street": ["permanent_road_street", "permanent road street"],
        "permanent_locality_area": [
            "permanent_locality_area",
            "permanent locality area",
        ],
        "permanent_city": ["permanent_city", "permanent city"],
        "permanent_state": ["permanent_state", "permanent state"],
        "permanent_pincode": ["permanent_pincode", "permanent pincode"],
        # --- Salary aliases ---
        "salary_basic": ["salary_basic", "salary basic", "basic", "basic_salary", "basic salary"],
        "salary_hra": ["salary_hra", "salary hra", "hra"],
        "salary_conv_allowance": [
            "salary_conv_allowance",
            "salary conv allowance",
            "conv_allowance",
            "conveyance",
            "conveyance_allowance",
        ],
        "salary_medical_allowance": [
            "salary_medical_allowance",
            "salary medical allowance",
            "medical_allowance",
            "medical",
        ],
        "salary_other_allowances": [
            "salary_other_allowances",
            "salary other allowances",
            "other_allowances",
            "other",
        ],
        "salary_statutory_bonus": [
            "salary_statutory_bonus",
            "salary statutory bonus",
            "statutory_bonus",
            "bonus",
        ],
        "salary_gross": [
            "salary_gross",
            "salary gross",
            "gross_salary",
            "gross",
        ],
        "salary_employer_pf": [
            "salary_employer_pf",
            "employer_pf",
            "employer pf",
        ],
        "salary_employer_pf_admin_charges": [
            "salary_employer_pf_admin_charges",
            "employer_pf_admin_charges",
            "pf_admin_charges",
            "pf admin charges",
        ],
        "salary_employer_esic": [
            "salary_employer_esic",
            "employer_esic",
            "employer esic",
        ],
        "salary_employer_insurance": [
            "salary_employer_insurance",
            "employer_insurance",
            "insurance",
        ],
        "salary_employer_lwf": [
            "salary_employer_lwf",
            "employer_lwf",
            "employer lwf",
        ],
        "salary_employer_total_deduction": [
            "salary_employer_total_deduction",
            "employer_total_deduction",
            "employer total deduction",
        ],
        "salary_employee_pf": [
            "salary_employee_pf",
            "employee_pf",
            "employee pf",
        ],
        "salary_employee_esic": [
            "salary_employee_esic",
            "employee_esic",
            "employee esic",
        ],
        "salary_employee_tds": [
            "salary_employee_tds",
            "employee_tds",
            "tds",
        ],
        "salary_employee_lwf": [
            "salary_employee_lwf",
            "employee_lwf",
            "employee lwf",
        ],
        "salary_employee_professional_tax": [
            "salary_employee_professional_tax",
            "employee_professional_tax",
            "professional_tax",
            "professional tax",
            "ptax",
        ],
        "salary_employee_total_deduction": [
            "salary_employee_total_deduction",
            "employee_total_deduction",
            "employee total deduction",
        ],
        "salary_net_take_home": [
            "salary_net_take_home",
            "net_take_home",
            "net take home",
            "take_home",
        ],
        "salary_monthly_ctc": [
            "salary_monthly_ctc",
            "monthly_ctc",
            "monthly ctc",
        ],
        "salary_annual_ctc": [
            "salary_annual_ctc",
            "annual_ctc",
            "annual ctc",
            "ctc",
        ],
        "salary_currency": ["salary_currency", "currency"],
        "salary_remarks": ["salary_remarks", "salary remarks", "salary_notes"],
        "salary_effective_from": [
            "salary_effective_from",
            "effective_from",
            "effective from",
        ],
        "salary_effective_to": [
            "salary_effective_to",
            "effective_to",
            "effective to",
        ],
    }

    def normalize(s):
        return " ".join(str(s).strip().lower().split())

    file_columns_norm = [normalize(col) for col in file_columns]
    mapping = {}
    for col in required_columns + optional_columns:
        match = ""
        norm_names = [normalize(name) for name in possible_names.get(col, [])]
        for idx, fc_norm in enumerate(file_columns_norm):
            if fc_norm in norm_names:
                match = file_columns[idx]
                break
        mapping[col] = match
    return mapping


def get_bulk_upload_columns():
    required_columns = get_required_columns()
    optional_columns = get_optional_columns()
    all_columns = required_columns + optional_columns
    return SuccessResponse(
        code=200,
        message="Bulk upload columns fetched successfully.",
        data={"all_columns": all_columns},
        success=True,
    )


async def validate_employee_uploaded_file(*, file, current_user: dict):
    # Only accept Excel files and csv files
    if not (
        file.filename.endswith(".xlsx")
        or file.filename.endswith(".xls")
        or file.filename.endswith(".csv")
    ):
        return ErrorResponse(
            code=400,
            message="Only Excel files (.xlsx, .xls) and CSV files (.csv) are accepted for bulk upload.",
        )
    employee_id = current_user["employee_id"]
    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "static", "temp_uploads", "employees", str(employee_id)
    )
    os.makedirs(temp_upload_dir, exist_ok=True)
    file_ext = os.path.splitext(file.filename)[1]
    file_id = f"{uuid.uuid4().hex}{file_ext}"
    file_path = os.path.join(temp_upload_dir, file_id)
    contents = await file.read()
    with open(file_path, "wb") as f:
        f.write(contents)
    try:
        df = read_uploaded_file(contents, file.filename)
        
        # Check if file reading failed
        if isinstance(df, ErrorResponse):
            os.remove(file_path)
            return df
        
        columns = [col for col in df.columns]
        if df.empty or len(columns) == 0:
            os.remove(file_path)
            return ErrorResponse(
                code=400,
                message="Uploaded file is empty.",
            )
    except Exception:
        os.remove(file_path)
        return ErrorResponse(
            code=400,
            message="Something went wrong.",
        )
    required_columns = get_required_columns()
    optional_columns = get_optional_columns()
    mapped_columns = get_column_mapping_obj(
        required_columns=required_columns,
        optional_columns=optional_columns,
        file_columns=columns,
    )
    response_data = {
        "file_id": file_id,
        "required_columns": required_columns,
        "optional_columns": optional_columns,
        "mapped_columns": mapped_columns,
        "file_columns": columns,
    }
    return SuccessResponse(
        code=200,
        message="File uploaded and stored successfully.",
        data=response_data,
    )


def build_complete_employee_details_from_row(row):
    """
    Build CompleteEmployeeDetails from a row dict.
    Used in both preview and import functions to avoid column mismatch and keep code concise.
    """
    return CompleteEmployeeDetails(
        role_id=row.get("role_id"),
        core={
            "email": row.get("email"),
            "employee_code": row.get("employee_code"),
            "first_name": row.get("first_name"),
            "middle_name": row.get("middle_name"),
            "last_name": row.get("last_name"),
            "short_name": row.get("short_name"),
            "phone": row.get("phone"),
            "date_of_birth": row.get("date_of_birth"),
            "gender": row.get("gender"),
        },
        job_details={
            "circle": row.get("circle"),
            "designation": row.get("designation"),
            "department": row.get("department"),
            "branch": row.get("branch"),
            "division": row.get("division"),
            "date_of_joining": row.get("date_of_joining"),
            "date_of_leaving": row.get("date_of_leaving"),
            "reporting_manager": row.get("reporting_manager_id"),
        },
        emp_details=(
            {
                "fathers_name": row.get("fathers_name"),
                "mothers_name": row.get("mothers_name"),
                "marital_status": row.get("marital_status"),
                "spouse_name": row.get("spouse_name"),
                "alternate_phone": row.get("alternate_phone"),
                "pan_no": row.get("pan_no"),
                "adhar_no": str(row.get("adhar_no")),
            }
            if any(
                row.get(k)
                for k in [
                    "fathers_name",
                    "mothers_name",
                    "marital_status",
                    "spouse_name",
                    "alternate_phone",
                    "pan_no",
                    "adhar_no",
                ]
            )
            else None
        ),
        addresses=(
            [
                {
                    "type": "present",
                    "res_no": row.get("present_res_no"),
                    "res_name": row.get("present_res_name"),
                    "road_street": row.get("present_road_street"),
                    "locality_area": row.get("present_locality_area"),
                    "city": row.get("present_city"),
                    "state": row.get("present_state"),
                    "pincode": row.get("present_pincode"),
                },
                {
                    "type": "permanent",
                    "res_no": row.get("permanent_res_no"),
                    "res_name": row.get("permanent_res_name"),
                    "road_street": row.get("permanent_road_street"),
                    "locality_area": row.get("permanent_locality_area"),
                    "city": row.get("permanent_city"),
                    "state": row.get("permanent_state"),
                    "pincode": row.get("permanent_pincode"),
                },
            ]
            if any(
                row.get(f"present_{field}")
                for field in [
                    "res_no",
                    "res_name",
                    "road_street",
                    "locality_area",
                    "city",
                    "state",
                    "pincode",
                ]
            )
            or any(
                row.get(f"permanent_{field}")
                for field in [
                    "res_no",
                    "res_name",
                    "road_street",
                    "locality_area",
                    "city",
                    "state",
                    "pincode",
                ]
            )
            else None
        ),
        official_location={
            "latitude": row.get("office_address_lat"),
            "longitude": row.get("office_address_long"),
        },
        salary=_build_salary_block_from_row(row),
    )


# Keys from the row dict that, if any are present, mean the user is trying to
# upload a salary for this employee. Used to decide whether to build the salary
# block or leave it `None`.
_SALARY_TRIGGER_KEYS = (
    "salary_basic",
    "salary_hra",
    "salary_conv_allowance",
    "salary_medical_allowance",
    "salary_other_allowances",
    "salary_statutory_bonus",
    "salary_gross",
    "salary_monthly_ctc",
    "salary_annual_ctc",
    "salary_net_take_home",
    "salary_employer_total_deduction",
    "salary_employee_total_deduction",
)


def _to_amount(value) -> float:
    """Coerce a row cell to float. Empty / NaN / blank strings -> 0.0.

    Salary cross-field consistency is enforced by `SalaryCreate`, so any bad
    value will surface as a Pydantic validation error in the preview logs.
    """
    if value is None:
        return 0.0
    try:
        if pd.isna(value):
            return 0.0
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        v = value.strip()
        if not v:
            return 0.0
        try:
            return float(v)
        except ValueError:
            return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _build_salary_block_from_row(row: dict):
    """Translate the flat `salary_*` row columns into a `SalaryCreate` dict.

    Returns `None` if no salary columns were filled in for this row, so the
    employee is created without a salary record (same behaviour as omitting
    `salary` in the manual `/employee/manual` payload).
    """
    if not any(row.get(k) not in (None, "") for k in _SALARY_TRIGGER_KEYS):
        return None

    currency = row.get("salary_currency")
    currency = (
        str(currency).strip().upper() if currency not in (None, "") else "INR"
    )

    remarks = row.get("salary_remarks")
    if remarks in (None, ""):
        remarks = None
    else:
        remarks = str(remarks).strip() or None

    return {
        "basic": _to_amount(row.get("salary_basic")),
        "hra": _to_amount(row.get("salary_hra")),
        "conv_allowance": _to_amount(row.get("salary_conv_allowance")),
        "medical_allowance": _to_amount(row.get("salary_medical_allowance")),
        "other_allowances": _to_amount(row.get("salary_other_allowances")),
        "statutory_bonus": _to_amount(row.get("salary_statutory_bonus")),
        "gross_salary": _to_amount(row.get("salary_gross")),
        "employer_deduction": {
            "pf": _to_amount(row.get("salary_employer_pf")),
            "pf_admin_charges": _to_amount(
                row.get("salary_employer_pf_admin_charges")
            ),
            "esic": _to_amount(row.get("salary_employer_esic")),
            "insurance": _to_amount(row.get("salary_employer_insurance")),
            "lwf": _to_amount(row.get("salary_employer_lwf")),
        },
        "employer_total_deduction": _to_amount(
            row.get("salary_employer_total_deduction")
        ),
        "employee_deduction": {
            "pf": _to_amount(row.get("salary_employee_pf")),
            "esic": _to_amount(row.get("salary_employee_esic")),
            "tds": _to_amount(row.get("salary_employee_tds")),
            "lwf": _to_amount(row.get("salary_employee_lwf")),
            "professional_tax": _to_amount(
                row.get("salary_employee_professional_tax")
            ),
        },
        "employee_total_deduction": _to_amount(
            row.get("salary_employee_total_deduction")
        ),
        "net_take_home": _to_amount(row.get("salary_net_take_home")),
        "monthly_ctc": _to_amount(row.get("salary_monthly_ctc")),
        "annual_ctc": _to_amount(row.get("salary_annual_ctc")),
        "currency": currency,
        "remarks": remarks,
        "effective_from": row.get("salary_effective_from") or None,
        "effective_to": row.get("salary_effective_to") or None,
    }


def convert_phone_to_str(row: dict) -> dict:
    """
    Ensure phone and alternate_phone fields are always strings (for Pydantic validation).
    If the value is a number, convert to string and add '+' if missing.
    """
    for key in ["phone", "alternate_phone"]:
        val = row.get(key)
        if val is not None:
            # Convert to string if not already
            if not isinstance(val, str):
                val = str(val)
            # Add '+' if missing and value is all digits
            if val and not val.startswith("+") and val.isdigit():
                val = "+" + val
            row[key] = val
    return row


# Columns that must be coerced to a plain ISO `YYYY-MM-DD` string before
# Pydantic validation. Excel / Google Sheets surface date cells as
# `pandas.Timestamp` (datetime64[ns]) and stringifying those tacks on
# `00:00:00`, which fails `date` parsing.
_DATE_COLUMNS = (
    "date_of_birth",
    "date_of_joining",
    "date_of_leaving",
    "salary_effective_from",
    "salary_effective_to",
)


async def preview_bulk_employees(
    *,
    payload: dict,
    employee_db: Session,
    roles_db: Session,
    projects_db: Session,
    current_user: dict,
):
    employee_id = current_user["employee_id"]
    file_id = payload.file_id
    column_mapping = payload.mapped_columns
    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "static", "temp_uploads", "employees", str(employee_id)
    )
    file_path = os.path.join(temp_upload_dir, file_id)
    if not os.path.exists(file_path):
        return ErrorResponse(code=404, message="File not found. Invalid file_id.")
    try:
        with open(file_path, "rb") as f:
            contents = f.read()
        df = read_uploaded_file(contents, file_id)
        
        # Check if file reading failed
        if isinstance(df, ErrorResponse):
            return df
        
        df = clean_dataframe_missing_values(df)
    except Exception:
        return ErrorResponse(code=500, message="Something went wrong")
    required_columns = get_required_columns()
    get_optional_columns()
    file_columns = [col for col in df.columns]
    missing_mappings = [col for col in required_columns if not column_mapping.get(col)]
    if missing_mappings:
        return ErrorResponse(
            code=400,
            message=f"Missing mapping for required columns: {', '.join(missing_mappings)}",
        )
    invalid_mappings = [
        v for v in column_mapping.values() if v and v not in file_columns
    ]
    if invalid_mappings:
        return ErrorResponse(
            code=400,
            message=f"Mapped columns not found in file: {', '.join(invalid_mappings)}",
        )
    # Check for duplicates in file using employee_code and email
    duplicate_subset = [
        column_mapping.get("employee_code"),
        column_mapping.get("email"),
    ]
    file_duplicates = df.duplicated(subset=duplicate_subset, keep=False)
    # Reference data for role and circle
    role_names = df[column_mapping.get("role")].dropna().unique().tolist()
    # Convert all role names to lowercase for case-insensitive matching
    role_names_lower = [str(r).strip().lower() for r in role_names]
    roles = (
        roles_db.query(Role.id, Role.role_name)
        .filter(func.lower(Role.role_name).in_(role_names_lower), Role.is_active == 1)
        .all()
    )
    # Build mapping with lowercase keys for comparison
    role_name_to_id = {r.role_name.lower(): r.id for r in roles}
    valid_role_names = set(role_name_to_id.keys())

    # Reporting manager emails
    reporting_manager_emails = (
        df[column_mapping.get("reporting_manager")].dropna().unique().tolist()
    )
    # Ensure all emails are strings and valid email format
    valid_reporting_manager_emails = []
    invalid_reporting_manager_emails = set()
    for e in reporting_manager_emails:
        e_str = str(e).strip()
        # Basic email format check
        if "@" in e_str and "." in e_str.split("@")[-1]:
            valid_reporting_manager_emails.append(e_str)
        else:
            invalid_reporting_manager_emails.add(e_str)
    managers = (
        employee_db.query(Employee.employee_id, Employee.email)
        .filter(
            Employee.email.in_(valid_reporting_manager_emails), Employee.is_active == 1
        )
        .all()
    )
    manager_email_to_id = {m.email: m.employee_id for m in managers}
    valid_manager_emails = set(manager_email_to_id.keys())

    circle_codes = df[column_mapping.get("circle")].dropna().unique().tolist()
    circles = (
        projects_db.query(Circle.code)
        .filter(Circle.code.in_(circle_codes), Circle.is_active == 1)
        .all()
    )
    valid_circle_codes = set(c.code for c in circles)
    # Existing employees in DB for duplicate check
    existing_employees = (
        employee_db.query(
            func.lower(Employee.employee_code), func.lower(Employee.email)
        )
        .filter(Employee.is_active == 1)
        .all()
    )
    existing_emp_set = set((e[0], e[1]) for e in existing_employees)
    logs = []
    ready_count = 0
    error_count = 0
    duplicate_count = 0
    for idx, row in df.iterrows():
        row_dict = {}
        for key, mapped_col in column_mapping.items():
            val = row.get(mapped_col, None) if mapped_col else None
            row_dict[key] = val
        row_dict = clean_pandas_missing_values(row_dict)
        row_dict = convert_phone_to_str(row_dict)
        row_dict = normalize_date_columns(row_dict, _DATE_COLUMNS)
        error_list = []
        status = ""
        # Required field check
        for req in required_columns:
            if pd.isna(row_dict.get(req, None)) or str(row_dict.get(req)).strip() == "":
                error_list.append(f"Missing required field: {req}")
        # Validate role
        role_val = row_dict.get("role")
        role_val_lower = str(role_val).strip().lower() if role_val else ""
        if role_val_lower not in valid_role_names:
            error_list.append(f"Invalid role: {role_val}")
        else:
            row_dict["role_id"] = role_name_to_id[role_val_lower]
        # Validate reporting_manager
        manager_email_val = row_dict.get("reporting_manager")
        manager_email_val_str = (
            str(manager_email_val).strip() if manager_email_val else ""
        )

        if manager_email_val:
            if manager_email_val_str in invalid_reporting_manager_emails:
                error_list.append(
                    f"Reporting manager must be a valid email, got '{manager_email_val_str}'"
                )
            elif manager_email_val_str not in valid_manager_emails:
                error_list.append(
                    f"Invalid reporting manager email: {manager_email_val_str}"
                )
            else:
                row_dict["reporting_manager_id"] = manager_email_to_id.get(
                    manager_email_val_str
                )
        else:
            row_dict["reporting_manager_id"] = None
        # Validate circle
        circle_val = row_dict.get("circle")
        if circle_val and circle_val not in valid_circle_codes:
            error_list.append(f"Invalid circle: {circle_val}")
        # Pydantic model validation (add errors to error_list)
        try:
            build_complete_employee_details_from_row(row_dict)
        except ValidationError as ve:
            error_list.extend(format_pydantic_errors(ve.errors()))

        # Duplicate in file
        emp_code_val = str(row_dict.get("employee_code", "")).lower()
        email_val = str(row_dict.get("email", "")).lower()
        if file_duplicates[idx]:
            error_list.append("Duplicate row in uploaded file")
            status = "duplicate"
            duplicate_count += 1
        # Duplicate in DB
        if (emp_code_val, email_val) in existing_emp_set:
            error_list.append("Employee code/email already exists in database")
            status = "duplicate"
            duplicate_count += 1
        # Set status
        if error_list and not status:
            status = "error"
            error_count += 1
        elif not error_list:
            status = "ready"
            ready_count += 1
        row_dict["error"] = error_list
        row_dict["status"] = status
        row_dict["row_number"] = idx + 2
        logs.append(row_dict)
    unmapped_columns = [
        key for key, value in column_mapping.items() if not value or not value.strip()
    ]
    total_rows = len(df)
    skipped_rows = total_rows - ready_count
    response_data = {
        "file_id": file_id,
        "total_rows": total_rows,
        "ready_to_insert": ready_count,
        "skipped_rows": skipped_rows,
        "error_rows": error_count,
        "duplicate_rows": duplicate_count,
        "logs": logs,
        "mapped_columns": column_mapping,
        "unmapped_columns": unmapped_columns,
    }
    cache_key = f"employee_bulk_preview:{file_id}:{employee_id}"
    try:
        await cache_set(cache_key, {"data": response_data}, ttl=300)
    except Exception as e:
        print(f"Error caching data: {e}")
    return SuccessResponse(
        code=200,
        message="Preview generated.",
        data=response_data,
    )


async def import_bulk_employees(
    payload: dict,
    employee_db: Session,
    roles_db: Session,
    projects_db: Session,
    current_user: dict,
    salary_db: Session = None,
):
    employee_id = current_user["employee_id"]
    file_id = payload.file_id
    cache_key = f"employee_bulk_preview:{file_id}:{employee_id}"
    cached_data = await cache_get(cache_key)
    if cached_data:
        logs = cached_data["data"]["logs"]
        cached_data["data"].get("mapped_columns", {})
    else:
        preview_result = await preview_bulk_employees(
            payload=payload,
            employee_db=employee_db,
            roles_db=roles_db,
            projects_db=projects_db,
            current_user=current_user,
        )
        if preview_result.code != 200:
            return preview_result
        logs = preview_result.data["logs"]
        payload.get("mapped_columns", {})
    inserted_count = 0
    skipped_count = 0
    error_logs = []
    for row in logs:
        if row["status"] == "ready":
            try:
                clean_row = clean_pandas_missing_values(row)
                clean_row = convert_phone_to_str(clean_row)
                clean_row = normalize_date_columns(clean_row, _DATE_COLUMNS)
                payload_obj = build_complete_employee_details_from_row(clean_row)
                result = await add_employee_crud(
                    payload=payload_obj,
                    db=employee_db,
                    projects_db=projects_db,
                    roles_db=roles_db,
                    salary_db=salary_db,
                    current_user=current_user,
                )
                if result.code == 200:
                    inserted_count += 1
                else:
                    skipped_count += 1
                    row["error"].append(result.message)
                    error_logs.append(row)
            except ValidationError as ve:
                skipped_count += 1
                # Format Pydantic errors for readability
                formatted_errors = format_pydantic_errors(ve.errors())
                row["error"].extend(formatted_errors)
                error_logs.append(row)
            except Exception as e:
                skipped_count += 1
                row["error"].append(str(e))
                error_logs.append(row)
        else:
            skipped_count += 1
            error_logs.append(row)

    summary = {
        "total_rows": len(logs),
        "inserted_count": inserted_count,
        "skipped_count": skipped_count,
        "error_logs": error_logs,
    }

    # Remove temp file only if at least one record was inserted
    if inserted_count > 0:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        temp_upload_dir = os.path.join(
            base_dir, "..", "static", "temp_uploads", "employees", str(employee_id)
        )
        file_path = os.path.join(temp_upload_dir, file_id)
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception as e:
                print(f"Error removing temp file: {e}")

    return SuccessResponse(
        code=200,
        message="Bulk import completed.",
        data=summary,
        success=True,
    )
