"""
Bulk Invoice Validation Functions
Row validation and data integrity checking for bulk invoice operations
"""
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd


# Invoice status label to code mapping
INVOICE_STATUS_MAP = {
    "not_ready": 0,
    "not ready": 0,
    "ready": 1,
    "ready_for_submission": 1,
    "ready for submission": 1,
    "submitted": 2,
    "submit": 2,
    "accepted": 3,
    "accept": 3,
    "rejected": 4,
    "reject": 4,
    "paid": 5,
}

INVOICE_STATUS_LABELS = {
    0: "NOT_READY",
    1: "READY_FOR_SUBMISSION",
    2: "SUBMITTED",
    3: "ACCEPTED",
    4: "REJECTED",
    5: "PAID",
}


def parse_invoice_status(status_val) -> Optional[int]:
    """Parse invoice status from text label or number to status code"""
    if pd.isna(status_val) or str(status_val).strip() == "":
        return 2  # Default: SUBMITTED
    
    status_str = str(status_val).strip().lower()
    
    # Try direct number
    try:
        status_code = int(status_val)
        if 0 <= status_code <= 5:
            return status_code
    except (ValueError, TypeError):
        pass
    
    # Try text label mapping
    return INVOICE_STATUS_MAP.get(status_str)


def parse_date_string(date_str: str) -> Optional[datetime]:
    """Parse date string in various formats to date object"""
    if pd.isna(date_str) or str(date_str).strip() == "":
        return None
    
    date_str = str(date_str).strip()
    
    # Handle Excel datetime objects (e.g., "2026-03-10 00:00:00")
    if " " in date_str and ":" in date_str:
        try:
            return datetime.strptime(date_str.split(" ")[0], "%Y-%m-%d").date()
        except ValueError:
            pass
    
    # Try common date formats
    formats = [
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%d-%b-%Y",
        "%d %b %Y",
    ]
    
    for fmt in formats:
        try:
            return datetime.strptime(date_str, fmt).date()
        except ValueError:
            continue
    
    return None


