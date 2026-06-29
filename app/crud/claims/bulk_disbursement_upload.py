import math
import os
import uuid
from datetime import datetime

import pandas as pd
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import (
    Circle,
    ClaimExpense,
    Claims,
    Disbursement,
    Employee,
    EmployeeJobDetail,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id, read_uploaded_file


def get_bulk_disbursement_columns():
    required_columns = [
        "claim_unique_id",
        "employee_email",
        "circle_code",
        "amount_disbursed",
    ]
    optional_columns = ["remarks"]
    display_columns = [
        "total_amount",
        "pending_amount",
    ]  # Frontend will populate these from get_disbursement_list API
    all_columns = required_columns + optional_columns + display_columns
    return SuccessResponse(
        code=200,
        message="Bulk disbursement columns fetched successfully.",
        data={
            "all_columns": all_columns,
            "required_columns": required_columns,
            "optional_columns": optional_columns,
            "display_columns": display_columns,
        },
        success=True,
    )


def get_column_mapping_obj(required_columns, optional_columns, file_columns):
    # Normalize and suggest mapping
    def normalize(s):
        return " ".join(str(s).strip().lower().split())

    file_columns_norm = [normalize(col) for col in file_columns]
    possible_names = {
        "claim_unique_id": [
            "claim_unique_id",
            "claim unique id",
            "claim_uniqueid",
            "claimuniqueid",
            "claim id",
            "claimid",
            "claim number",
            "claim_no",
        ],
        "employee_email": ["employee_email", "email", "employee email", "emp email"],
        "circle_code": [
            "circle_code",
            "circle code",
            "circlecode",
            "circle id",
            "circleid",
            "circle",
        ],
        "amount_disbursed": [
            "amount_disbursed",
            "amount disbursed",
            "amount",
            "disbursed amount",
            "amt",
            "pay",
        ],
        "remarks": ["remarks", "remark", "note", "comments"],
    }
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


def get_employee_id_by_email(email, employees_db):
    if not email:
        return None
    email_clean = str(email).strip().lower()
    emp = (
        employees_db.query(Employee)
        .filter(
            func.lower(func.trim(Employee.email)) == email_clean,
            Employee.is_active == 1,
        )
        .first()
    )
    return emp.employee_id if emp else None


def get_circle_id_by_code(code, projects_db):
    if not code:
        return None
    code_clean = str(code).strip().lower()
    circle = (
        projects_db.query(Circle)
        .filter(func.lower(func.trim(Circle.code)) == code_clean, Circle.is_active == 1)
        .first()
    )
    return circle.id if circle else None


async def validate_disbursement_uploaded_file(*, file, current_user: dict):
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
        base_dir, "..", "..", "static", "temp_uploads", "disbursement", str(employee_id)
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
            return ErrorResponse(code=400, message="Uploaded file is empty.")
    except Exception:
        os.remove(file_path)
        return ErrorResponse(code=400, message="Something went wrong.")
    required_columns = [
        "claim_unique_id",
        "employee_email",
        "circle_code",
        "amount_disbursed",
    ]
    optional_columns = ["remarks"]
    mapped_columns = get_column_mapping_obj(required_columns, optional_columns, columns)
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


async def preview_bulk_disbursement(
    *,
    payload,
    reimbursement_db: Session,
    employees_db: Session,
    projects_db: Session,
    current_user: dict,
):
    employee_id = current_user["employee_id"]
    file_id = payload.file_id
    column_mapping = payload.mapped_columns
    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "..", "static", "temp_uploads", "disbursement", str(employee_id)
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
    except Exception:
        return ErrorResponse(code=500, message="Something went wrong")
    required_columns = [
        "claim_unique_id",
        "employee_email",
        "circle_code",
        "amount_disbursed",
    ]
    optional_columns = ["remarks"]
    file_columns = [col for col in df.columns]
    missing_mappings = [col for col in required_columns if not column_mapping.get(col)]
    if missing_mappings:
        return ErrorResponse(
            code=400,
            message=f"Missing mapping for required columns: {', '.join(missing_mappings)}",
        )

    mapping_errors = []
    # Detect duplicate mapping values
    mapped_values = [v for v in column_mapping.values() if v and str(v).strip()]
    if len(set(mapped_values)) != len(mapped_values):
        mapping_errors.append(
            "Duplicate mappings detected. Each field should map to a unique column."
        )

    invalid_mappings = [
        v for v in column_mapping.values() if v and v not in file_columns
    ]
    if invalid_mappings:
        mapping_errors.append(
            f"Mapped columns not found in file: {', '.join(invalid_mappings)}"
        )

    claim_col = column_mapping.get("claim_unique_id")
    if not claim_col or claim_col not in df.columns:
        mapping_errors.append("Invalid mapping for claim_unique_id.")
        duplicate_claims = [False] * len(df)
    else:
        duplicate_claims = df[claim_col].duplicated(keep=False)
    logs = []
    ready_count = 0
    error_count = 0
    duplicate_count = 0
    for idx, row in df.iterrows():
        row_dict = {
            key: row.get(column_mapping.get(key), None) for key in column_mapping
        }
        error_list = []
        status = ""
        if mapping_errors:
            error_list.extend(mapping_errors)
        # Required fields
        for req in required_columns:
            if pd.isna(row_dict.get(req, None)) or str(row_dict.get(req)).strip() == "":
                error_list.append(f"Missing required field: {req}")
        # Validate claim_unique_id
        claim_unique_id_val = row_dict.get("claim_unique_id")
        if (
            claim_unique_id_val is None
            or str(claim_unique_id_val).strip() == ""
            or (
                isinstance(claim_unique_id_val, float)
                and math.isnan(claim_unique_id_val)
            )
        ):
            error_list.append("Missing or invalid claim_unique_id")
            claim = None
        else:
            claim = (
                reimbursement_db.query(Claims)
                .filter(Claims.claim_unique_id == str(claim_unique_id_val))
                .first()
            )
        if not claim and "Missing or invalid claim_unique_id" not in error_list:
            error_list.append(
                f"Invalid claim_unique_id: {row_dict.get('claim_unique_id')}"
            )
        # Validate employee_email
        emp_id = get_employee_id_by_email(row_dict.get("employee_email"), employees_db)
        if not emp_id:
            error_list.append(
                f"Employee email not found: {row_dict.get('employee_email')}"
            )
        emp_circle_id = None
        if emp_id:
            job_detail = (
                employees_db.query(EmployeeJobDetail)
                .filter(EmployeeJobDetail.employee_id == emp_id)
                .first()
            )
            emp_circle_id = job_detail.circle_id if job_detail else None
        # Validate circle_code
        circle_id = get_circle_id_by_code(row_dict.get("circle_code"), projects_db)
        if not circle_id:
            error_list.append(f"Circle code not found: {row_dict.get('circle_code')}")
        # Validate that claim matches employee/circle
        if claim:
            if claim.employee_id != emp_id:
                error_list.append(
                    f"Employee email does not match for claim_unique_id {row_dict.get('claim_unique_id')}"
                )
            if emp_circle_id and circle_id and emp_circle_id != circle_id:
                error_list.append(
                    f"Circle code does not match for claim_unique_id {row_dict.get('claim_unique_id')}"
                )
        # Validate amount_disbursed
        amt = None
        try:
            amt = float(row_dict.get("amount_disbursed", 0))
            if amt <= 0:
                error_list.append("amount_disbursed must be positive")
        except Exception:
            error_list.append("amount_disbursed must be a number")
        # Over-disbursement check (only if amount is valid)
        if claim and amt is not None and amt > 0:
            total_amount = sum(
                exp.amount_of_expense
                for exp in reimbursement_db.query(ClaimExpense)
                .filter(ClaimExpense.claim_id == claim.id)
                .all()
            )
            prev_disbursed = sum(
                d.amount_disbursed or 0
                for d in reimbursement_db.query(Disbursement)
                .filter(Disbursement.claim_id == claim.id)
                .all()
            )
            if prev_disbursed + amt > total_amount:
                error_list.append(
                    f"Disbursing this amount would exceed the total claim amount ({total_amount}). Already disbursed: {prev_disbursed}."
                )
        # Duplicate in file
        if duplicate_claims[idx]:
            error_list.append("Duplicate claim_unique_id in uploaded file")
            status = "duplicate"
            duplicate_count += 1
        if error_list and not status:
            status = "error"
            error_count += 1
        elif not error_list:
            status = "ready"
            ready_count += 1
        row_dict["employee_id"] = emp_id
        row_dict["circle_id"] = circle_id
        row_dict["error"] = error_list
        row_dict["status"] = status
        row_dict["row_number"] = idx + 2
        logs.append(row_dict)
    total_rows = len(df)
    skipped_rows = total_rows - ready_count
    all_expected_columns = required_columns + optional_columns
    unmapped_columns = [
        key
        for key in all_expected_columns
        if key not in column_mapping
        or not column_mapping.get(key)
        or not str(column_mapping.get(key)).strip()
    ]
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
    return SuccessResponse(
        code=200,
        message="Preview generated.",
        data=response_data,
    )


async def import_bulk_disbursement(
    payload: BaseModel,
    reimbursement_db: Session,
    employee_db: Session,
    current_user: dict,
    employees_db: Session,
    projects_db: Session,
):
    preview_result = await preview_bulk_disbursement(
        payload=payload,
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user,
    )
    if preview_result.code != 200:
        return preview_result
    logs = preview_result.data["logs"]
    inserted_count = 0
    skipped_count = 0
    error_logs = []
    for row in logs:
        if row["status"] == "ready":
            try:
                claim = (
                    reimbursement_db.query(Claims)
                    .filter(Claims.claim_unique_id == row.get("claim_unique_id"))
                    .first()
                )
                amount_disbursed = float(row.get("amount_disbursed"))
                remarks = row.get("remarks")
                total_amount = sum(
                    exp.amount_of_expense
                    for exp in reimbursement_db.query(ClaimExpense)
                    .filter(ClaimExpense.claim_id == claim.id)
                    .all()
                )
                prev_disbursed = sum(
                    d.amount_disbursed or 0
                    for d in reimbursement_db.query(Disbursement)
                    .filter(Disbursement.claim_id == claim.id)
                    .all()
                )
                if prev_disbursed + amount_disbursed > total_amount:
                    row["error"].append(
                        f"Disbursing this amount would exceed the total claim amount ({total_amount}). Already disbursed: {prev_disbursed}."
                    )
                    skipped_count += 1
                    error_logs.append(row)
                    continue
                disb = Disbursement(
                    id=generate_random_digit_id(employee_db),
                    claim_id=claim.id,
                    employee_id=claim.employee_id,
                    amount_claimed=total_amount,
                    amount_disbursed=amount_disbursed,
                    remarks=remarks,
                    disbursed_by=current_user["employee_id"],
                    disbursed_at=datetime.utcnow(),
                    created_at=datetime.utcnow(),
                    updated_at=datetime.utcnow(),
                )
                reimbursement_db.add(disb)
                reimbursement_db.commit()
                inserted_count += 1
            except Exception as e:
                row["error"].append(str(e))
                skipped_count += 1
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
    return SuccessResponse(
        code=200,
        message="Bulk disbursement import completed.",
        data=summary,
        success=True,
    )
