import os
import uuid

import pandas as pd
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.crud.sites import create_site
from app.models.model import Circle, Project, ProjectCircle, Site
from app.schemas.sites import SiteCreate
from app.utils.redis_utils import cache_get, cache_set
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    clean_dataframe_missing_values,
    clean_pandas_missing_values,
    format_pydantic_errors,
    read_uploaded_file,
)


def get_required_columns():
    required_columns = [
        "site_id",
        "site_name",
        "address",
        "circle_code",
        "project_name",
    ]
    return required_columns


def get_optional_columns():
    # Optional columns
    optional_columns = ["latitude", "longitude"]
    return optional_columns


def get_column_mapping_obj(*, required_columns, optional_columns, file_columns):
    """
    Suggest possible mappings for each required/optional column based on file columns.
    Normalize spaces for matching. If a possible column name is found in file_columns, map it; otherwise, set to "".
    """
    possible_names = {
        "site_id": ["site_id", "site id", "site", "sites", "siteId"],
        "site_name": ["site_name", "site name", "siteName", "name"],
        "address": [
            "address",
            "site_address",
            "site address",
            "siteAddress",
            "location",
        ],
        "circle_code": [
            "circle_code",
            "circle code",
            "circleCode",
            "circle",
            "circleid",
            "circle id",
        ],
        "project_name": [
            "project_name",
            "project name",
            "projectName",
            "project",
            "projectid",
            "project id",
        ],
        "latitude": ["latitude", "lat"],
        "longitude": ["longitude", "long", "lng"],
    }

    def normalize(s):
        # Lowercase, strip, and collapse multiple spaces to single space
        return " ".join(str(s).strip().lower().split())

    # Normalize file columns for matching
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


# Get all columns for bulk upload
# It will be used to download the file template
def get_bulk_upload_columns():
    """
    Returns all columns (required + optional) for site bulk upload.
    """
    required_columns = get_required_columns()
    optional_columns = get_optional_columns()
    all_columns = required_columns + optional_columns
    return SuccessResponse(
        code=200,
        message="Bulk upload columns fetched successfully.",
        data={
            "all_columns": all_columns,
        },
        success=True,
    )


# Validate uploaded file for bulk site upload
# Step 1: Check file type, save temporarily, read columns, suggest mapping
# Step 2: Return required columns, missing columns, mapping suggestion


async def validate_site_uploaded_file(*, file, current_user: dict):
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
        base_dir, "..", "static", "temp_uploads", "sites", str(employee_id)
    )
    os.makedirs(temp_upload_dir, exist_ok=True)

    # Generate a unique filename
    file_ext = os.path.splitext(file.filename)[1]
    file_id = f"{uuid.uuid4().hex}{file_ext}"
    file_path = os.path.join(temp_upload_dir, file_id)

    # Save file to temp location
    contents = await file.read()
    with open(file_path, "wb") as f:
        f.write(contents)

    # Read columns from file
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

    required_columns = [col.lower() for col in get_required_columns()]
    optional_columns = [col.lower() for col in get_optional_columns()]
    # Use improved mapping suggestion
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


def build_site_create_from_row(row_dict, circle_map, project_map):
    """
    Build SiteCreate Pydantic model from a row dict for bulk preview/import.
    """
    return SiteCreate(
        site_id=row_dict.get("site_id"),
        name=row_dict.get("site_name"),
        address=row_dict.get("address"),
        latitude=row_dict.get("latitude"),
        longitude=row_dict.get("longitude"),
        circle_id=circle_map.get(str(row_dict.get("circle_code", "")).strip()),
        project_id=project_map.get(str(row_dict.get("project_name", "")).strip()),
    )


