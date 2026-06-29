"""
Bulk WCC Update Operations
Handles CSV/Excel upload for bulk updating WCC records
"""
import os
import uuid
from typing import Dict, List, Optional

import pandas as pd
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.wcc.bulk_helpers import (
    fetch_assignments_by_bundle,
    fetch_reference_data,
    fetch_work_site_data,
)
from app.crud.wcc.bulk_validators import validate_row
from app.crud.wcc.constants import WCCEventAction, WCC_STATUS_LABELS
from app.models.model import WCCEvent
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    clean_dataframe_missing_values,
    clean_pandas_missing_values,
    generate_random_digit_id,
    read_uploaded_file,
)


def get_required_columns():
    """Required columns for WCC bulk update"""
    return [
        "wcc_bundle_id",
        "po_number",
        "site_id",
        "type",
        "activity",
        "wcc_status",
    ]


def get_optional_columns():
    """Optional columns for WCC bulk update"""
    return [
        "wcc_sign_completion_date",
        "wcc_recive_date",
        "wcc_no",
        "wcc_recieving_amt",
        "remarks",
    ]


def get_column_mapping_obj(*, required_columns, optional_columns, file_columns):
    """
    Suggest possible mappings for each required/optional column based on file columns.
    """
    possible_names = {
        "wcc_bundle_id": ["wcc_bundle_id", "bundle_id", "bundle id", "wcc bundle id"],
        "po_number": ["po_number", "po number", "po", "po_no", "purchase order"],
        "site_id": ["site_id", "site id", "site", "siteid"],
        "type": ["type", "type_name", "type name", "typename"],
        "activity": ["activity", "activity_name", "activity name", "activityname"],
        "wcc_status": ["wcc_status", "wcc status", "status", "wccstatus"],
        "wcc_sign_completion_date": [
            "wcc_sign_completion_date",
            "wcc sign completion date",
            "sign completion date",
            "completion date",
        ],
        "wcc_recive_date": ["wcc_recive_date", "wcc recive date", "recive date", "receive date"],
        "wcc_no": ["wcc_no", "wcc no", "wcc number", "wcc_number", "wcc_no."],
        "wcc_recieving_amt": [
            "wcc_recieving_amt",
            "wcc recieving amt",
            "recieving amount",
            "receiving amount",
        ],
        "remarks": ["remarks", "remark", "notes", "comments"],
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
    """Returns all columns (required + optional) for WCC bulk update."""
    required_columns = get_required_columns()
    optional_columns = get_optional_columns()
    all_columns = required_columns + optional_columns
    
    # Get valid WCC status values from WCC_STATUS_LABELS
    valid_wcc_statuses = list(WCC_STATUS_LABELS.values())
    
    return SuccessResponse(
        code=200,
        message="Bulk upload columns fetched successfully.",
        data={
            "all_columns": all_columns,
            "required_columns": required_columns,
            "optional_columns": optional_columns,
            "valid_wcc_statuses": valid_wcc_statuses,
        },
        success=True,
    )


async def validate_wcc_uploaded_file(*, file, current_user: dict):
    """
    Step 1: Validate uploaded file, store temporarily, and return columns for mapping.
    
    Args:
        file: Uploaded file (Excel or CSV)
        current_user: Current user data
        
    Returns:
        SuccessResponse with file_id and column mappings
    """
    # Only accept Excel and CSV files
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
        base_dir, "..", "..", "static", "temp_uploads", "wcc", str(employee_id)
    )
    os.makedirs(temp_upload_dir, exist_ok=True)

    # Generate unique filename
    file_ext = os.path.splitext(file.filename)[1]
    file_id = f"{uuid.uuid4().hex}{file_ext}"
    file_path = os.path.join(temp_upload_dir, file_id)

    # Save file
    contents = await file.read()
    with open(file_path, "wb") as f:
        f.write(contents)

    # Read columns
    try:
        df = read_uploaded_file(contents, file.filename)
        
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
            message="Failed to read uploaded file.",
        )

    required_columns = [col.lower() for col in get_required_columns()]
    optional_columns = [col.lower() for col in get_optional_columns()]
    
    # Suggest mappings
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


