import os
import random
import secrets
import string
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from io import BytesIO
from typing import Any, Dict, Optional


import pandas as pd
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import func
from supabase import create_client  # Make sure this import is correct for your setup

# from app.database.supabase_models import supabase_employees
from app.models.model import GlobalID, Vendor
from app.utils.response import ErrorResponse, SuccessResponse


# ============= Numeric Filter Operations =============

class NumericFilterOperator(str, Enum):
    """Enum for numeric filter operations"""
    EQUALS = "eq"
    NOT_EQUALS = "neq"
    GREATER_THAN = "gt"
    GREATER_THAN_OR_EQUAL = "gte"
    LESS_THAN = "lt"
    LESS_THAN_OR_EQUAL = "lte"
    BETWEEN = "between"

SUPABASE_EMPLOYEES_URL = os.getenv("SUPABASE_EMPLOYEES_URL")
SUPABASE_EMPLOYEES_KEY = os.getenv("SUPABASE_EMPLOYEES_KEY")


def get_supabase_employees_client():
    """
    Returns a new Supabase client for the employees database.
    """
    return create_client(SUPABASE_EMPLOYEES_URL, SUPABASE_EMPLOYEES_KEY)


def register_supabase_user(*, email: str, password: str):
    """
    Registers a new user in Supabase Auth.

    Returns:
        user_id (str): Supabase UUID
    Raises:
        Exception on failure
    """
    supabase_employees = get_supabase_employees_client()
    # user_info = supabase_employees.auth.admin.get_user_by_id("0550601e-21db-48d8-87f4-5e5cbdffd4a4")
    # print("user info", user_info)
    # Check if the user is already registered
    # all_users = supabase_employees.auth.admin.list_users()
    # existing_user = next((user for user in all_users if user.email == email), None)
    # if existing_user:
    #     return ErrorResponse(code=400, message=f"Employee with {email} already exists")

    # Create user in Supabase Auth
    auth_response = supabase_employees.auth.admin.create_user(
        {
            "email": email,
            "password": password,
            "email_confirm": True,
        }
    )

    if not auth_response.user:
        return ErrorResponse(code=400, message="User creation failed")

    user_id = auth_response.user.id
    return SuccessResponse(code=200, message="User created", data={"user_id": user_id})


def update_supabase_auth_email(supabase_uid: str, new_email: str):
    """
    Update the email of a user in Supabase Auth (auth.users) using the admin API.
    Returns SuccessResponse on success, or ErrorResponse on failure.
    """
    try:
        supabase_employees = get_supabase_employees_client()
        supabase_employees.auth.admin.update_user_by_id(
            supabase_uid, {"email": new_email}
        )
        return SuccessResponse(
            code=200, message="Supabase Auth email updated successfully"
        )
    except Exception:
        return ErrorResponse(
            code=500,
            message="Something went wrong",
        )


def delete_user_from_supabase(auth_uid: str):
    try:
        supabase_employees = get_supabase_employees_client()
        supabase_employees.auth.admin.delete_user(auth_uid)
        return True
    except Exception:
        return False


def generate_secure_password(length=20):
    characters = string.ascii_letters + string.digits + "!@#$%^&*"
    return "".join(secrets.choice(characters) for _ in range(length))


# def generate_random_8_digit_id(db: Session, model, column_name):
#     max_attempts = 10
#     for _ in range(max_attempts):
#         new_id = random.randint(10000000, 99999999)
#         if not db.query(model).filter(getattr(model, column_name) == new_id).first():
#             return new_id
#     return ErrorResponse(
#         code=400, message=f"Could not generate a unique 8-digit {column_name}"
#     )


def generate_random_digit_id(db):
    """
    Generates a unique 12-digit ID by checking the global_ids table.
    Keeps generating until a unique ID is found.
    """
    while True:
        new_id = random.randint(10**11, 10**12 - 1)  # 12-digit number

        # Check in global_ids table
        if db.query(GlobalID).filter(GlobalID.id == new_id).first():
            continue

        # If unique, insert into global_ids and return
        global_id_row = GlobalID(id=new_id)
        db.add(global_id_row)
        db.commit()
        return new_id


def generate_vendor_code(employees_db) -> str:
    """
    Generate the next sequential vendor_code (VND-001, VND-002, ...).
    Counts ALL rows including soft-deleted to keep codes monotonic / non-reusable.
    """
    count = employees_db.query(Vendor).count()
    next_seq = count + 1
    return f"VND-{next_seq:03d}"


