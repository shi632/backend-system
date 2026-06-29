import os
import uuid

import pandas as pd
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.po.po import create_purchase_order
from app.models.model import Activity, Circle, Client, Project, PurchaseOrder, Type
from app.schemas.purchase_order import PurchaseOrderCreate
from app.utils.redis_utils import cache_get, cache_set
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    clean_dataframe_missing_values,
    clean_pandas_missing_values,
    format_pydantic_errors,
    normalize_string,
    parse_date_safe,
    read_uploaded_file,
)


def get_required_columns():
    # Use company_name, gst_number, project_name instead of client_id/project_id
    return [
        "po_number",
        "company_name",
        "gst_number",
        "project_name",
    ]


def get_optional_columns():
    return [
        "circle_code",
        "work_order_number",
        "field_order",
        "po_date",
        "quantity",
        "valid_from",
        "valid_to",
        "location",
        "type_name",
        "activity_name",
        "amount",
    ]


def get_column_mapping_obj(*, required_columns, optional_columns, file_columns):
    possible_names = {
        "po_number": ["po_number", "po number", "ponumber", "po no", "po"],
        "company_name": [
            "company_name",
            "company name",
            "client name",
            "client",
            "clientname",
            "company",
        ],
        "gst_number": ["gst_number", "gst number", "gst", "company gst", "client gst"],
        "project_name": ["project_name", "project name", "project", "projectname"],
        "circle_code": [
            "circle_code",
            "circle code",
            "circle",
            "circlecode",
            "circle_id",
            "circleid",
            "circle",
            "circle id",
            "circle name",
            "circlename",
            "circle name",
            "circle_name",
        ],
        "work_order_number": [
            "work_order_number",
            "work order number",
            "work order",
            "workordernumber",
            "wo number",
            "wo_number",
            "wonumber",
            "wo",
        ],
        "field_order": [
            "field_order",
            "field order",
            "fieldorder",
            "fo",
            "fo number",
            "fo_number",
        ],
        "po_date": ["po_date", "po date", "date", "podate"],
        "quantity": ["quantity", "qty", "po quantity"],
        "valid_from": ["valid_from", "valid from", "from_date", "from"],
        "valid_to": ["valid_to", "valid to", "to_date", "to"],
        "location": ["location", "site location", "address"],
        "type_name": [
            "type_name",
            "type name",
            "type",
            "typename",
            "typeid",
            "type id",
            "type_id",
        ],
        "activity_name": [
            "activity_name",
            "activity name",
            "activity",
            "activityname",
            "activity id",
            "activityid",
            "activity id",
            "activity_id",
        ],
        "amount": ["amount", "activity amount", "type amount"],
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


def get_client_and_project_ids(row_dict, db):
    def normalize_lookup(val: str) -> str:
        cleaned = "".join(
            ch if ch.isalnum() else " " for ch in normalize_string(str(val))
        )
        return normalize_string(cleaned).lower()

    def normalize_gst(val: str) -> str:
        cleaned = normalize_string(str(val))
        return "".join(ch for ch in cleaned if ch.isalnum()).lower()

    company_name = normalize_lookup(row_dict.get("company_name", ""))
    gst_number = normalize_gst(row_dict.get("gst_number", ""))
    if not company_name or not gst_number:
        return None, None

    clients = db.query(Client).filter(Client.is_active == 1).all()
    client = next(
        (
            c
            for c in clients
            if normalize_lookup(c.company_name) == company_name
            and normalize_gst(c.gst_number) == gst_number
        ),
        None,
    )

    client_id = client.id if client else None
    project_id = None
    if client_id:
        project_name = normalize_lookup(row_dict.get("project_name", ""))
        if project_name:
            projects = (
                db.query(Project)
                .filter(
                    Project.client_id == client_id,
                    Project.is_active == 1,
                )
                .all()
            )
            project = next(
                (
                    p
                    for p in projects
                    if normalize_string(str(p.name)).lower() == project_name
                ),
                None,
            )
            project_id = project.id if project else None
    return client_id, project_id


def get_circle_id(circle_code, db):
    if not circle_code:
        return None
    circle_code_clean = normalize_string(str(circle_code)).lower()
    circle = (
        db.query(Circle)
        .filter(
            func.lower(func.trim(Circle.code)) == circle_code_clean,
            Circle.is_active == 1,
        )
        .first()
    )
    return circle.id if circle else None


def get_type_id(type_name, db):
    if not type_name:
        return None
    type_name_clean = normalize_string(str(type_name)).lower()
    type_obj = (
        db.query(Type)
        .filter(
            func.lower(func.trim(Type.name)) == type_name_clean, Type.is_active == 1
        )
        .first()
    )
    return type_obj.id if type_obj else None


def get_activity_id(activity_name, db):
    if not activity_name:
        return None
    activity_name_clean = normalize_string(str(activity_name)).lower()
    activity_obj = (
        db.query(Activity)
        .filter(
            func.lower(func.trim(Activity.name)) == activity_name_clean,
            Activity.is_active == 1,
        )
        .first()
    )
    return activity_obj.id if activity_obj else None


def build_po_create_from_row(row_dict, db):
    types = []
    type_id = get_type_id(row_dict.get("type_name"), db)
    activity_id = get_activity_id(row_dict.get("activity_name"), db)
    if type_id and activity_id:
        types = [
            {
                "type_id": type_id,
                "activities": [
                    {
                        "activity_id": activity_id,
                        "amount": row_dict.get("amount"),
                    }
                ],
            }
        ]
    client_id, project_id = get_client_and_project_ids(row_dict, db)
    circle_id = get_circle_id(row_dict.get("circle_code"), db)

    # Convert quantity to int if possible
    quantity = row_dict.get("quantity")
    if quantity is not None and quantity != "":
        try:
            quantity = int(float(quantity))
        except Exception:
            quantity = quantity  # Let Pydantic handle the error

    # Parse date fields to ISO format
    po_date = parse_date_safe(row_dict.get("po_date"))
    valid_from = parse_date_safe(row_dict.get("valid_from"))
    valid_to = parse_date_safe(row_dict.get("valid_to"))

    return PurchaseOrderCreate(
        po_number=row_dict.get("po_number"),
        work_order_number=row_dict.get("work_order_number"),
        field_order=row_dict.get("field_order"),
        po_date=po_date,
        client_id=client_id,
        project_id=project_id,
        quantity=quantity,
        valid_from=valid_from,
        valid_to=valid_to,
        location=row_dict.get("location"),
        circle_id=circle_id,
        types=types if types else None,
    )


def build_po_create_from_group(rows, db):
    """
    This function expects a list of dicts (rows) that belong to the same PO group.
    It uses the first row as the base for PO-level fields, but aggregates type/activity/amount from all rows.
    If you pass only one row (as in import_bulk_po), it will only use that row's data.
    """
    base = rows[0]
    client_id, project_id = get_client_and_project_ids(base, db)
    # Try to get circle_code from any row if not present in base
    circle_code = base.get("circle_code")
    if not circle_code:
        for row in rows:
            if row.get("circle_code"):
                circle_code = row.get("circle_code")
                break
    circle_id = get_circle_id(circle_code, db) if circle_code else None

    # Build types/activities with IDs from all rows in the group
    type_map = {}
    for row in rows:
        type_id = (
            get_type_id(row.get("type_name"), db) if row.get("type_name") else None
        )
        activity_id = (
            get_activity_id(row.get("activity_name"), db)
            if row.get("activity_name")
            else None
        )
        if type_id and activity_id:
            if type_id not in type_map:
                type_map[type_id] = {"type_id": type_id, "activities": []}
            type_map[type_id]["activities"].append(
                {
                    "activity_id": activity_id,
                    "amount": row.get("amount"),
                }
            )
    types = list(type_map.values()) if type_map else None

    # Convert quantity to int if possible
    quantity = base.get("quantity")
    if quantity is not None and quantity != "":
        try:
            quantity = int(float(quantity))
        except Exception:
            quantity = quantity  # Let Pydantic handle the error

    # Parse date fields to ISO format
    po_date = parse_date_safe(base.get("po_date"))
    valid_from = parse_date_safe(base.get("valid_from"))
    valid_to = parse_date_safe(base.get("valid_to"))

    return PurchaseOrderCreate(
        po_number=base.get("po_number"),
        work_order_number=base.get("work_order_number"),
        field_order=base.get("field_order"),
        po_date=po_date if po_date else None,
        client_id=client_id,
        project_id=project_id,
        quantity=quantity if quantity else None,
        valid_from=valid_from if valid_from else None,
        valid_to=valid_to if valid_to else None,
        location=base.get("location") if base.get("location") else None,
        circle_id=circle_id if circle_id is not None else None,
        types=types,
    )


async def validate_po_uploaded_file(*, file, current_user: dict):
    """
    Validate uploaded PO bulk file: check file type, save temporarily, read columns, suggest mapping.
    Returns required columns, missing columns, and mapping suggestion.
    """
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
        base_dir, "..", "static", "temp_uploads", "po", str(employee_id)
    )
    os.makedirs(temp_upload_dir, exist_ok=True)
    file_ext = os.path.splitext(file.filename)[1]
    file_id = f"{uuid.uuid4().hex}{file_ext}"
    file_path = os.path.join(temp_upload_dir, file_id)
    contents = await file.read()
    with open(file_path, "wb") as f:
        f.write(contents)
    # try:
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
    # except Exception:
    #     os.remove(file_path)
    #     return ErrorResponse(
    #         code=400,
    #         message="Something went wrong.",
    #     )
    required_columns = [col.lower() for col in get_required_columns()]
    optional_columns = [col.lower() for col in get_optional_columns()]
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


