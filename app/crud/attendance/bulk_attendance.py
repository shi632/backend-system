import os
import uuid
from datetime import datetime

import pandas as pd
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.models.model import Attendance, Employee
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import read_uploaded_file

# --- Bulk Attendance Upload Columns ---
def get_required_columns():
    return [
        "employee_code",
        "date",
        "checkin_time",
    ]

def get_optional_columns():
    return [
        "checkout_time",
        "checkin_latitude",
        "checkin_longitude",
        "checkout_latitude",
        "checkout_longitude",
        "status",
        "employee_remarks",
    ]

# --- Column Mapping Utility (like PO) ---
def get_column_mapping_obj(*, required_columns, optional_columns, file_columns):
    possible_names = {
        "employee_code": ["employee_code", "employee code", "emp code", "emp_code", "empid", "employeeid", "employee id"],
        "date": ["date", "attendance date", "att_date", "attendance_date"],
        "checkin_time": ["checkin_time", "checkin time", "in time", "intime", "check in", "check-in", "checkin"],
        "checkout_time": ["checkout_time", "checkout time", "out time", "outtime", "check out", "check-out", "checkout"],
        "checkin_latitude": ["checkin_latitude", "checkin latitude", "in latitude", "in_latitude", "checkin lat", "checkin_lat"],
        "checkin_longitude": ["checkin_longitude", "checkin longitude", "in longitude", "in_longitude", "checkin long", "checkin_long"],
        "checkout_latitude": ["checkout_latitude", "checkout latitude", "out latitude", "out_latitude", "checkout lat", "checkout_lat"],
        "checkout_longitude": ["checkout_longitude", "checkout longitude", "out longitude", "out_longitude", "checkout long", "checkout_long"],
        "status": ["status", "attendance status", "att_status"],
        "employee_remarks": ["employee_remarks", "employee remarks", "remarks", "remark", "comments", "comment"],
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

# --- File Validation and Preview ---
def validate_attendance_uploaded_file(*, file, current_user: dict):
    """
    Validate uploaded attendance bulk file: check file type, save temporarily, read columns, suggest mapping.
    Returns required columns, missing columns, and mapping suggestion.
    """
    if not (
        file.filename.endswith(".xlsx")
        or file.filename.endswith(".xls")
        or file.filename.endswith(".csv")
    ):
        return ErrorResponse(
            code=400,
            message="Invalid file type. Only .xlsx, .xls, .csv allowed.",
        )
    employee_id = current_user["employee_id"]
    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "..", "static", "temp_uploads", "attendance", str(employee_id)
    )
    os.makedirs(temp_upload_dir, exist_ok=True)
    file_ext = os.path.splitext(file.filename)[1]
    file_id = f"{uuid.uuid4().hex}{file_ext}"
    file_path = os.path.join(temp_upload_dir, file_id)
    contents = file.file.read() if hasattr(file, "file") else file.read()
    with open(file_path, "wb") as f:
        f.write(contents)
    df = read_uploaded_file(contents, file.filename)
    if isinstance(df, ErrorResponse):
        return df
    columns = [col for col in df.columns]
    if df.empty or len(columns) == 0:
        return ErrorResponse(code=400, message="File is empty or has no columns.")
    required_columns = [col.lower() for col in get_required_columns()]
    optional_columns = [col.lower() for col in get_optional_columns()]
    file_columns = [col.lower() for col in columns]
    # Build mapped_columns like PO
    mapped_columns = get_column_mapping_obj(
        required_columns=required_columns,
        optional_columns=optional_columns,
        file_columns=columns,
    )
    missing_columns = [col for col in required_columns if col not in file_columns]
    response_data = {
        "file_id": file_id,
        "required_columns": required_columns,
        "optional_columns": optional_columns,
        "missing_columns": missing_columns,
        "file_columns": columns,
        "mapped_columns": mapped_columns,
    }
    return SuccessResponse(
        code=200,
        message="File uploaded and stored successfully.",
        data=response_data,
    )

# --- Preview Bulk Attendance ---