def is_all_fields_empty(data: dict) -> bool:
    """
    Check if all fields in a dictionary are empty (None, "", [], {}, etc.)
    and ignore integers (including 0).
    """
    return all(
        value in [None, ""] or (isinstance(value, (list, dict)) and len(value) == 0)
        for value in data.values()
    )


def normalize_string(val: str) -> str:
    if not isinstance(val, str):
        raise ValueError("Value must be a string")
    return " ".join(val.strip().split())


# this is the security function for encrypting and decrypting the firebase token
# AES-ADVANCE ENCRYTION STANDARD
def get_aes_key():  # function to get the AES key from environment variable
    key_hex = os.getenv("AES_KEY")
    if not key_hex:
        raise Exception("AES_KEY not set in environment")
    return bytes.fromhex(key_hex)


def encrypt_token(token: str) -> str:
    """
    Encrypts a given token using AES-GCM encryption.

    Args:
        token (str): The plaintext token to be encrypted.

    Returns:
        str: The encrypted token as a hex string, which includes the nonce and ciphertext.
    """

    # Retrieve the AES encryption key from the environment variable
    key = get_aes_key()
    # Initialize AES-GCM cipher with the key
    aesgcm = AESGCM(key)
    # Generate a random 12-byte nonce
    nonce = os.urandom(12)
    # Encrypt the token
    ct = aesgcm.encrypt(nonce, token.encode(), None)
    # Combine nonce and ciphertext, and return as a hex string
    return nonce.hex() + ct.hex()


def decrypt_token(enc: str) -> str:
    """
    Decrypts an encrypted token using AES-GCM decryption.

    Args:
        enc (str): The encrypted token as a hex string, which includes the nonce and ciphertext.

    Returns:
        str: The decrypted plaintext token.
    """
    # Retrieve the AES decryption key from the environment variable
    key = get_aes_key()
    # Initialize AES-GCM cipher with the key
    aesgcm = AESGCM(key)
    # Extract the nonce (first 24 hex characters)
    nonce = bytes.fromhex(enc[:24])
    # Extract the ciphertext (remaining hex characters)
    ct = bytes.fromhex(enc[24:])
    # Decrypt the ciphertext and return the plaintext token
    return aesgcm.decrypt(nonce, ct, None).decode()


def read_uploaded_file(contents, filename):
    """
    Read uploaded CSV or Excel files.
    Returns a DataFrame on success, or ErrorResponse on failure.
    """
    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(BytesIO(contents))
        elif filename.endswith((".xlsx", ".xls")):
            df = pd.read_excel(BytesIO(contents))
        else:
            return ErrorResponse(
                code=400,
                message="Unsupported file format. Please upload .csv, .xlsx, or .xls files."
            )
        return df
    except ValueError as e:
        if "Excel file format cannot be determined" in str(e):
            return ErrorResponse(
                code=400,
                message="Unable to read the Excel file. The file may be corrupted or in an unsupported format. Please save it as .xlsx or .csv and try again."
            )
        return ErrorResponse(
            code=400,
            message="Invalid file format or data. Please check your file and try again."
        )
    except pd.errors.ParserError as e:
        return ErrorResponse(
            code=400,
            message="Unable to parse the file. Please ensure the file is not corrupted and has valid data."
        )
    except pd.errors.EmptyDataError:
        return ErrorResponse(
            code=400,
            message="The uploaded file is empty or contains no valid data."
        )
    except Exception as e:
        return ErrorResponse(
            code=400,
            message="Failed to read the uploaded file. Please ensure it's a valid Excel or CSV file."
        )


def csv_filter(query, column, value, func_lower=True):
    """
    Apply a CSV filter to a SQLAlchemy query for a given column.
    - value: a scalar, a list/tuple of values, or a comma-separated string.
    - func_lower: if True, applies case-insensitive filtering using func.lower.
    """
    if value is None or value == "" or value == []:
        return query

    # Normalize to a list of raw values
    if isinstance(value, (list, tuple, set)):
        values = [v for v in value if v is not None and str(v).strip() != ""]
    elif isinstance(value, str):
        values = [v.strip() for v in value.split(",") if v.strip()]
    else:
        # scalar (int, etc.)
        values = [value]

    if not values:
        return query

    if func_lower:
        lowered = [str(v).lower() for v in values]
        if len(lowered) == 1:
            return query.filter(func.lower(column) == lowered[0])
        return query.filter(func.lower(column).in_(lowered))
    else:
        if len(values) == 1:
            return query.filter(column == values[0])
        return query.filter(column.in_(values))