async def preview_bulk_po(
    *, payload: dict, db: Session, employee_db: Session, current_user: dict
):
    employee_id = current_user["employee_id"]
    file_id = payload.file_id
    column_mapping = payload.mapped_columns
    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "static", "temp_uploads", "po", str(employee_id)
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

    required_columns = [col.lower() for col in get_required_columns()]
    [col.lower() for col in get_optional_columns()]
    file_columns = [col.lower() for col in df.columns]
    missing_mappings = [col for col in required_columns if not column_mapping.get(col)]
    if missing_mappings:
        return ErrorResponse(
            code=400,
            message=f"Missing mapping for required columns: {', '.join(missing_mappings)}",
        )
    invalid_mappings = [
        v for v in column_mapping.values() if v and v.lower() not in file_columns
    ]
    if invalid_mappings:
        return ErrorResponse(
            code=400,
            message=f"Mapped columns not found in file: {', '.join(invalid_mappings)}",
        )
    # Build row_dicts
    row_dicts = []
    for idx, row in df.iterrows():
        row_dict = {}
        for key, mapped_col in column_mapping.items():
            if mapped_col:
                # Use .get for dict, but for pandas Series use direct access
                row_dict[key] = row[mapped_col] if mapped_col in row else None
            else:
                row_dict[key] = None
        row_dict = clean_pandas_missing_values(row_dict)
        row_dict["_row_number"] = idx + 2
        row_dicts.append(row_dict)
    # Group by unique PO (po_number, company_name, gst_number, project_name)
    from collections import defaultdict

    group_map = defaultdict(list)

    for row in row_dicts:
        key = (
            str(row.get("po_number", "")).strip().lower(),
            str(row.get("company_name", "")).strip().lower(),
            str(row.get("gst_number", "")).strip().lower(),
            str(row.get("project_name", "")).strip().lower(),
        )
        group_map[key].append(row)
    logs = []
    ready_count = 0
    error_count = 0
    duplicate_count = 0

    # --- Add DB duplicate PO number check ---
    existing_po_numbers = set(
        po.po_number.lower() for po in db.query(PurchaseOrder).all()
    )

    for group_key, rows in group_map.items():
        errors = []
        # Validate required fields, client/project, circle_code, type/activity for all rows
        for row in rows:
            for req in required_columns:
                if pd.isna(row.get(req, None)) or str(row.get(req)).strip() == "":
                    errors.append(
                        f"Row {row['_row_number']}: Missing required field: {req}"
                    )
            # Validate client and project existence and get their IDs for each row
            client_id, project_id = get_client_and_project_ids(row, db)
            if not client_id:
                errors.append(
                    f"Row {row['_row_number']}: Invalid company_name or gst_number"
                )
            if not project_id:
                errors.append(
                    f"Row {row['_row_number']}: Invalid project_name for given client"
                )
            # Validate circle_code if present and get its ID for each row
            if row.get("circle_code"):
                circle_id = get_circle_id(row.get("circle_code"), db)
                if not circle_id:
                    errors.append(f"Row {row['_row_number']}: Invalid circle_code")
            # Validate type_name/activity_name/amount: all three must be present together if any one is present
            type_present = bool(row.get("type_name"))
            activity_present = bool(row.get("activity_name"))
            amount_present = (
                row.get("amount") is not None and str(row.get("amount")).strip() != ""
            )
            if type_present or activity_present or amount_present:
                if not (type_present and activity_present and amount_present):
                    errors.append(
                        f"Row {row['_row_number']}: type_name, activity_name, and amount must all be present together if any one is present"
                    )
            # Validate type_name/activity_name if present and get their IDs for each row
            if type_present and not get_type_id(row.get("type_name"), db):
                errors.append(f"Row {row['_row_number']}: Invalid type_name")
            if activity_present and not get_activity_id(row.get("activity_name"), db):
                errors.append(f"Row {row['_row_number']}: Invalid activity_name")
        # Check for duplicate PO number in DB (still use first row's po_number for group)
        po_number_val = (
            str(rows[0].get("po_number", "")).strip().lower() if rows else ""
        )
        if po_number_val in existing_po_numbers:
            errors.append(
                f"PO number '{rows[0].get('po_number', '')}' already exists in the database."
            )
        # Try to build PurchaseOrderCreate with IDs (not names)
        po_obj = None
        if not errors:
            try:
                po_obj = build_po_create_from_group(rows, db)
            except ValidationError as ve:
                errors.extend(format_pydantic_errors(ve.errors()))
        status = "ready" if not errors else "error"

        if status == "ready":
            ready_count += 1
        else:
            error_count += 1
        # --- Fix: Add all optional fields to log dict for import ---
        # Use the first row in the group for optional fields (since import_bulk_po expects these in log)
        first_row = rows[0] if rows else {}
        # --- Standardize log creation using required/optional columns ---
        log_entry = {
            "row_numbers": [r["_row_number"] for r in rows],
            "error": errors,
            "status": status,
            "preview_types": po_obj.types if status == "ready" else None,
            "group_rows": rows,
        }
        # Always use the first row for values, but use column names, not indexes
        for col in get_required_columns() + get_optional_columns():
            log_entry[col] = first_row.get(col)
        logs.append(log_entry)
    total_rows = len(group_map)
    skipped_rows = total_rows - ready_count
    response_data = {
        "file_id": payload.file_id,
        "total_rows": total_rows,
        "ready_to_insert": ready_count,
        "skipped_rows": skipped_rows,
        "error_rows": error_count,
        "duplicate_rows": duplicate_count,
        "logs": logs,
        "mapped_columns": column_mapping,
        "unmapped_columns": [
            key
            for key in (get_required_columns() + get_optional_columns())
            if key not in column_mapping or not column_mapping.get(key)
        ],
    }
    cache_key = f"po_bulk_preview:{payload.file_id}:{current_user['employee_id']}"
    try:
        await cache_set(cache_key, {"data": response_data}, ttl=300)
    except Exception as e:
        print(f"Error caching data: {e}")
    return SuccessResponse(
        code=200,
        message="Preview generated.",
        data=response_data,
    )


