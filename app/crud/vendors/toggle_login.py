"""
POST /vendor/toggle-login/{id} — enable or disable a vendor's product login.

First time is_enabled flips 0→1:
  - Validate vendor.email is present (else 400).
  - Generate a 20-char password.
  - Register the vendor in Supabase Auth (returns a UUID).
  - Persist auth_id, set is_enabled=1, stamp enabled_at.
  - Email the credentials to vendor.email.

Subsequent toggles:
  - 1 → 0: just flip the flag (Supabase user is preserved).
  - 0 → 1 (auth_id already set): just flip the flag (no new password, no new email).
  - Already at requested state: 400.
"""

from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.vendors.bills.helpers import is_role_allowed_for_bills
from app.database.sqlalchemy_models import get_roles_db
from app.models.model import EmployeeRole, Role, Vendor
from app.utils.email_service import send_email
from app.utils.email_templates import vendor_account_setup_template
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import (
    generate_random_digit_id,
    generate_secure_password,
    register_supabase_user,
)


VENDOR_ROLE_NAME = "Vendor"


def _get_vendor_role(roles_db: Session):
    """Resolve the 'Vendor' role row (must be created manually by ops)."""
    return (
        roles_db.query(Role)
        .filter(
            func.lower(Role.role_name) == VENDOR_ROLE_NAME.lower(),
            Role.is_active == 1,
        )
        .first()
    )


def _ensure_vendor_role_assignment(
    *,
    vendor_id: int,
    assigned_by: int,
    employees_db: Session,
    roles_db: Session,
) -> None:
    """
    Make sure an active EmployeeRole row exists linking this vendor to the
    Vendor role. EmployeeRole.employee_id is keyed by vendor.id (same value
    we return as `employee_id` for vendors in get_employee_details).
    Idempotent: re-activates an existing row, or inserts a fresh one.
    """
    role = _get_vendor_role(roles_db)
    if not role:
        # Don't break the toggle flow — just log. Ops can create the Vendor
        # role and re-toggle to backfill.
        print(
            "[toggle_vendor_login] Vendor role missing in roles DB. "
            "Create a role named 'Vendor' to enable portal permissions."
        )
        return

    existing = (
        roles_db.query(EmployeeRole)
        .filter(
            EmployeeRole.employee_id == vendor_id,
            EmployeeRole.role_id == role.id,
        )
        .first()
    )
    if existing:
        if existing.is_active != 1:
            existing.is_active = 1
            roles_db.commit()
        return

    roles_db.add(
        EmployeeRole(
            id=generate_random_digit_id(employees_db),
            employee_id=vendor_id,
            role_id=role.id,
            is_active=1,
            assigned_by=assigned_by,
        )
    )
    roles_db.commit()


def _deactivate_vendor_role_assignment(
    *,
    vendor_id: int,
    roles_db: Session,
) -> None:
    """Soft-disable the vendor's Vendor-role row, if any."""
    role = _get_vendor_role(roles_db)
    if not role:
        return
    (
        roles_db.query(EmployeeRole)
        .filter(
            EmployeeRole.employee_id == vendor_id,
            EmployeeRole.role_id == role.id,
            EmployeeRole.is_active == 1,
        )
        .update({EmployeeRole.is_active: 0}, synchronize_session=False)
    )
    roles_db.commit()


def toggle_vendor_login(
    *,
    vendor_id: int,
    is_enabled: bool,
    employees_db: Session,
    current_user: dict,
):
    # Same role gate used across vendor mutations
    if not is_role_allowed_for_bills(current_user):
        return ErrorResponse(
            code=403,
            message="You don't have permission to toggle vendor login.",
        )

    # Roles DB session for the EmployeeRole side-effects below.
    roles_db: Session = next(get_roles_db())
    actor_id = (current_user or {}).get("employee_id") or 0

    vendor = (
        employees_db.query(Vendor)
        .filter(Vendor.id == vendor_id, Vendor.is_active == 1)
        .first()
    )
    if not vendor:
        return ErrorResponse(code=404, message=f"Vendor {vendor_id} not found.")

    requested_state = 1 if is_enabled else 0

    # No-op guard — already in the requested state
    if vendor.is_enabled == requested_state:
        state_word = "enabled" if is_enabled else "disabled"
        return ErrorResponse(
            code=400, message=f"Login is already {state_word} for this vendor."
        )

    # ─── Disable path ───────────────────────────────────────────────
    if not is_enabled:
        vendor.is_enabled = 0
        employees_db.commit()       
        _deactivate_vendor_role_assignment(vendor_id=vendor.id, roles_db=roles_db)        
        return SuccessResponse(
            code=200,
            message="Vendor login disabled.",
            data={
                "vendor_id": vendor.id,
                "is_enabled": False,
                "auth_id": vendor.auth_id,
            },
        )

    # ─── Enable path ────────────────────────────────────────────────
    # Re-enable (auth_id already exists from a prior enable) — just flip the flag.
    if vendor.auth_id:
        vendor.is_enabled = 1
        employees_db.commit()
        _ensure_vendor_role_assignment(
            vendor_id=vendor.id,
            assigned_by=actor_id,
            employees_db=employees_db,
            roles_db=roles_db,
        )
        return SuccessResponse(
            code=200,
            message="Vendor login re-enabled. Existing credentials remain valid.",
            data={
                "vendor_id": vendor.id,
                "is_enabled": True,
                "auth_id": vendor.auth_id,
                "credentials_emailed": False,
            },
        )

    # First-time enable — needs an email to receive credentials.
    if not vendor.email or not vendor.email.strip():
        return ErrorResponse(
            code=400,
            message=(
                f"Vendor '{vendor.display_name}' has no email. Cannot enable login. "
                "Set an email on the vendor in Zoho and re-sync before enabling."
            ),
        )

    # Generate password + register on Supabase
    password = generate_secure_password()
    result = register_supabase_user(email=vendor.email, password=password)
    if isinstance(result, ErrorResponse):
        # Surface the underlying Supabase error to the caller
        return result

    auth_user_id = result.data["user_id"]

    # Persist the Supabase link + flip the toggle
    now = datetime.utcnow()
    vendor.auth_id = auth_user_id
    vendor.is_enabled = 1
    vendor.enabled_at = now
    employees_db.commit()

    # Assign the Vendor role so login responses surface role='Vendor'
    # and the frontend can route this user to the vendor-only page.
    _ensure_vendor_role_assignment(
        vendor_id=vendor.id,
        assigned_by=actor_id,
        employees_db=employees_db,
        roles_db=roles_db,
    )

    # Send credentials. If email fails we don't roll back — the auth row already
    # exists in Supabase. The admin can resend manually if needed.
    email_sent = False
    try:
        recipient_name = vendor.display_name or vendor.company_name or vendor.email
        subject, html_content = vendor_account_setup_template(
            recipient_name, vendor.email, password
        )
        # send_email returns True on success, False on Brevo ApiException.
        email_sent = bool(
            send_email(
                to_email=vendor.email,
                to_name=recipient_name,
                subject=subject,
                html_content=html_content,
            )
        )
    except Exception as exc:
        print(f"[toggle_vendor_login] email send raised: {exc!r}")
        email_sent = False

    return SuccessResponse(
        code=200,
        message=(
            "Vendor login enabled and credentials emailed."
            if email_sent
            else "Vendor login enabled but credential email failed to send. Resend manually."
        ),
        data={
            "vendor_id": vendor.id,
            "is_enabled": True,
            "auth_id": auth_user_id,
            "email": vendor.email,
            "credentials_emailed": email_sent,
        },
    )