async def preview_bulk_wcc_updates(
    *, payload: dict, attendance_db: Session, projects_db: Session, current_user: dict
):
    """
    Step 2: Preview bulk WCC updates - validate rows and show preview.
    
    Args:
        payload: WCCBulkPreview with file_id and mapped_columns
        attendance_db: Attendance database session
        projects_db: Projects database session
        current_user: Current user data
        
    Returns:
        SuccessResponse with preview data and validation logs
    """
    employee_id = current_user["employee_id"]
    file_id = payload.file_id
    column_mapping = payload.mapped_columns

    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "..", "static", "temp_uploads", "wcc", str(employee_id)
    )
    file_path = os.path.join(temp_upload_dir, file_id)
    
    if not os.path.exists(file_path):
        return ErrorResponse(code=404, message="File not found. Invalid file_id.")

    # Read file
    try:
        with open(file_path, "rb") as f:
            contents = f.read()
        df = read_uploaded_file(contents, file_id)
        
        if isinstance(df, ErrorResponse):
            return df
        
        df = clean_dataframe_missing_values(df)
    except Exception:
        return ErrorResponse(code=500, message="Failed to read file.")

    required_columns = [col.lower() for col in get_required_columns()]
    file_columns = [col.lower() for col in df.columns]

    # Validate all required columns are mapped
    missing_mappings = [col for col in required_columns if not column_mapping.get(col)]
    if missing_mappings:
        return ErrorResponse(
            code=400,
            message=f"Missing mapping for required columns: {', '.join(missing_mappings)}",
        )

    # Validate mapped values exist in file columns
    invalid_mappings = [
        v for v in column_mapping.values() if v and v.lower() not in file_columns
    ]
    if invalid_mappings:
        return ErrorResponse(
            code=400,
            message=f"Mapped columns not found in file: {', '.join(invalid_mappings)}",
        )

    # Extract unique values from file
    po_numbers = df[column_mapping.get("po_number")].dropna().unique().tolist()
    site_ids = df[column_mapping.get("site_id")].dropna().unique().tolist()
    type_names = df[column_mapping.get("type")].dropna().unique().tolist()
    activity_names = df[column_mapping.get("activity")].dropna().unique().tolist()
    bundle_ids = df[column_mapping.get("wcc_bundle_id")].dropna().unique().tolist()

    # Fetch all reference data using helpers
    po_map, site_map, type_map, activity_map = fetch_reference_data(
        projects_db, po_numbers, site_ids, type_names, activity_names
    )

    work_site_map, work_site_ids, wsa_map = fetch_work_site_data(
        attendance_db,
        list(po_map.values()),
        list(site_map.values()),
    )

    assignment_map, _ = fetch_assignments_by_bundle(
        attendance_db, work_site_ids, bundle_ids
    )

    # Process rows using validator
    logs = []
    ready_count = 0
    error_count = 0

    for idx, row in df.iterrows():
        # Build row_dict with mappings
        row_dict = {}
        for key, mapped_col in column_mapping.items():
            row_dict[key] = row.get(mapped_col, None) if mapped_col else None
        row_dict = clean_pandas_missing_values(row_dict)

        # Validate row
        is_valid, error_list, validated_data = validate_row(
            row_dict,
            required_columns,
            po_map,
            site_map,
            type_map,
            activity_map,
            work_site_map,
            wsa_map,
            assignment_map,
        )

        # Determine status
        if is_valid:
            status = "ready"
            ready_count += 1
        else:
            status = "error"
            error_count += 1

        logs.append({
            "row": idx + 1,
            "bundle_id": validated_data.get("bundle_id"),
            "po_number": validated_data.get("po_number"),
            "site_id": validated_data.get("site_id"),
            "type": validated_data.get("type_name"),
            "activity": validated_data.get("activity_name"),
            "wcc_status": WCC_STATUS_LABELS.get(validated_data.get("wcc_status"), "UNKNOWN"),
            "wcc_sign_completion_date": str(validated_data.get("wcc_sign_date")) if validated_data.get("wcc_sign_date") else None,
            "wcc_recive_date": str(validated_data.get("wcc_recive_date")) if validated_data.get("wcc_recive_date") else None,
            "wcc_no": validated_data.get("wcc_no"),
            "wcc_recieving_amt": validated_data.get("wcc_recieving_amt"),
            "remarks": validated_data.get("remarks"),
            "status": status,
            "errors": error_list,
        })

    return SuccessResponse(
        code=200,
        message="Preview generated successfully.",
        data={
            "total_rows": len(df),
            "ready_count": ready_count,
            "error_count": error_count,
            "logs": logs,
        },
        success=True,
    )


