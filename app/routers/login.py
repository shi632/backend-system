import os

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.vendors.constants import VendorType
from app.database.sqlalchemy_models import get_employees_db, get_roles_db
from app.database.supabase_models import supabase_employees
from app.models.model import (
    Employee,
    EmployeeOfficialLocation,
    EmployeeRole,
    Role,
    Vendor,
)
from app.schemas.employee import EmployeeOfficialLocationResponse
from app.schemas.forget_password import ForgotPasswordRequest
from app.schemas.login import LoginRequest, OTPRequest, OTPVerifyRequest
from app.utils.authentication import authenticate_user, get_current_user, logout_user
from app.utils.permissions import get_role_features_with_access
from app.utils.response import ErrorResponse, SuccessResponse

router = APIRouter()


def login_response(
    db: Session,
    roles_db: Session,
    auth_user,
    user_email: str,
):
    # Extract authenticated user's ID
    auth_user_id = auth_user.user.id

    emp_with_location = (
        db.query(Employee, EmployeeOfficialLocation)
        .outerjoin(
            EmployeeOfficialLocation,
            Employee.employee_id == EmployeeOfficialLocation.employee_id,
        )
        .filter(Employee.id == auth_user_id, Employee.is_active == 1)
        .first()
    )

    if not emp_with_location:
        # Not an employee — try vendor (vendors live in the same employees DB
        # but link to Supabase via auth_id, not the PK).
        vendor = (
            db.query(Vendor)
            .filter(Vendor.auth_id == auth_user_id, Vendor.is_active == 1)
            .first()
        )
        if not vendor:
            return ErrorResponse(code=404, message="User not found")
        if vendor.is_enabled != 1:
            return ErrorResponse(
                code=403,
                message="Login is disabled for this vendor account. Contact your administrator.",
            )
        return SuccessResponse(
            code=200,
            message="Login successful",
            data={
                "access_token": auth_user.session.access_token,
                "refresh_token": auth_user.session.refresh_token,
                "user": {
                    "user_id": vendor.id,
                    "email": vendor.email,
                    "first_name": vendor.first_name,
                    "last_name": vendor.last_name,
                    "short_name": vendor.display_name,
                    "role": "vendor",
                    "role_id": None,
                    "official_location": None,
                    "permissions": [],
                    "vendor_id": vendor.id,
                    "vendor_code": vendor.vendor_code,
                    "vendor_type": VendorType.block(vendor.vendor_type_id),
                },
            },
        )

    emp, official_location = emp_with_location
    employee_id = emp.employee_id

    # Fetch EmployeeRole and Role in a single query using join
    emp_role_with_role = (
        roles_db.query(EmployeeRole.id, Role.role_name, Role.id.label("role_id"))
        .join(Role, EmployeeRole.role_id == Role.id)
        .filter(
            EmployeeRole.employee_id == employee_id,
            EmployeeRole.is_active == 1,
            Role.is_active == 1,
        )
        .first()
    )

    role_name = emp_role_with_role.role_name if emp_role_with_role else None
    role_id = emp_role_with_role.role_id if emp_role_with_role else None

    permissions = []
    if emp_role_with_role:
        permissions = get_role_features_with_access(db=roles_db, role_id=role_id)

    location_data = None
    if official_location:
        location_data = EmployeeOfficialLocationResponse(
            latitude=official_location.latitude,
            longitude=official_location.longitude,
        )

    result = {
        "access_token": auth_user.session.access_token,
        "refresh_token": auth_user.session.refresh_token,
        "user": {
            "user_id": employee_id,
            "email": user_email,
            "first_name": emp.first_name if emp else None,
            "last_name": emp.last_name if emp else None,
            "short_name": emp.short_name if emp else None,
            "role": role_name,
            "role_id": role_id,
            "official_location": location_data,
            "permissions": permissions,
        },
    }
    return SuccessResponse(code=200, message="Login successful", data=result)


@router.get("/protected")
def protected_route(current_user: dict = Depends(get_current_user)):
    return current_user


@router.post("/login", response_model=SuccessResponse)
def login(
    request: LoginRequest,
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
):
    email = request.email.strip()
    password = request.password.strip()
    user_data = authenticate_user(email=email, password=password)
    if not user_data.success:
        return user_data
    auth_user = user_data.data
    return login_response(db, roles_db, auth_user, email)


