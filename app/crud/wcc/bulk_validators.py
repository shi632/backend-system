"""
Bulk WCC Validation Functions
Row validation and data integrity checking for bulk operations
"""
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd

from app.crud.wcc.constants import WCCStatus, get_wcc_status_code, WCC_STATUS_LABELS


def parse_date_string(date_str: str) -> Optional[datetime]:
    """Parse date string in various formats to date object"""
    if pd.isna(date_str) or str(date_str).strip() == "":
        return None
    
    date_str = str(date_str).strip()
    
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


def validate_row(
    row_dict: Dict,
    required_columns: List[str],
    po_map: Dict,
    site_map: Dict,
    type_map: Dict,
    activity_map: Dict,
    work_site_map: Dict,
    wsa_map: Dict,
    assignment_map: Dict,
) -> Tuple[bool, List[str], Dict]:
    """
    Validate a single row against reference data.
    
    Args:
        row_dict: Row data as dictionary
        required_columns: List of required column names
        po_map: PO number -> PO ID mapping
        site_map: Site ID -> Site DB ID mapping
        type_map: Type name -> Type ID mapping
        activity_map: Activity name -> Activity ID mapping
        work_site_map: (PO ID, Site ID) -> Work Site ID mapping
        wsa_map: (Work Site ID, Type ID, Activity ID) -> WSA ID mapping
        assignment_map: (Work Site ID, WSA ID, Bundle ID) -> Assignment mapping
        
    Returns:
        Tuple of (is_valid, error_list, validated_data_dict)
    """
    error_list = []
    validated_data = {}

    # Validate required fields
    for req in required_columns:
        if pd.isna(row_dict.get(req)) or str(row_dict.get(req)).strip() == "":
            error_list.append(f"Missing required field: {req}")

    # Validate bundle_id
    try:
        bundle_id = int(row_dict.get("wcc_bundle_id", 0))
        validated_data["bundle_id"] = bundle_id
    except (ValueError, TypeError):
        error_list.append("Invalid wcc_bundle_id")
        bundle_id = None
        validated_data["bundle_id"] = None

    # Validate PO number
    po_number_val = str(row_dict.get("po_number", "")).strip()
    validated_data["po_number"] = po_number_val
    po_id = po_map.get(po_number_val)
    validated_data["po_id"] = po_id
    if not po_id:
        error_list.append(f"PO number '{po_number_val}' not found")

    # Validate site_id
    site_id_val = str(row_dict.get("site_id", "")).strip()
    validated_data["site_id"] = site_id_val
    site_db_id = site_map.get(site_id_val)
    validated_data["site_db_id"] = site_db_id
    if not site_db_id:
        error_list.append(f"Site ID '{site_id_val}' not found")

    # Validate type
    type_name_val = str(row_dict.get("type", "")).strip()
    validated_data["type_name"] = type_name_val
    type_id = type_map.get(type_name_val)
    validated_data["type_id"] = type_id
    if not type_id:
        error_list.append(f"Type '{type_name_val}' not found")

    # Validate activity
    activity_name_val = str(row_dict.get("activity", "")).strip()
    validated_data["activity_name"] = activity_name_val
    activity_id = activity_map.get(activity_name_val)
    validated_data["activity_id"] = activity_id
    if not activity_id:
        error_list.append(f"Activity '{activity_name_val}' not found")

    # Validate WCC status - accept both string labels and numeric codes
    wcc_status_input = row_dict.get("wcc_status", "")
    wcc_status = None
    
    if wcc_status_input:
        # Check if it's a string label
        if isinstance(wcc_status_input, str):
            wcc_status = get_wcc_status_code(wcc_status_input)
            if wcc_status is None:
                valid_statuses = ', '.join([k for k, v in WCC_STATUS_LABELS.items() if isinstance(k, int)])
                error_list.append(
                    f"Invalid WCC status '{wcc_status_input}'. Valid values: {', '.join(WCC_STATUS_LABELS.values())}"
                )
        else:
            # Try to convert numeric code
            try:
                wcc_status = int(wcc_status_input)
                if wcc_status < 0 or wcc_status > 5:
                    error_list.append("WCC status code must be between 0 and 5")
                    wcc_status = None
            except (ValueError, TypeError):
                error_list.append(f"Invalid wcc_status '{wcc_status_input}'")
    else:
        error_list.append("WCC status is required")
    
    validated_data["wcc_status"] = wcc_status

    # Validate work_site exists
    work_site_id = None
    if po_id and site_db_id:
        work_site_id = work_site_map.get((po_id, site_db_id))
        validated_data["work_site_id"] = work_site_id
        if not work_site_id:
            error_list.append(f"Work site not found for PO '{po_number_val}' and Site '{site_id_val}'")

    # Validate work_site_activity exists
    wsa_id = None
    if work_site_id and type_id and activity_id:
        wsa_id = wsa_map.get((work_site_id, type_id, activity_id))
        validated_data["wsa_id"] = wsa_id
        if not wsa_id:
            error_list.append(
                f"Activity '{activity_name_val}' of type '{type_name_val}' not configured for this work site"
            )

    # Validate assignment with bundle_id exists
    assignment = None
    if work_site_id and wsa_id and bundle_id:
        assignment = assignment_map.get((work_site_id, wsa_id, bundle_id))
        validated_data["assignment"] = assignment
        if not assignment:
            error_list.append(
                f"No WCC submission found with bundle_id {bundle_id} for this work site and activity"
            )

    # Parse optional date fields
    wcc_sign_date = parse_date_string(row_dict.get("wcc_sign_completion_date", ""))
    wcc_recive_date = parse_date_string(row_dict.get("wcc_recive_date", ""))
    validated_data["wcc_sign_date"] = wcc_sign_date
    validated_data["wcc_recive_date"] = wcc_recive_date

    # Parse optional numeric field
    wcc_recieving_amt = None
    try:
        if row_dict.get("wcc_recieving_amt"):
            wcc_recieving_amt = float(row_dict.get("wcc_recieving_amt"))
    except (ValueError, TypeError):
        pass
    validated_data["wcc_recieving_amt"] = wcc_recieving_amt

    # Other optional fields
    validated_data["wcc_no"] = row_dict.get("wcc_no")
    validated_data["remarks"] = row_dict.get("remarks")

    is_valid = len(error_list) == 0
    return is_valid, error_list, validated_data
