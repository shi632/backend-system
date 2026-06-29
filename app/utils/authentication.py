import json
import os
from functools import lru_cache

import jwt
import requests
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError
from sqlalchemy.orm import Session

from app.database.sqlalchemy_models import get_employees_db, get_roles_db
from app.database.supabase_models import supabase_employees
from app.models.model import Employee, EmployeeRole, Role, Vendor
from app.utils.response import ErrorResponse, SuccessResponse

JWT_SECRET = os.getenv("JWT_SECRET")
SUPABASE_PROJECT_URL = os.getenv("SUPABASE_EMPLOYEES_URL")
JWKS_URL = f"{SUPABASE_PROJECT_URL}/auth/v1/.well-known/jwks.json"
# ALGORITHM = "HS256"

# Define the OAuth2 scheme
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

# password hashing
# pwd_context=CryptContext(schemes=["bcrypt"],deprecated="auto")


def authenticate_user(email: str, password: str):
    """
    Authenticate user using Supabase auth.
    """
    try:
        result = supabase_employees.auth.sign_in_with_password(
            {
                "email": email,
                "password": password,
            }
        )

        return SuccessResponse(code=200, message="User authenticated", data=result)
    except Exception:
        return ErrorResponse(code=400, message="Invalid email or password.")


@lru_cache(maxsize=1)
def _get_jwks() -> dict:
    if not SUPABASE_PROJECT_URL:
        raise RuntimeError("SUPABASE_KOURSAIR_URL is not set")
    resp = requests.get(JWKS_URL, timeout=10)
    resp.raise_for_status()
    return resp.json()


def _get_public_key_for_kid_and_alg(kid: str, alg: str):
    jwks = _get_jwks()
    for k in jwks.get("keys", []):
        if k.get("kid") == kid:
            jwk_json = json.dumps(k)  # <-- PyJWT expects a JSON string here
            if alg.startswith("RS"):
                return jwt.algorithms.RSAAlgorithm.from_jwk(jwk_json)
            if alg.startswith("ES"):
                return jwt.algorithms.ECAlgorithm.from_jwk(jwk_json)
            raise InvalidTokenError(f"Unsupported asymmetric alg: {alg}")
    raise InvalidTokenError("Signing key not found for kid")


def decode_token(token: str) -> dict:
    """
    Decode and validate the JWT token.
    """
    try:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg")
        kid = header.get("kid")

        # Optional: uncomment to confirm what's happening in dev
        # print("JWT header:", header)

        if alg == "HS256":
            if not JWT_SECRET:
                return ErrorResponse(code=500, message="JWT_SECRET is not set")
            decoded_token = jwt.decode(
                token,
                key=JWT_SECRET,
                algorithms=["HS256"],
                audience="authenticated",
            )
        elif alg in ("ES256", "RS256"):
            if not kid:
                return ErrorResponse(
                    code=401, message="Invalid token header (missing kid)"
                )
            public_key = _get_public_key_for_kid_and_alg(kid, alg)
            decoded_token = jwt.decode(
                token,
                key=public_key,
                algorithms=[alg],
                audience="authenticated",
            )
        else:
            return ErrorResponse(
                code=401, message=f"Unsupported token algorithm: {alg}"
            )

        return SuccessResponse(
            code=200, message="Token decoded successfully", data=decoded_token
        )

    except ExpiredSignatureError:
        return ErrorResponse(code=401, message="Session expired. Please login again.")
    except InvalidTokenError:
        return ErrorResponse(code=401, message="Invalid token. Authentication failed")


def get_user_id_from_payload(payload: dict) -> dict:
    """
    Extract user_id from the token payload.
    """
    user_id = payload.get("sub")  # Assuming "sub" contains the user UUID
    if not user_id:
        return ErrorResponse(code=400, message="Invalid token.")
    return SuccessResponse(
        code=200, message="User ID extracted successfully", data=user_id
    )


def get_employee_details(user_id: str, db: Session) -> dict:
    """
    Resolve the authenticated Supabase user to one of:
      - an employee row (matched by Employee.id == user_id), OR
      - a vendor row (matched by Vendor.auth_id == user_id).

    For vendors, also enforce the login gate: is_enabled must be 1.
    """
    employee = (
        db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.id == user_id)
        .first()
    )
    if employee:
        return {
            "employee_id": employee.employee_id,
            "name": employee.short_name,
        }

    # Vendor fallback
    vendor = (
        db.query(Vendor)
        .filter(Vendor.auth_id == user_id, Vendor.is_active == 1)
        .first()
    )
    if vendor:
        if vendor.is_enabled != 1:
            return ErrorResponse(
                code=403,
                message="Login is disabled for this vendor account.",
            )
        return {
            "employee_id": vendor.id,
            "name": vendor.display_name,
            "role": "vendor",
            "vendor_id": vendor.id,
            "is_vendor": True,
        }

    return ErrorResponse(code=404, message="Invalid token")


def fetch_role_from_db(employee_id: int, roles_db: Session) -> dict:
    """
    Fetch active role details for the employee using a JOIN for better performance.
    """
    result = (
        roles_db.query(Role)
        .join(EmployeeRole, EmployeeRole.role_id == Role.id)
        .filter(
            EmployeeRole.employee_id == employee_id,
            EmployeeRole.is_active == 1,
            Role.is_active == 1,
        )
        .first()
    )
    if not result:
        return None
    return {
        "role": result.role_name,
        "role_details": {
            "id": result.id,
            "name": result.role_name,
            "created_by": result.created_by,
            "created_at": result.created_at,
        },
    }


def verify_token(
    token: str,
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
):
    """
    Verify the token and return the employee details, including role info.
    Optimized role fetch using JOIN.
    """
    # Step 1: Decode the token
    decoded_response = decode_token(token)
    if isinstance(decoded_response, ErrorResponse):
        return decoded_response

    payload = decoded_response.data

    # Step 2: Extract user_id from the payload
    user_id_response = get_user_id_from_payload(payload)

    if isinstance(user_id_response, ErrorResponse):
        return user_id_response
    user_id = user_id_response.data

    # Step 3: Fetch employee details from the database
    employee_response = get_employee_details(user_id, db)

    if isinstance(employee_response, ErrorResponse):
        return employee_response
    payload.update(employee_response)

    # Step 4: Fetch role details using JOIN
    role_details = fetch_role_from_db(payload["employee_id"], roles_db)
    if role_details:
        payload.update(role_details)

    return SuccessResponse(code=200, message="Token is valid", data=payload)


# Dependency to secure endpoints
def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
):
    """
    Secure endpoint dependency to get the current user.
    """
    return verify_token(token, db, roles_db)


def logout_user():
    """
    Logout user using Supabase's sign_out function.
    """
    try:
        supabase_employees.auth.sign_out()
        return SuccessResponse(code=200, message="User logged out successfully")
    except Exception as e:
        return ErrorResponse(code=400, message=f"Logout failed: {str(e)}")
