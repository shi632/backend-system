"""
Filter utilities for WCC API
"""
import json
from typing import Dict, List, Optional

from app.crud.wcc.constants import WCCStatus
from app.schemas.wcc import WCCRecord
from app.utils.utils import apply_numeric_filters_to_records


def parse_filter_json(filter_str: Optional[str]) -> Optional[Dict]:
    """
    Parse JSON filter string, return None if invalid or empty.
    
    Validates that the result is a dictionary for use with numeric filters.
    """
    if not filter_str:
        return None
    try:
        parsed = json.loads(filter_str)
        # Validate that the parsed result is a dictionary
        if not isinstance(parsed, dict):
            return None
        return parsed
    except (json.JSONDecodeError, TypeError):
        return None


def apply_view_type_filter(records: List[WCCRecord], view_type: str) -> List[WCCRecord]:
    """
    Filter records by view type.
    
    Args:
        records: List of WCC records
        view_type: 'all', 'pending', or 'completed'
        
    Returns:
        Filtered list of records
    """
    if view_type == "all":
        return records
    elif view_type == "pending":
        # Pending: READY_FOR_SUBMISSION, SUBMITTED, REJECTED_WITH_AMENDMENT
        return [
            r for r in records 
            if r.wcc_status.code in (
                WCCStatus.READY_FOR_SUBMISSION, 
                WCCStatus.SUBMITTED, 
                WCCStatus.REJECTED_WITH_AMENDMENT
            )
        ]
    elif view_type == "completed":
        # Completed: ACCEPTED
        return [r for r in records if r.wcc_status.code == WCCStatus.ACCEPTED]
    else:
        return records


def apply_all_numeric_filters(
    *,
    records: List[WCCRecord],
    filters: dict
) -> List[WCCRecord]:
    """
    Apply all numeric filters to WCC records.
    
    Args:
        records: List of WCC records
        filters: Dict with filter params (work_done_filter, wcc_recieving_amt_filter)
        
    Returns:
        Filtered list of records
    """
    work_done_filter = filters.get("work_done_filter")
    wcc_recieving_amt_filter = filters.get("wcc_recieving_amt_filter")
    
    # Apply work_done filter
    if work_done_filter:
        filter_params = parse_filter_json(work_done_filter)
        if filter_params:
            records = apply_numeric_filters_to_records(
                records=records,
                field_path="work_done",
                filter_params=filter_params
            )
    
    # Apply wcc_recieving_amt filter
    if wcc_recieving_amt_filter:
        filter_params = parse_filter_json(wcc_recieving_amt_filter)
        if filter_params:
            records = apply_numeric_filters_to_records(
                records=records,
                field_path="wcc_recieving_amt",
                filter_params=filter_params
            )
    
    return records
