"""
Bulk Invoice Operations
Handles CSV/Excel upload for bulk invoice submission
"""
import os
import uuid

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.invoice.bulk_helpers import (
    fetch_invoice_reference_data,
    fetch_invoice_work_site_data,
    fetch_wcc_bundles,
)
from app.crud.invoice.bulk_validators import validate_invoice_row
from app.crud.invoice.constants import InvoiceEventAction
from app.models.model import AssignWork, InvoiceEvent, InvoiceSubmission
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    clean_dataframe_missing_values,
    clean_pandas_missing_values,
    generate_random_digit_id,
    read_uploaded_file,
)


def get_invoice_required_columns():
    """Required columns for invoice bulk upload"""
    return [
        "wcc_bundle_id",
        "po_number",
        "site_id",
        "invoice_no",
        "invoice_date",
        "invoice_amount",
    ]


def get_invoice_optional_columns():
    """Optional columns for invoice bulk upload"""
    return [
        "invoice_status",
        "remarks",
    ]


def get_invoice_column_mapping_obj(*, required_columns, optional_columns, file_columns):
    """
    Suggest possible mappings for each required/optional column based on file columns.
    """
    possible_names = {
        "wcc_bundle_id": ["wcc_bundle_id", "bundle_id", "bundle id", "wcc bundle id"],
        "po_number": ["po_number", "po number", "po", "po_no", "purchase order"],
        "site_id": ["site_id", "site id", "site", "siteid"],
        "invoice_no": ["invoice_no", "invoice no", "invoice number", "invoice_number"],
        "invoice_date": ["invoice_date", "invoice date", "date"],
        "invoice_amount": ["invoice_amount", "invoice amount", "amount"],
        "invoice_status": ["invoice_status", "invoice status", "status"],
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


def get_bulk_invoice_columns():
    """Returns all columns (required + optional) for invoice bulk upload."""
    required_columns = get_invoice_required_columns()
    optional_columns = get_invoice_optional_columns()
    all_columns = required_columns + optional_columns
    return SuccessResponse(
        code=200,
        message="Bulk invoice columns fetched successfully.",
        data={
            "all_columns": all_columns,
            "required_columns": required_columns,
            "optional_columns": optional_columns,
        },
        success=True,
    )


async def validate_invoice_uploaded_file(*, file, current_user: dict):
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
        base_dir, "..", "..", "static", "temp_uploads", "invoice", str(employee_id)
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

    required_columns = [col.lower() for col in get_invoice_required_columns()]
    optional_columns = [col.lower() for col in get_invoice_optional_columns()]
    
    # Suggest mappings
    mapped_columns = get_invoice_column_mapping_obj(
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


async def preview_bulk_invoice_updates(
    *, payload: dict, attendance_db: Session, projects_db: Session, current_user: dict
):
    """
    Step 2: Preview bulk invoice submissions - validate rows and show preview.
    
    Args:
        payload: InvoiceBulkPreview with file_id and mapped_columns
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
        base_dir, "..", "..", "static", "temp_uploads", "invoice", str(employee_id)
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

    required_columns = [col.lower() for col in get_invoice_required_columns()]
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

    # Extract unique values from file (convert to proper types)
    po_numbers = df[column_mapping.get("po_number")].dropna().astype(str).unique().tolist()
    site_ids = df[column_mapping.get("site_id")].dropna().astype(str).unique().tolist()
    try:
        bundle_ids = df[column_mapping.get("wcc_bundle_id")].dropna().astype(int).unique().tolist()
    except (ValueError, TypeError):
        bundle_ids = []

    # Fetch all reference data using helpers
    po_map, site_map = fetch_invoice_reference_data(projects_db, po_numbers, site_ids)

    work_site_map = fetch_invoice_work_site_data(
        attendance_db,
        list(po_map.values()),
        list(site_map.values()),
    )

    wcc_bundle_map = fetch_wcc_bundles(
        attendance_db,
        bundle_ids,
        list(work_site_map.values()),
    )

    # Process rows using validator
    logs = []
    ready_count = 0
    error_count = 0
    duplicate_count = 0
    seen_keys = set()  # (bundle_id, work_site_id, invoice_no) within file

    # Pre-fetch existing invoices for duplicate detection vs DB
    existing_invoice_keys = set()
    try:
        existing_rows = (
            attendance_db.query(
                InvoiceSubmission.wcc_bundle_id,
                InvoiceSubmission.work_site_id,
                InvoiceSubmission.invoice_no,
            ).all()
        )
        for b, w, inv in existing_rows:
            existing_invoice_keys.add((b, w, (inv or "").strip().lower()))
    except Exception:
        existing_invoice_keys = set()

    for idx, row in df.iterrows():
        # Build row_dict with mappings
        row_dict = {}
        for key, mapped_col in column_mapping.items():
            row_dict[key] = row.get(mapped_col, None) if mapped_col else None
        row_dict = clean_pandas_missing_values(row_dict)

        # Validate row
        is_valid, error_list, validated_data = validate_invoice_row(
            row_dict,
            required_columns,
            po_map,
            site_map,
            work_site_map,
            wcc_bundle_map,
        )

        # Duplicate detection (only meaningful when row otherwise valid enough to have keys)
        bundle_id_v = validated_data.get("bundle_id")
        work_site_id_v = validated_data.get("work_site_id")
        invoice_no_v = (validated_data.get("invoice_no") or "").strip().lower()
        dup_key = (bundle_id_v, work_site_id_v, invoice_no_v)

        is_duplicate = False
        if bundle_id_v and work_site_id_v and invoice_no_v:
            if dup_key in existing_invoice_keys:
                is_duplicate = True
                error_list.append(
                    f"Invoice '{validated_data.get('invoice_no')}' already exists for this WCC bundle and site"
                )
            elif dup_key in seen_keys:
                is_duplicate = True
                error_list.append(
                    f"Duplicate row in file for invoice '{validated_data.get('invoice_no')}'"
                )
            else:
                seen_keys.add(dup_key)

        # Determine status
        if is_duplicate:
            status = "duplicate"
            duplicate_count += 1
        elif is_valid:
            status = "ready"
            ready_count += 1
        else:
            status = "error"
            error_count += 1

        logs.append({
            "row_number": idx + 1,
            "wcc_bundle_id": validated_data.get("bundle_id"),
            "po_number": validated_data.get("po_number"),
            "site_id": validated_data.get("site_id"),
            "invoice_no": validated_data.get("invoice_no"),
            "invoice_date": str(validated_data.get("invoice_date")) if validated_data.get("invoice_date") else None,
            "invoice_amount": validated_data.get("invoice_amount"),
            "invoice_status": validated_data.get("invoice_status"),
            "remarks": validated_data.get("remarks"),
            "status": status,
            "error": error_list,
        })

    # Build mapped/unmapped columns (mirror disbursement preview shape)
    mapped_columns_out = {k: v for k, v in column_mapping.items() if v}
    mapped_file_cols_lower = {str(v).lower() for v in column_mapping.values() if v}
    unmapped_columns = [c for c in df.columns if str(c).lower() not in mapped_file_cols_lower]

    total_rows = len(df)
    skipped_rows = error_count + duplicate_count

    return SuccessResponse(
        code=200,
        message="Preview generated.",
        data={
            "file_id": file_id,
            "total_rows": total_rows,
            "ready_to_insert": ready_count,
            "skipped_rows": skipped_rows,
            "error_rows": error_count,
            "duplicate_rows": duplicate_count,
            "logs": logs,
            "mapped_columns": mapped_columns_out,
            "unmapped_columns": unmapped_columns,
        },
        success=True,
    )


async def import_bulk_invoice_submissions(
    *, 
    payload: dict, 
    attendance_db: Session, 
    employees_db: Session,
    projects_db: Session, 
    current_user: dict
):
    """
    Step 3: Import bulk invoice submissions into database.
    
    Args:
        payload: InvoiceBulkImport with file_id and mapped_columns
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
        base_dir, "..", "..", "static", "temp_uploads", "invoice", str(employee_id)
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

    # Extract unique values from file (convert to proper types)
    po_numbers = df[column_mapping.get("po_number")].dropna().astype(str).unique().tolist()
    site_ids = df[column_mapping.get("site_id")].dropna().astype(str).unique().tolist()
    try:
        bundle_ids = df[column_mapping.get("wcc_bundle_id")].dropna().astype(int).unique().tolist()
    except (ValueError, TypeError):
        bundle_ids = []

    # Fetch all reference data using helpers
    po_map, site_map = fetch_invoice_reference_data(projects_db, po_numbers, site_ids)

    work_site_map = fetch_invoice_work_site_data(
        attendance_db,
        list(po_map.values()),
        list(site_map.values()),
    )

    wcc_bundle_map = fetch_wcc_bundles(
        attendance_db,
        bundle_ids,
        list(work_site_map.values()),
    )

    # Process and import rows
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
            is_valid, error_list, validated_data = validate_invoice_row(
                row_dict,
                [col.lower() for col in get_invoice_required_columns()],
                po_map,
                site_map,
                work_site_map,
                wcc_bundle_map,
            )

            if not is_valid:
                error_count += 1
                errors.append(f"Row {idx + 1}: {', '.join(error_list)}")
                continue

            # Get validated data
            work_site_id = validated_data.get("work_site_id")
            invoice_no = validated_data.get("invoice_no")
            invoice_date = validated_data.get("invoice_date")
            invoice_amount = validated_data.get("invoice_amount")
            invoice_status = validated_data.get("invoice_status", 2)
            remarks = validated_data.get("remarks")
            wcc_bundle_id = validated_data.get("bundle_id")

            # Check if invoice already exists for this site+bundle
            existing_invoice = (
                attendance_db.query(InvoiceSubmission)
                .filter(
                    InvoiceSubmission.wcc_bundle_id == wcc_bundle_id,
                    InvoiceSubmission.work_site_id == work_site_id,
                )
                .first()
            )

            if existing_invoice:
                error_count += 1
                errors.append(f"Row {idx + 1}: Invoice already exists for this WCC bundle and site")
                continue

            # Create new invoice
            invoice_id = generate_random_digit_id(employees_db)
            new_invoice = InvoiceSubmission(
                id=invoice_id,
                wcc_bundle_id=wcc_bundle_id,
                work_site_id=work_site_id,
                invoice_date=invoice_date,
                invoice_no=invoice_no,
                invoice_amount=invoice_amount,
                invoice_status=invoice_status,
                remarks=remarks,
                submitted_by=employee_id,
                submitted_role=user_role,
                submitted_at=func.now(),
                created_at=func.now(),
                updated_at=func.now(),
            )
            attendance_db.add(new_invoice)
            attendance_db.flush()

            # Create invoice event
            invoice_event = InvoiceEvent(
                id=generate_random_digit_id(employees_db),
                invoice_submission_id=invoice_id,
                action=InvoiceEventAction.SUBMITTED,
                from_status=0,
                to_status=invoice_status,
                actor_id=employee_id,
                actor_role=user_role,
                comment=f"Bulk import: Invoice {invoice_no} submitted for site {work_site_id}",
            )
            attendance_db.add(invoice_event)

            # Update all assignments at this site to reference this invoice
            wcc_submissions = validated_data.get("wcc_submissions", [])
            assignment_ids = [wcc.work_assignment_id for wcc in wcc_submissions]
            
            if assignment_ids:
                assignments = (
                    attendance_db.query(AssignWork)
                    .filter(AssignWork.id.in_(assignment_ids))
                    .all()
                )
                
                for assignment in assignments:
                    assignment.invoice_status = invoice_status
                    assignment.invoice_current_id = invoice_id
                    assignment.updated_at = func.now()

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
        message=f"Bulk import completed: {success_count} invoices created, {error_count} errors",
        data={
            "success_count": success_count,
            "error_count": error_count,
            "error": errors[:100],  # Limit error list
        },
        success=True,
    )