# --- PO-style bulk attendance preview ---
def preview_bulk_attendance(*, payload: dict, db: Session, employee_db: Session, current_user: dict):
    """
    Preview what will be inserted/updated for bulk attendance upload, PO-style (accepts payload with file_id and mapped_columns).
    """
    employee_id = current_user["employee_id"]
    file_id = payload["file_id"]
    mapped_columns = payload.get("mapped_columns", {})
    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "..", "static", "temp_uploads", "attendance", str(employee_id)
    )
    file_path = os.path.join(temp_upload_dir, file_id)
    if not os.path.exists(file_path):
        return ErrorResponse(code=404, message="File not found.")
    df = pd.read_excel(file_path) if file_path.endswith(".xlsx") or file_path.endswith(".xls") else pd.read_csv(file_path)
    # Build row_dicts using mapped_columns
    row_dicts = []
    for idx, row in df.iterrows():
        row_dict = {}
        for key, mapped_col in mapped_columns.items():
            if mapped_col and mapped_col in row:
                row_dict[key] = row[mapped_col]
            else:
                row_dict[key] = None
        row_dict["_row_number"] = idx + 2
        row_dicts.append(row_dict)
    # Validate and build logs
    allowed_status = {"SUBMITTED", "P", "PRESENT", "A", "ABSENT", "L", "LEAVE", "IDLE", "H", "HOLIDAY", "WO", "WEEK OFF", "ABSENT_NA", "INCOMPLETE"}
    logs = []
    ready_count = 0
    error_count = 0
    for row in row_dicts:
        log = {"row": row["_row_number"]}
        emp_code = str(row.get("employee_code", "")).strip()
        date_str = str(row.get("date", "")).strip()
        checkin_time = str(row.get("checkin_time", "")).strip()
        status = row.get("status") if "status" in row else None
        errors = []
        if not emp_code or not date_str or not checkin_time:
            errors.append("Missing required fields")
        emp = employee_db.query(Employee).filter(Employee.employee_code == emp_code).first() if emp_code else None
        if not emp:
            errors.append(f"Employee code '{emp_code}' not found")
        # Validate and parse date (accepts YYYY-MM-DD or YYYY-MM-DD HH:MM:SS)
        parsed_date = None
        try:
            if len(date_str) > 10:
                parsed_date = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
            else:
                parsed_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except Exception:
            errors.append(f"Invalid date: {date_str}")
        # Validate and parse checkin_time (accepts HH:MM or HH:MM:SS)
        try:
            if len(checkin_time) > 5:
                datetime.strptime(checkin_time[:5], "%H:%M")
            else:
                datetime.strptime(checkin_time, "%H:%M")
        except Exception:
            errors.append(f"Invalid checkin_time: {checkin_time}")
        # Validate status as name, not code
        if status is not None and str(status).strip() != "":
            status_str = str(status).strip().upper()
            if status_str not in allowed_status:
                errors.append(
                    f"Invalid status: {status}. Allowed: Present, Absent, Leave, Idle, Holiday, Week Off, Absent_NA, Incomplete, P, A, L, H, WO, Submitted"
                )
        log["employee_id"] = emp.employee_id if emp else None
        log["employee_code"] = emp_code
        log["date"] = date_str
        log["checkin_time"] = checkin_time
        log["status"] = "ready" if not errors else "error"
        log["errors"] = errors if errors else None
        logs.append(log)
        if not errors:
            ready_count += 1
        else:
            error_count += 1
    total_rows = len(row_dicts)
    skipped_rows = total_rows - ready_count
    response_data = {
        "file_id": file_id,
        "total_rows": total_rows,
        "ready_to_insert": ready_count,
        "skipped_rows": skipped_rows,
        "error_rows": error_count,
        "logs": logs,
        "mapped_columns": mapped_columns,
        "unmapped_columns": [
            key
            for key in (get_required_columns() + get_optional_columns())
            if key not in mapped_columns or not mapped_columns.get(key)
        ],
    }
    return SuccessResponse(
        code=200,
        message="Preview generated.",
        data=response_data,
    )