async def import_bulk_wcc_updates(
    *, 
    payload: dict, 
    attendance_db: Session, 
    employees_db: Session,
    projects_db: Session, 
    current_user: dict
):
    """
    Step 3: Import bulk WCC updates into database.
    
    Args:
        payload: WCCBulkImport with file_id and mapped_columns
        attendance_db: Attendance database session
        employees_db: Employees database session
        projects_db: Projects database session
        current_user: Current user data
        
    Returns:
        SuccessResponse with import results
    """
    employee_id = current_user["employee_id"]
    user_role = current_user.get("role", "").upper()
    file_id = payload.file_id
    column_mapping = payload.mapped_columns

    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "..", "static", "temp_uploads", "wcc", str(employee_id)
    )
    file_path = os.path.join(temp_upload_dir, file_id)
    
    if not os.path.exists(file_path):
        return ErrorResponse(code=404, message="File not found. Invalid file_id.")

    # Read file
    try:
        with open(file_path, "rb") as f:
            contents = f.read()
        df = read_uploaded_file(contents, file_id)
        
        if isinstance(df, ErrorResponse):
            return df
        
        df = clean_dataframe_missing_values(df)
    except Exception:
        return ErrorResponse(code=500, message="Failed to read file.")

    # Extract unique values from file
    po_numbers = df[column_mapping.get("po_number")].dropna().unique().tolist()
    site_ids = df[column_mapping.get("site_id")].dropna().unique().tolist()
    type_names = df[column_mapping.get("type")].dropna().unique().tolist()
    activity_names = df[column_mapping.get("activity")].dropna().unique().tolist()
    bundle_ids = df[column_mapping.get("wcc_bundle_id")].dropna().unique().tolist()

    # Fetch all reference data using helpers
    po_map, site_map, type_map, activity_map = fetch_reference_data(
        projects_db, po_numbers, site_ids, type_names, activity_names
    )

    work_site_map, work_site_ids, wsa_map = fetch_work_site_data(
        attendance_db,
        list(po_map.values()),
        list(site_map.values()),
    )

    assignment_map, wcc_submission_map = fetch_assignments_by_bundle(
        attendance_db, work_site_ids, bundle_ids
    )

    # Process and update rows
    success_count = 0
    error_count = 0
    errors = []

    for idx, row in df.iterrows():
        try:
            # Build row_dict
            row_dict = {}
            for key, mapped_col in column_mapping.items():
                row_dict[key] = row.get(mapped_col, None) if mapped_col else None
            row_dict = clean_pandas_missing_values(row_dict)

            # Validate row
            is_valid, error_list, validated_data = validate_row(
                row_dict,
                [col.lower() for col in get_required_columns()],
                po_map,
                site_map,
                type_map,
                activity_map,
                work_site_map,
                wsa_map,
                assignment_map,
            )

            if not is_valid:
                error_count += 1
                errors.append(f"Row {idx + 1}: {', '.join(error_list)}")
                continue

            # Get validated data
            work_site_id = validated_data.get("work_site_id")
            wsa_id = validated_data.get("wsa_id")
            bundle_id = validated_data.get("bundle_id")
            wcc_status = validated_data.get("wcc_status")

            key = (work_site_id, wsa_id, bundle_id)
            assignment = validated_data.get("assignment")
            wcc_submission = wcc_submission_map.get(key)

            if not assignment or not wcc_submission:
                error_count += 1
                errors.append(f"Row {idx + 1}: WCC submission not found")
                continue

            # Track old status for event
            from_status = wcc_submission.wcc_status

            # Update WCC submission with optional fields
            if validated_data.get("wcc_sign_date"):
                wcc_submission.wcc_sign_completion_dt = validated_data.get("wcc_sign_date")
            if validated_data.get("wcc_recive_date"):
                wcc_submission.wcc_recieve_date = validated_data.get("wcc_recive_date")
            if validated_data.get("wcc_no"):
                wcc_submission.wcc_no = validated_data.get("wcc_no")
            if validated_data.get("wcc_recieving_amt") is not None:
                wcc_submission.wcc_recieving_amt = validated_data.get("wcc_recieving_amt")
            if validated_data.get("remarks"):
                wcc_submission.remarks = validated_data.get("remarks")
            
            wcc_submission.wcc_status = wcc_status
            wcc_submission.updated_at = func.now()

            # Update assignment status
            assignment.wcc_status = wcc_status
            assignment.updated_at = func.now()

            # Create event log
            wcc_event = WCCEvent(
                id=generate_random_digit_id(employees_db),
                wcc_submission_id=wcc_submission.id,
                action=WCCEventAction.UPDATED,
                from_status=from_status,
                to_status=wcc_status,
                actor_id=employee_id,
                actor_role=user_role,
                comment=f"Bulk update: WCC status changed from {WCC_STATUS_LABELS.get(from_status, 'UNKNOWN')} to {WCC_STATUS_LABELS.get(wcc_status, 'UNKNOWN')}",
            )
            attendance_db.add(wcc_event)

            success_count += 1

        except Exception as e:
            error_count += 1
            errors.append(f"Row {idx + 1}: {str(e)}")

    # Commit all changes
    try:
        attendance_db.commit()
    except Exception as e:
        attendance_db.rollback()
        return ErrorResponse(
            code=500,
            message=f"Failed to commit changes: {str(e)}",
        )

    # Clean up temp file
    try:
        os.remove(file_path)
    except Exception:
        pass  # Ignore cleanup errors

    return SuccessResponse(
        code=200,
        message=f"Bulk import completed: {success_count} records updated, {error_count} errors",
        data={
            "success_count": success_count,
            "error_count": error_count,
            "errors": errors[:100],  # Limit error list
        },
        success=True,
    )