async def preview_bulk_sites(*, payload: dict, project_db: Session, current_user: dict):
    """
    Preview bulk site upload: validate rows, check duplicates, and return logs.
    """
    employee_id = current_user["employee_id"]
    file_id = payload.file_id
    column_mapping = payload.mapped_columns

    base_dir = os.path.dirname(os.path.abspath(__file__))
    temp_upload_dir = os.path.join(
        base_dir, "..", "static", "temp_uploads", "sites", str(employee_id)
    )
    file_path = os.path.join(temp_upload_dir, file_id)
    if not os.path.exists(file_path):
        return ErrorResponse(code=404, message="File not found. Invalid file_id.")

    # Read file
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

    # Check for duplicates in file using mapped columns
    duplicate_subset = [
        column_mapping.get("site_id"),
        column_mapping.get("circle_code"),
    ]
    file_duplicates = df.duplicated(subset=duplicate_subset, keep=False)

    # Get unique circle codes and project names using mapped columns
    circle_code_col = column_mapping.get("circle_code")
    project_name_col = column_mapping.get("project_name")
    column_mapping.get("site_id")

    circle_codes = df[circle_code_col].dropna().unique().tolist()
    project_names = df[project_name_col].dropna().unique().tolist()

    # Reference data
    circles = project_db.query(Circle).filter(Circle.code.in_(circle_codes)).all()
    circle_map = {c.code: c.id for c in circles}
    projects = project_db.query(Project).filter(Project.name.in_(project_names)).all()
    project_map = {p.name: p.id for p in projects}
    project_ids = [p.id for p in projects]
    circle_ids = [c.id for c in circles]
    project_circle_pairs = (
        project_db.query(ProjectCircle.project_id, ProjectCircle.circle_id)
        .filter(
            ProjectCircle.project_id.in_(project_ids),
            ProjectCircle.circle_id.in_(circle_ids),
            ProjectCircle.is_active == 1,
        )
        .all()
    )
    project_circle_set = set(
        (pc.project_id, pc.circle_id) for pc in project_circle_pairs
    )

    # Existing sites in DB for the given circle_code
    existing_sites = (
        project_db.query(Site.site_id, Site.circle_id)
        .join(Circle, Site.circle_id == Circle.id)
        .filter(Circle.code.in_(circle_codes), Site.is_active == 1)
        .all()
    )
    existing_site_set = set((str(s.site_id), s.circle_id) for s in existing_sites)

    logs = []
    ready_count = 0
    error_count = 0
    duplicate_count = 0

    for idx, row in df.iterrows():
        # Build row_dict with keys from column_mapping (required + optional columns)
        row_dict = {}
        for key, mapped_col in column_mapping.items():
            row_dict[key] = row.get(mapped_col, None) if mapped_col else None
        row_dict = clean_pandas_missing_values(row_dict)
        error_list = []
        status = ""

        # Check required fields using mapped columns
        for req in required_columns:
            if pd.isna(row_dict.get(req, None)) or str(row_dict.get(req)).strip() == "":
                error_list.append(f"Missing required field: {req}")

        # Validate circle_code
        circle_code_val = str(row_dict.get("circle_code", "")).strip()
        circle_id = circle_map.get(circle_code_val)
        if not circle_id:
            error_list.append("Invalid circle_code")

        # Validate project_name
        project_name_val = str(row_dict.get("project_name", "")).strip()
        project_id = project_map.get(project_name_val)
        if not project_id:
            error_list.append("Invalid project_name")

        # Check duplicate in file
        site_id_val = str(row_dict.get("site_id", ""))
        if file_duplicates[idx]:
            error_list.append("Duplicate row in uploaded file")
            status = "duplicate"
            duplicate_count += 1

        # Check duplicate in DB
        if circle_id and (site_id_val, circle_id) in existing_site_set:
            error_list.append(
                f"Site ID '{site_id_val}' already exists in the database with circle_code '{circle_code_val}'"
            )
            status = "duplicate"
            duplicate_count += 1

        # Validate project-circle relationship
        if circle_id and project_id:
            if (project_id, circle_id) not in project_circle_set:
                error_list.append(
                    f"Project '{project_name_val}' is not associated with Circle '{circle_code_val}'."
                )

        # Pydantic model validation (add errors to error_list)
        try:
            build_site_create_from_row(row_dict, circle_map, project_map)
        except ValidationError as ve:
            error_list.extend(format_pydantic_errors(ve.errors()))

        # Set status
        if error_list and not status:
            status = "error"
            error_count += 1
        elif not error_list:
            status = "ready"
            ready_count += 1

        # Add error info and row number to row data
        row_dict["error"] = error_list
        row_dict["status"] = status
        row_dict["row_number"] = idx + 2  # +2 for header and 0-index

        logs.append(row_dict)

    all_expected_columns = get_required_columns() + get_optional_columns()
    unmapped_columns = [
        key
        for key in all_expected_columns
        if key not in column_mapping
        or not column_mapping.get(key)
        or not str(column_mapping.get(key)).strip()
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

    cache_key = f"site_bulk_preview:{file_id}:{employee_id}"
    try:
        await cache_set(cache_key, {"data": response_data}, ttl=300)
    except Exception as e:
        print(f"Error caching data: {e}")

    return SuccessResponse(
        code=200,
        message="Preview generated.",
        data=response_data,
    )


async def import_bulk_sites(
    payload: dict, project_db: Session, employees_db: Session, current_user: dict
):
    # Load file and mapping as in preview
    # Validate rows again (optional, for safety)
    # Insert only rows with status == "ready"
    # Return summary and error logs for skipped rows
    employee_id = current_user["employee_id"]
    file_id = payload.file_id

    # Try to get logs from Redis cache
    cache_key = f"site_bulk_preview:{file_id}:{employee_id}"

    cached_data = await cache_get(cache_key)

    if cached_data:
        logs = cached_data["data"]["logs"]
        cached_data["data"].get("mapped_columns", {})
    else:
        preview_result = await preview_bulk_sites(
            payload=payload, project_db=project_db, current_user=current_user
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
                # Use only the required circle/project for this row, not all
                circle_code = str(row.get("circle_code", "")).strip()
                project_name = str(row.get("project_name", "")).strip()
                circle_obj = (
                    project_db.query(Circle).filter(Circle.code == circle_code).first()
                )
                project_obj = (
                    project_db.query(Project)
                    .filter(Project.name == project_name)
                    .first()
                )
                circle_map = {circle_code: circle_obj.id} if circle_obj else {}
                project_map = {project_name: project_obj.id} if project_obj else {}

                site_payload = build_site_create_from_row(row, circle_map, project_map)
                result = create_site(
                    payload=site_payload,
                    db=project_db,
                    employees_db=employees_db,
                    current_user=current_user,
                )
                if result.code == 201:
                    inserted_count += 1
                else:
                    skipped_count += 1
                    row["error"].append(result.message)
                    error_logs.append(row)
            except ValidationError as ve:
                row["error"].extend(format_pydantic_errors(ve.errors()))
                error_logs.append(row)
        else:
            skipped_count += 1
            error_logs.append(row)

    # Remove temp file only if at least one row was inserted
    if inserted_count > 0:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        temp_upload_dir = os.path.join(
            base_dir, "..", "static", "temp_uploads", "sites", str(employee_id)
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