def validate_invoice_row(
    row_dict: Dict,
    required_columns: List[str],
    po_map: Dict,
    site_map: Dict,
    work_site_map: Dict,
    wcc_bundle_map: Dict,
) -> Tuple[bool, List[str], Dict]:
    """
    Validate a single invoice row against reference data.
    
    Validation Checks:
    1. Required fields present
    2. WCC bundle ID is valid number
    3. PO number exists in database
    4. Site ID exists in database
    5. Work site exists for PO + Site combination
    6. WCC bundle has ACCEPTED submissions at this work site
    7. Invoice number is not empty
    8. Invoice date is valid (YYYY-MM-DD format)
    9. Invoice amount is valid positive number
    10. Invoice status is valid (text label or 0-5)
    
    Args:
        row_dict: Row data as dictionary
        required_columns: List of required column names
        po_map: PO number -> PO ID mapping
        site_map: Site ID -> Site DB ID mapping
        work_site_map: (PO ID, Site ID) -> Work Site ID mapping
        wcc_bundle_map: (bundle_id, work_site_id) -> WCC submissions list
        
    Returns:
        Tuple of (is_valid, error_list, validated_data_dict)
    """
    error_list = []
    validated_data = {}

    # ========================================
    # 1. Validate Required Fields Present
    # ========================================
    for req in required_columns:
        if pd.isna(row_dict.get(req)) or str(row_dict.get(req)).strip() == "":
            error_list.append(f"Missing required field: {req}")

    # ========================================
    # 2. Validate wcc_bundle_id
    # ========================================
    try:
        bundle_id = int(row_dict.get("wcc_bundle_id", 0))
        if bundle_id <= 0:
            error_list.append("wcc_bundle_id must be a positive number")
        validated_data["bundle_id"] = bundle_id
    except (ValueError, TypeError):
        error_list.append(f"Invalid wcc_bundle_id: '{row_dict.get('wcc_bundle_id')}' (must be a number)")
        bundle_id = None
        validated_data["bundle_id"] = None

    # ========================================
    # 3. Validate PO Number
    # ========================================
    po_number_val = str(row_dict.get("po_number", "")).strip()
    
    # Handle Excel removing leading zeros (e.g., "2" should be "0002")
    # Try to pad with zeros if it's a short number
    if po_number_val.isdigit() and len(po_number_val) < 4:
        po_number_padded = po_number_val.zfill(4)  # Pad to 4 digits: "2" -> "0002"
        # Check if padded version exists
        if po_number_padded in po_map:
            po_number_val = po_number_padded
    
    validated_data["po_number"] = po_number_val
    po_id = po_map.get(po_number_val)
    validated_data["po_id"] = po_id
    if not po_id:
        # Provide helpful error message
        available_pos = list(po_map.keys())[:5]  # Show first 5 POs as examples
        error_list.append(
            f"PO number '{po_number_val}' not found in database. "
            f"Available POs: {', '.join(available_pos)}..."
        )

    # ========================================
    # 4. Validate Site ID
    # ========================================
    site_id_val = str(row_dict.get("site_id", "")).strip()
    validated_data["site_id"] = site_id_val
    site_db_id = site_map.get(site_id_val)
    validated_data["site_db_id"] = site_db_id
    if not site_db_id:
        error_list.append(f"Site ID '{site_id_val}' not found in database")

    # ========================================
    # 5. Validate Work Site Exists
    # ========================================
    work_site_id = None
    if po_id and site_db_id:
        work_site_id = work_site_map.get((po_id, site_db_id))
        validated_data["work_site_id"] = work_site_id
        if not work_site_id:
            error_list.append(
                f"Work site not found for PO '{po_number_val}' and Site '{site_id_val}'. "
                f"This combination doesn't exist in the system."
            )

    # ========================================
    # 6. Validate WCC Bundle and Work Site Combination
    # ========================================
    wcc_submissions = []
    if bundle_id and work_site_id:
        wcc_submissions = wcc_bundle_map.get((bundle_id, work_site_id), [])
        validated_data["wcc_submissions"] = wcc_submissions
        if not wcc_submissions:
            error_list.append(
                f"No ACCEPTED WCC submissions found for bundle {bundle_id} at site '{site_id_val}'. "
                f"WCC must be ACCEPTED before invoice can be submitted."
            )

    # ========================================
    # 7. Validate Invoice Number
    # ========================================
    invoice_no = str(row_dict.get("invoice_no", "")).strip()
    validated_data["invoice_no"] = invoice_no
    if not invoice_no:
        error_list.append("Invoice number is required and cannot be empty")
    elif len(invoice_no) > 255:
        error_list.append("Invoice number cannot exceed 255 characters")

    # ========================================
    # 8. Validate Invoice Date
    # ========================================
    invoice_date = parse_date_string(row_dict.get("invoice_date", ""))
    validated_data["invoice_date"] = invoice_date
    if not invoice_date:
        error_list.append(
            f"Invalid or missing invoice_date: '{row_dict.get('invoice_date')}'. "
            f"Use YYYY-MM-DD format (e.g., 2024-01-15)"
        )

    # ========================================
    # 9. Validate Invoice Amount
    # ========================================
    try:
        invoice_amount = float(row_dict.get("invoice_amount", 0))
        if invoice_amount <= 0:
            error_list.append("Invoice amount must be greater than 0")
        validated_data["invoice_amount"] = invoice_amount
    except (ValueError, TypeError):
        error_list.append(
            f"Invalid invoice_amount: '{row_dict.get('invoice_amount')}'. Must be a valid number"
        )
        validated_data["invoice_amount"] = None

    # ========================================
    # 10. Validate Invoice Status (Text or Number)
    # ========================================
    invoice_status = parse_invoice_status(row_dict.get("invoice_status", "submitted"))
    validated_data["invoice_status"] = invoice_status
    
    if invoice_status is None:
        error_list.append(
            f"Invalid invoice_status: '{row_dict.get('invoice_status')}'. "
            f"Use: NOT_READY/READY/SUBMITTED/ACCEPTED/REJECTED/PAID or numbers 0-5"
        )
    else:
        validated_data["invoice_status_label"] = INVOICE_STATUS_LABELS.get(invoice_status, "UNKNOWN")

    # ========================================
    # 11. Optional: Remarks
    # ========================================
    remarks = row_dict.get("remarks")
    if remarks and not pd.isna(remarks):
        validated_data["remarks"] = str(remarks).strip()
    else:
        validated_data["remarks"] = None

    # ========================================
    # Final Validation Check
    # ========================================
    is_valid = len(error_list) == 0
    return is_valid, error_list, validated_data