async def import_bulk_po(
    payload: dict, db: Session, employee_db: Session, current_user: dict
):
    employee_id = current_user["employee_id"]
    file_id = payload.file_id
    cache_key = f"po_bulk_preview:{file_id}:{employee_id}"
    cached_data = await cache_get(cache_key)
    if cached_data:
        logs = cached_data["data"]["logs"]
    else:
        preview_result = await preview_bulk_po(
            payload=payload, db=db, employee_db=employee_db, current_user=current_user
        )
        if preview_result.code != 200:
            return preview_result
        logs = preview_result.data["logs"]
    inserted_count = 0
    skipped_count = 0
    error_logs = []
    for log in logs:
        if log["status"] == "ready":
            try:
                group_rows = log.get("group_rows")
                if group_rows:
                    po_payload = build_po_create_from_group(group_rows, db)
                else:
                    po_payload = build_po_create_from_group(
                        [
                            {
                                "po_number": log["po_number"],
                                "company_name": log["company_name"],
                                "gst_number": log["gst_number"],
                                "project_name": log["project_name"],
                                "circle_code": log.get("circle_code"),
                                "po_date": log.get("po_date"),
                                "quantity": log.get("quantity"),
                                "valid_from": log.get("valid_from"),
                                "valid_to": log.get("valid_to"),
                                "location": log.get("location"),
                                "type_name": log.get("type_name"),
                                "activity_name": log.get("activity_name"),
                                "amount": log.get("amount"),
                            }
                        ],
                        db,
                    )
                result = create_purchase_order(
                    payload=po_payload,
                    db=db,
                    employee_db=employee_db,
                    current_user=current_user,
                )
                if result.code == 201:
                    inserted_count += 1
                else:
                    skipped_count += 1
                    log.setdefault("errors", []).append(result.message)
                    error_logs.append(log)
            except ValidationError as ve:
                log.setdefault("errors", []).extend(format_pydantic_errors(ve.errors()))
                error_logs.append(log)
        else:
            skipped_count += 1
            error_logs.append(log)
    # Remove temp file only if at least one row was inserted
    if inserted_count > 0:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        temp_upload_dir = os.path.join(
            base_dir, "..", "static", "temp_uploads", "po", str(employee_id)
        )
        file_path = os.path.join(temp_upload_dir, file_id)
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception as e:
                print(f"Error removing temp file: {e}")
    summary = {
        "total_rows": len(logs),
        "inserted_count": inserted_count,
        "skipped_count": skipped_count,
        "error_logs": error_logs,
    }
    return SuccessResponse(
        code=200,
        message="Bulk import completed.",
        data=summary,
        success=True,
    )
