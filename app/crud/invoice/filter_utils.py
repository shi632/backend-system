"""
Filter utilities for Invoice API
"""
import json
from typing import Dict, List, Optional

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


def parse_status_values(value: Optional[str], labels: Dict[int, str]) -> List[int]:
    """
    Parse status filter values (supports both numeric codes and text labels).
    
    Args:
        value: Comma-separated status values (e.g., "1,2,ACCEPTED")
        labels: Dict mapping status code -> label
        
    Returns:
        List of status codes
        
    Raises:
        ValueError: If invalid status value provided
    """
    if not value:
        return []

    label_lookup = {name.upper(): code for code, name in labels.items()}
    parsed: List[int] = []
    invalid_tokens: List[str] = []

    for item in str(value).split(","):
        token = item.strip()
        if not token:
            continue
        try:
            code = int(token)
            if code in labels:
                parsed.append(code)
            else:
                invalid_tokens.append(token)
        except ValueError:
            upper_token = token.upper()
            if upper_token in label_lookup:
                parsed.append(label_lookup[upper_token])
            else:
                invalid_tokens.append(token)

    if invalid_tokens:
        raise ValueError(
            "Invalid status value(s): " + ", ".join(invalid_tokens)
        )

    return parsed


def apply_all_numeric_filters(
    *,
    records: List[Dict],
    filters: dict
) -> List[Dict]:
    """
    Apply all numeric filters to Invoice records.
    
    Args:
        records: List of Invoice records (as dicts)
        filters: Dict with filter params (invoice_amount_filter, etc.)
        
    Returns:
        Filtered list of records
    """
    invoice_amount_filter = filters.get("invoice_amount_filter")
    
    # Apply invoice_amount filter
    if invoice_amount_filter:
        filter_params = parse_filter_json(invoice_amount_filter)
        if filter_params:
            records = apply_numeric_filters_to_records(
                records=records,
                field_path="invoice_amount",
                filter_params=filter_params
            )
    
    return records