def search_filter(query, search_term, *columns):
    """
    Apply a search filter across multiple columns using case-insensitive partial matching.
    
    This function provides a reusable way to search across multiple text columns
    using the ILIKE operator for partial, case-insensitive matching. It applies
    OR logic between columns, so a match in any column will include the record.
    
    Args:
        query: SQLAlchemy query object
        search_term: The search string to match (will be wrapped with % for LIKE)
        *columns: Variable number of SQLAlchemy column objects to search across
        
    Returns:
        Modified SQLAlchemy query with OR conditions for partial matching across all columns
        
    Example:
        # Search for "eng" in either circle code or name
        query = search_filter(query, "eng", Circle.code, Circle.name)
        
        # Search across multiple site fields
        query = search_filter(query, "zone", Site.site_id, Site.name, Site.address)
    """
    if search_term and search_term.strip():
        from sqlalchemy import or_
        search_pattern = f"%{search_term.strip()}%"
        or_conditions = [col.ilike(search_pattern) for col in columns]
        query = query.filter(or_(*or_conditions))
    return query


def numeric_filter(query, column, filter_params: Optional[Dict[str, Any]]):
    """
    Apply numeric filter operations to a SQLAlchemy query.
    
    This function provides a robust and reusable way to filter numeric columns
    with various comparison operators.
    
    Args:
        query: SQLAlchemy query object
        column: SQLAlchemy column object to filter on
        filter_params: Dictionary containing:
            - operator: One of ['eq', 'neq', 'gt', 'gte', 'lt', 'lte', 'between']
            - value: Numeric value for comparison (float or int)
            - value_max: Second numeric value (only for 'between' operator)
    
    Returns:
        Modified SQLAlchemy query with the numeric filter applied
        
    Example:
        # Equals
        query = numeric_filter(query, WorkDoneRecord.work_done, 
                              {"operator": "eq", "value": 100.0})
        
        # Greater than or equal
        query = numeric_filter(query, WorkDoneRecord.total_cost, 
                              {"operator": "gte", "value": 50.0})
        
        # Between
        query = numeric_filter(query, WorkDoneRecord.salary, 
                              {"operator": "between", "value": 10.0, "value_max": 100.0})
    
    Raises:
        ValueError: If invalid operator or missing required values
    """
    if not filter_params:
        return query
    
    operator = filter_params.get("operator")
    value = filter_params.get("value")
    
    # Return early if no operator or value provided
    if not operator or value is None:
        return query
    
    # Convert value to float
    try:
        value = float(value)
    except (TypeError, ValueError):
        return query
    
    # Apply filter based on operator
    if operator == NumericFilterOperator.EQUALS.value:
        query = query.filter(column == value)
    
    elif operator == NumericFilterOperator.NOT_EQUALS.value:
        query = query.filter(column != value)
    
    elif operator == NumericFilterOperator.GREATER_THAN.value:
        query = query.filter(column > value)
    
    elif operator == NumericFilterOperator.GREATER_THAN_OR_EQUAL.value:
        query = query.filter(column >= value)
    
    elif operator == NumericFilterOperator.LESS_THAN.value:
        query = query.filter(column < value)
    
    elif operator == NumericFilterOperator.LESS_THAN_OR_EQUAL.value:
        query = query.filter(column <= value)
    
    elif operator == NumericFilterOperator.BETWEEN.value:
        value_max = filter_params.get("value_max")
        if value_max is None:
            return query
        
        try:
            value_max = float(value_max)
        except (TypeError, ValueError):
            return query
        
        # Ensure value is min and value_max is max
        min_val = min(value, value_max)
        max_val = max(value, value_max)
        query = query.filter(column >= min_val, column <= max_val)
    
    return query