# --- Import Bulk Attendance ---
def import_bulk_attendance(*, file_id, current_user: dict, db: Session, employee_db: Session):
    """
    Actually insert or update attendance records from the uploaded file.
    """
    employee_id = current_user["employee_id"]
    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "..", "static", "temp_uploads", "attendance", str(employee_id)
    )
    file_path = os.path.join(temp_upload_dir, file_id)
    if not os.path.exists(file_path):
        return ErrorResponse(code=404, message="File not found.")
    df = pd.read_excel(file_path) if file_path.endswith(".xlsx") or file_path.endswith(".xls") else pd.read_csv(file_path)
    required_columns = get_required_columns()
    file_columns = [col.lower() for col in df.columns]
    missing_columns = [col for col in required_columns if col not in file_columns]
    if missing_columns:
        return ErrorResponse(code=400, message=f"Missing columns: {missing_columns}")
    inserted = 0
    updated = 0
    errors = 0
    logs = []
    # Map status names to codes
    status_map = {
        "SUBMITTED": 0, "P": 1, "PRESENT": 1, "A": 2, "ABSENT": 2, "L": 3, "LEAVE": 3,
        "IDLE": 4, "H": 5, "HOLIDAY": 5, "WO": 6, "WEEK OFF": 6, "ABSENT_NA": 7, "INCOMPLETE": 8
    }
    for idx, row in df.iterrows():
        emp_code = str(row.get("employee_code", "")).strip()
        date_str = str(row.get("date", "")).strip()
        checkin_time = str(row.get("checkin_time", "")).strip()
        checkout_time = str(row.get("checkout_time", "")).strip() if "checkout_time" in row else None
        checkin_latitude = row.get("checkin_latitude") if "checkin_latitude" in row else None
        checkin_longitude = row.get("checkin_longitude") if "checkin_longitude" in row else None
        checkout_latitude = row.get("checkout_latitude") if "checkout_latitude" in row else None
        checkout_longitude = row.get("checkout_longitude") if "checkout_longitude" in row else None
        status = row.get("status") if "status" in row else None
        employee_remarks = row.get("employee_remarks") if "employee_remarks" in row else None
        # Convert NaN or empty string to None for employee_remarks
        if employee_remarks is not None:
            # Handle pandas NaN and empty string
            if pd.isna(employee_remarks) or str(employee_remarks).strip() == "":
                employee_remarks = None
        log = {"row": idx + 2, "employee_code": emp_code, "date": date_str}
        # Validate required fields
        if not emp_code or not date_str or not checkin_time:
            log["error"] = "Missing required fields"
            errors += 1
            logs.append(log)
            continue
        # Parse date
        try:
            if len(date_str) > 10:
                date_obj = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
            else:
                date_obj = datetime.strptime(date_str, "%Y-%m-%d").date()
        except Exception:
            log["error"] = f"Invalid date: {date_str}"
            errors += 1
            logs.append(log)
            continue
        # Parse checkin_time
        try:
            checkin_time_fmt = checkin_time[:5] if len(checkin_time) > 5 else checkin_time
            checkin_dt = datetime.strptime(f"{date_obj} {checkin_time_fmt}", "%Y-%m-%d %H:%M")
        except Exception:
            log["error"] = f"Invalid checkin_time: {checkin_time}"
            errors += 1
            logs.append(log)
            continue
        # Parse checkout_time
        checkout_dt = None
        if checkout_time:
            try:
                checkout_time_fmt = checkout_time[:5] if len(checkout_time) > 5 else checkout_time
                checkout_dt = datetime.strptime(f"{date_obj} {checkout_time_fmt}", "%Y-%m-%d %H:%M")
            except Exception:
                checkout_dt = None
        # Map status name to code if needed
        status_code = None
        if status is not None and str(status).strip() != "":
            status_str = str(status).strip().upper()
            status_code = status_map.get(status_str, None)
            if status_code is None:
                # Try to parse as int if user provided code
                try:
                    status_code = int(status)
                except Exception:
                    log["error"] = f"Invalid status: {status}"
                    errors += 1
                    logs.append(log)
                    continue
        # Fetch employee object using employee code
        emp = employee_db.query(Employee).filter(Employee.employee_code == emp_code).first()
        if not emp:
            log["error"] = f"Employee code '{emp_code}' not found"
            errors += 1
            logs.append(log)
            continue
        # Check if attendance already exists for employee/date
        existing = db.query(Attendance).filter(
            Attendance.employee_id == emp.employee_id,
            func.date(Attendance.checkin_time) == date_obj,
        ).first()
        if existing:
            # Update in-place with new data from Excel
            existing.checkin_time = checkin_dt
            existing.checkout_time = checkout_dt
            existing.checkin_latitude = checkin_latitude
            existing.checkin_longitude = checkin_longitude
            existing.checkout_latitude = checkout_latitude
            existing.checkout_longitude = checkout_longitude
            existing.status = status_code
            existing.employee_remarks = employee_remarks
            updated += 1
            log["action"] = "updated"
        else:
            # Insert new with generated id (use employee_db for GlobalID)
            from app.utils.utils import generate_random_digit_id
            new_att = Attendance(
                id=generate_random_digit_id(employee_db),
                employee_id=emp.employee_id,
                checkin_time=checkin_dt,
                checkout_time=checkout_dt,
                checkin_latitude=checkin_latitude,
                checkin_longitude=checkin_longitude,
                checkout_latitude=checkout_latitude,
                checkout_longitude=checkout_longitude,
                status=status_code,
                employee_remarks=employee_remarks,
            )
            db.add(new_att)
            inserted += 1
            log["action"] = "inserted"
        logs.append(log)
    db.commit()
    return SuccessResponse(
        code=200,
        message="Bulk attendance import completed.",
        data={
            "inserted": inserted,
            "updated": updated,
            "errors": errors,
            "logs": logs,
        },
    )