@router.post("/logout", response_model=SuccessResponse)
def logout(
    current_user: dict = Depends(get_current_user),
):
    """
    Logout user using Supabase sign_out.
    """
    if not current_user or not current_user.data:
        return ErrorResponse(code=401, message="User not authenticated")

    resp = logout_user()
    if isinstance(resp, ErrorResponse):
        return resp
    return SuccessResponse(code=200, message="Logout successful", success=True)


@router.post("/forgot-password", response_model=SuccessResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    db: Session = Depends(get_employees_db),
):
    """
    Sends a password reset link to the user's email using Supabase.
    Accepts both employee and vendor emails. User does NOT need to be logged in.
    """

    email = payload.email.strip()
    # Check if email exists locally — try employee first, then vendor.
    local_user = db.query(Employee).filter(Employee.email == email).first()
    if not local_user:
        vendor = (
            db.query(Vendor)
            .filter(
                Vendor.email == email,
                Vendor.is_active == 1,
                Vendor.is_enabled == 1,
                Vendor.auth_id.isnot(None),
            )
            .first()
        )
        if not vendor:
            return ErrorResponse(code=404, message="Email not found", success=False)

    # Get redirect URL from environment variable
    base_url = os.getenv("APP_URL")  # e.g., "http://localhost:3000/reset-password"
    redirect_url = f"{base_url}/reset-password"

    try:
        # Send password reset email using Supabase
        response = supabase_employees.auth.reset_password_email(
            email=email,
            options={"redirect_to": redirect_url},
        )
        if hasattr(response, "error") and response.error:
            return ErrorResponse(
                code=500, message="Something went wrong.", success=False
            )
    except Exception:
        return ErrorResponse(code=500, message="Something went wrong.", success=False)

    return SuccessResponse(
        code=200, message="Password reset link sent to email", success=True
    )


@router.post("/request-otp")
def request_otp(payload: OTPRequest, db: Session = Depends(get_employees_db)):
    """
    Sends an OTP to the user's email using Supabase's sign_in_with_otp.
    Accepts both employee and vendor emails.
    Payload: { "email": "..." }
    """
    email = payload.email.strip()

    user = (
        db.query(Employee)
        .filter(Employee.email == email, Employee.is_active == 1)
        .first()
    )
    if not user:
        # Vendor fallback — must be active, login-enabled, and already have a Supabase account.
        vendor = (
            db.query(Vendor)
            .filter(
                Vendor.email == email,
                Vendor.is_active == 1,
                Vendor.is_enabled == 1,
                Vendor.auth_id.isnot(None),
            )
            .first()
        )
        if not vendor:
            return ErrorResponse(code=404, message="User not found", success=False)

    try:
        # Supabase will send the OTP email using your SMTP/Brevo config
        supabase_employees.auth.sign_in_with_otp({"email": email})
    except Exception:
        # print("Supabase sign_in_with_otp error:", e)
        return ErrorResponse(code=500, message="Something went wrong", success=False)

    return SuccessResponse(code=200, message="OTP sent successfully", success=True)


@router.post("/verify-otp")
def verify_otp(
    payload: OTPVerifyRequest,
    db: Session = Depends(get_employees_db),
    roles_db: Session = Depends(get_roles_db),
):
    email = payload.email.strip()
    otp = payload.otp.strip()
    user = (
        db.query(Employee)
        .filter(Employee.email == email, Employee.is_active == 1)
        .first()
    )
    if not user:
        # Vendor fallback — same validation as request-otp.
        vendor = (
            db.query(Vendor)
            .filter(
                Vendor.email == email,
                Vendor.is_active == 1,
                Vendor.is_enabled == 1,
                Vendor.auth_id.isnot(None),
            )
            .first()
        )
        if not vendor:
            return ErrorResponse(code=404, message="User not found", success=False)
    try:
        verify_payload = {"email": email, "token": otp, "type": "email"}
        auth_response = supabase_employees.auth.verify_otp(verify_payload)
    except Exception as e:
        if "expired" in str(e).lower() or "invalid" in str(e).lower():
            return ErrorResponse(
                code=401,
                message="OTP has expired or is invalid. Please request a new OTP.",
                success=False,
            )
        return ErrorResponse(
            code=401, message="Invalid OTP or authentication failed", success=False
        )
    if not getattr(auth_response, "user", None) or not getattr(
        auth_response, "session", None
    ):
        return ErrorResponse(
            code=401, message="Invalid OTP or authentication failed", success=False
        )
    return login_response(db, roles_db, auth_response, email)