def apply_numeric_filters_to_records(records: list, field_path: str, filter_params: Optional[Dict[str, Any]]) -> list:
    """
    Apply numeric filters to a list of records (post-query filtering).
    
    This function is useful when you need to filter aggregated data or nested fields
    that cannot be filtered at the database query level.
    
    Args:
        records: List of objects/records to filter
        field_path: Dot-notation path to the numeric field (e.g., "work_done" or "assignee.total_cost")
        filter_params: Dictionary containing:
            - operator: One of ['eq', 'neq', 'gt', 'gte', 'lt', 'lte', 'between']
            - value: Numeric value for comparison
            - value_max: Second numeric value (only for 'between' operator)
    
    Returns:
        Filtered list of records
        
    Example:
        filtered = apply_numeric_filters_to_records(
            records, 
            "work_done", 
            {"operator": "gte", "value": 100.0}
        )
    """
    if not filter_params or not records:
        return records
    
    operator = filter_params.get("operator")
    value = filter_params.get("value")
    
    if not operator or value is None:
        return records
    
    # Convert value to float
    try:
        value = float(value)
    except (TypeError, ValueError):
        return records
    
    def get_nested_value(obj, path):
        """Get value from nested object using dot notation"""
        try:
            keys = path.split(".")
            result = obj
            for key in keys:
                if isinstance(result, dict):
                    result = result.get(key)
                else:
                    result = getattr(result, key, None)
                if result is None:
                    return None
            return float(result) if result is not None else None
        except (AttributeError, TypeError, ValueError):
            return None
    
    filtered_records = []
    
    for record in records:
        field_value = get_nested_value(record, field_path)
        
        # Skip records with None values
        if field_value is None:
            continue
        
        # Apply filter based on operator
        include = False
        
        if operator == NumericFilterOperator.EQUALS.value:
            include = field_value == value
        
        elif operator == NumericFilterOperator.NOT_EQUALS.value:
            include = field_value != value
        
        elif operator == NumericFilterOperator.GREATER_THAN.value:
            include = field_value > value
        
        elif operator == NumericFilterOperator.GREATER_THAN_OR_EQUAL.value:
            include = field_value >= value
        
        elif operator == NumericFilterOperator.LESS_THAN.value:
            include = field_value < value
        
        elif operator == NumericFilterOperator.LESS_THAN_OR_EQUAL.value:
            include = field_value <= value
        
        elif operator == NumericFilterOperator.BETWEEN.value:
            value_max = filter_params.get("value_max")
            if value_max is not None:
                try:
                    value_max = float(value_max)
                    min_val = min(value, value_max)
                    max_val = max(value, value_max)
                    include = min_val <= field_value <= max_val
                except (TypeError, ValueError):
                    include = False
        
        if include:
            filtered_records.append(record)
    
    return filtered_records


def format_pydantic_errors(errors):
    """
    Convert Pydantic error list to a clean, readable error message list.
    For 'custom' errors, show only the message. For others, show a concise message.
    """
    formatted = []
    for err in errors:
        msg = err.get("msg", "")
        input_val = err.get("input", "")
        input_type = type(input_val).__name__

        # Clean up nan/None values
        if input_type == "float" and str(input_val) == "nan":
            input_val = "empty"

        # Custom error type (from your validators)
        if err.get("type", "") == "custom":
            formatted.append(f"{msg}")
        # String type errors
        elif "string_type" in err.get("type", ""):
            formatted.append(f"Should be a valid string. (value: {input_val})")
        # Integer type errors
        elif "int_type" in err.get("type", ""):
            formatted.append(f"Should be a valid integer. (value: {input_val})")
        # Missing required field
        elif "missing" in err.get("type", ""):
            formatted.append(f"Missing required field. (value: {input_val})")
        # Value errors (catch-all for other types)
        else:
            formatted.append(f"{msg} (value: {input_val})")
    return formatted


def clean_dataframe_missing_values(df: pd.DataFrame) -> pd.DataFrame:
    """
    Cleans a pandas DataFrame by replacing NaN, NaT, and their string representations with None.
    """
    df = df.where(pd.notnull(df), None)
    df = df.replace({pd.NaT: None, "NaT": None, "nan": None})
    return df


def clean_pandas_missing_values(row: dict) -> dict:
    """
    Convert any pandas missing values (NaN, NaT), None, or their string representations to None.
    This ensures compatibility with Pydantic and JSON serialization.
    """
    import math

    import pandas as pd

    for key, val in row.items():
        if (
            val is None
            or (isinstance(val, float) and math.isnan(val))
            or (isinstance(val, pd._libs.tslibs.nattype.NaTType))
            or str(val).lower() in ["nan", "nat"]
        ):
            row[key] = None
    return row


def normalize_date_columns(row: dict, date_columns) -> dict:
    """Coerce given row keys to a clean ISO ``YYYY-MM-DD`` string (or ``None``).

    Excel / Google Sheets surfaces date cells as ``pandas.Timestamp``
    (``datetime64[ns]``); stringifying those tacks on ``00:00:00`` and breaks
    Pydantic ``date`` validation. This helper handles ``Timestamp``,
    ``datetime``, ``date``, ``NaT``, empty strings, and already-stringified
    timestamps like ``"2001-02-01 00:00:00"``.

    Parameters
    ----------
    row:
        Mutable row dict (mutated in place and also returned for chaining).
    date_columns:
        Iterable of keys in ``row`` that should be normalised.
    """
    for key in date_columns:
        if key not in row:
            continue
        val = row.get(key)
        if val is None or val == "":
            row[key] = None
            continue
        try:
            if pd.isna(val):
                row[key] = None
                continue
        except (TypeError, ValueError):
            pass
        # pandas.Timestamp / datetime expose .date(); date itself doesn't need it
        if hasattr(val, "date") and callable(val.date):
            try:
                row[key] = val.date().isoformat()
                continue
            except Exception:
                pass
        if hasattr(val, "isoformat") and callable(val.isoformat):
            try:
                row[key] = val.isoformat()[:10]
                continue
            except Exception:
                pass
        # Fallback for strings like "2001-02-01 00:00:00" or "2001-02-01T..."
        s = str(val).strip()
        if not s:
            row[key] = None
            continue
        row[key] = s.split(" ")[0].split("T")[0]
    return row


def get_date_range_from_filter(date_filter: str, today: date = None):
    """
    Returns (from_date, to_date) tuple for a given date_filter string.
    Supported filters: last_7_days, this_month, previous_month, previous_quarter, previous_year
    """
    if today is None:
        today = datetime.utcnow().date()

    if date_filter == "last_7_days":
        return today - timedelta(days=6), today
    elif date_filter == "this_month":
        return today.replace(day=1), today
    elif date_filter == "previous_month":
        first_of_this_month = today.replace(day=1)
        last_month_end = first_of_this_month - timedelta(days=1)
        return last_month_end.replace(day=1), last_month_end
    elif date_filter == "previous_quarter":
        month = (today.month - 1) // 3 * 3 + 1
        quarter_start = date(today.year, month, 1)
        prev_quarter_end = quarter_start - timedelta(days=1)
        prev_quarter_month = ((prev_quarter_end.month - 1) // 3) * 3 + 1
        prev_quarter_start = date(prev_quarter_end.year, prev_quarter_month, 1)
        return prev_quarter_start, prev_quarter_end
    elif date_filter == "previous_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    elif date_filter == "today":
        return today, today
    else:
        return None, None


def parse_date_safe(val):
    """
    Convert Excel/CSV date values to ISO format (YYYY-MM-DD).
    Accepts string, pandas.Timestamp, datetime, or float (Excel serial).
    Returns None if not valid.
    """
    import datetime

    import pandas as pd

    if val is None or str(val).strip() == "":
        return None
    # If already a datetime/date
    if isinstance(val, (datetime.date, datetime.datetime, pd.Timestamp)):
        return str(pd.to_datetime(val).date())
    # Try parsing as string
    try:
        return str(pd.to_datetime(val).date())
    except Exception:
        pass
    # Try Excel serial number
    try:
        excel_epoch = datetime.datetime(1899, 12, 30)
        return str((excel_epoch + datetime.timedelta(days=float(val))).date())
    except Exception:
        pass
    return None


def parse_date_string(date_str: str | None, field_name: str) -> date | ErrorResponse:
    """
    Parse and validate a date string in YYYY-MM-DD format.
    
    Args:
        date_str: Date string to parse (or None)
        field_name: Field name for error message
        
    Returns:
        Parsed date object, None if date_str is None, or ErrorResponse if invalid format
    """
    if not date_str:
        return None
    
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return ErrorResponse(
            code=400,
            message=f"Invalid {field_name} format. Use YYYY-MM-DD",
            success=False,
        )
