"""
Salary view & OTP/grant flow.

Public functions:
- `request_salary_otp`     -> generates OTP, emails it, stages a Redis record
- `verify_salary_otp`      -> consumes OTP, issues a 10-min plaintext-view grant
- `get_salary_grant_status`-> reports whether the caller has an active grant
- `enrich_employees_with_salary`
                           -> attaches a `salary` block to each employee dict
                              in a `/employee/all`-style response. Masked by
                              default; decrypted only when caller has an
                              active grant.
- `get_full_salary_for_employee`
                           -> returns the full per-component salary block for
                              `GET /employee/{id}`. Masked unless the caller
                              has an active grant.

Storage:
- OTPs, grants, rate-limits, lockouts: Redis (see `app.utils.redis_utils`).
- Salary itself: encrypted rows in the salary DB.
"""
from __future__ import annotations

import secrets
from typing import Iterable

from sqlalchemy.orm import Session

from app.models.model import EmployeeSalary, SalaryAllowance, SalaryDeduction
from app.utils.email_service import send_email
from app.utils.email_templates import salary_otp_template
from app.utils.encryption import get_encryption_service
from app.utils.otp import generate_otp, hash_otp, verify_otp
from app.utils.redis_utils import (
    SALARY_GRANT_TTL_SECONDS,
    SALARY_OTP_MAX_ATTEMPTS,
    SALARY_OTP_RATE_MAX,
    SALARY_OTP_RATE_WINDOW,
    SALARY_OTP_TTL_SECONDS,
    consume_salary_otp_attempt,
    delete_salary_otp,
    get_existing_salary_otp,
    get_salary_grant,
    get_salary_lockout,
    get_salary_otp_rate,
    incr_salary_otp_rate,
    revoke_salary_grant,
    set_salary_grant,
    set_salary_lockout,
    set_salary_otp,
)
from app.utils.response import ErrorResponse, SuccessResponse


# ---------------------------------------------------------------------------
# OTP / grant lifecycle
# ---------------------------------------------------------------------------


async def request_salary_otp(*, current_user: dict, scope: str = "all") -> SuccessResponse | ErrorResponse:
    user = current_user.data if hasattr(current_user, "data") else current_user
    if not user:
        return ErrorResponse(code=401, message="Authentication required.", success=False)

    user_id = user.get("employee_id")
    email = user.get("email")
    name = user.get("short_name") or user.get("first_name") or "User"

    if not user_id or not email:
        return ErrorResponse(
            code=400,
            message="Your account does not have an email on file; cannot send OTP.",
            success=False,
        )

    # Hard lockout takes precedence
    lockout = await get_salary_lockout(user_id)
    if lockout > 0:
        return ErrorResponse(
            code=429,
            message=f"Too many failed attempts. Try again in {lockout} seconds.",
            success=False,
        )

    # If there's already an in-flight OTP, do NOT email a fresh one — just
    # tell the caller how long until they can retry.
    existing = await get_existing_salary_otp(user_id)
    if existing:
        return SuccessResponse(
            code=200,
            message="An OTP was already sent. Please check your email.",
            data={
                "otp_sent": False,
                "retry_after_seconds": existing["ttl"],
                "expires_in": existing["ttl"],
            },
            success=True,
        )

    # Sliding-window rate limit on the OTP REQUEST itself
    current_count = await get_salary_otp_rate(user_id)
    if current_count >= SALARY_OTP_RATE_MAX:
        return ErrorResponse(
            code=429,
            message=(
                f"OTP request limit reached ({SALARY_OTP_RATE_MAX} per "
                f"{SALARY_OTP_RATE_WINDOW // 60} minutes). Try again later."
            ),
            success=False,
        )

    # Generate, persist (hashed), then send.
    otp_plain = generate_otp(6)
    otp_h = hash_otp(otp_plain)
    request_id = secrets.token_hex(8)

    await set_salary_otp(user_id, otp_h, scope=scope, request_id=request_id)
    await incr_salary_otp_rate(user_id)

    subject, html = salary_otp_template(
        viewer_name=name,
        otp=otp_plain,
        expires_in_minutes=SALARY_OTP_TTL_SECONDS // 60,
    )
    
    try:
        sent = send_email(to_email=email, to_name=name, subject=subject, html_content=html)
    except Exception as exc:
        # Roll back the OTP record so the user can retry without burning a slot.
        await delete_salary_otp(user_id)
        return ErrorResponse(
            code=500,
            message=f"Failed to send OTP email: {exc}",
            success=False,
        )

    if not sent:
        # Brevo rejected the request (e.g. unverified sender, blocked recipient,
        # content policy). Roll back so the caller can retry; see server logs
        # for the Brevo status/body.
        await delete_salary_otp(user_id)
        return ErrorResponse(
            code=502,
            message="Failed to send OTP email. Please try again or contact support.",
            success=False,
        )

    return SuccessResponse(
        code=200,
        message="OTP sent to your registered email.",
        data={"otp_sent": True, "expires_in": SALARY_OTP_TTL_SECONDS},
        success=True,
    )


async def verify_salary_otp(*, current_user: dict, otp: str) -> SuccessResponse | ErrorResponse:
    user = current_user.data if hasattr(current_user, "data") else current_user
    if not user:
        return ErrorResponse(code=401, message="Authentication required.", success=False)
    user_id = user.get("employee_id")
    if not user_id:
        return ErrorResponse(code=400, message="Invalid user context.", success=False)

    lockout = await get_salary_lockout(user_id)
    if lockout > 0:
        return ErrorResponse(
            code=429,
            message=f"Too many failed attempts. Try again in {lockout} seconds.",
            success=False,
        )

    record = await get_existing_salary_otp(user_id)
    if not record:
        return ErrorResponse(
            code=400,
            message="OTP expired or not requested. Please request a new one.",
            success=False,
        )

    if not verify_otp(otp, record["hash"]):
        attempts = await consume_salary_otp_attempt(user_id) or 0
        remaining = max(SALARY_OTP_MAX_ATTEMPTS - attempts, 0)
        if attempts >= SALARY_OTP_MAX_ATTEMPTS:
            await delete_salary_otp(user_id)
            await set_salary_lockout(user_id)
            return ErrorResponse(
                code=429,
                message="Too many incorrect attempts. Account locked for 15 minutes.",
                success=False,
            )
        return ErrorResponse(
            code=400,
            message=f"Incorrect OTP. {remaining} attempt(s) remaining.",
            success=False,
        )

    # Success — burn the OTP, issue a grant.
    await delete_salary_otp(user_id)
    grant = await set_salary_grant(
        user_id, scope=record.get("scope", "all"), request_id=record.get("request_id", "")
    )
    return SuccessResponse(
        code=200,
        message="Salary view unlocked.",
        data={
            "verified": True,
            "scope": grant["scope"],
            "expires_in": SALARY_GRANT_TTL_SECONDS,
        },
        success=True,
    )


async def get_salary_grant_status(*, current_user: dict) -> SuccessResponse:
    user = current_user.data if hasattr(current_user, "data") else current_user
    user_id = (user or {}).get("employee_id")
    grant = await get_salary_grant(user_id) if user_id else None
    return SuccessResponse(
        code=200,
        message="Grant status fetched.",
        data={
            "active": grant is not None,
            "expires_in": grant["ttl"] if grant else 0,
            "scope": grant["scope"] if grant else None,
        },
        success=True,
    )


async def revoke_current_salary_grant(*, current_user: dict) -> SuccessResponse:
    user = current_user.data if hasattr(current_user, "data") else current_user
    user_id = (user or {}).get("employee_id")
    if user_id:
        await revoke_salary_grant(user_id)
    return SuccessResponse(
        code=200, message="Salary view grant revoked.", data={"revoked": True}, success=True
    )


# ---------------------------------------------------------------------------
# Salary masking / decryption helpers used by the employee list endpoint
# ---------------------------------------------------------------------------

_MASK = "********"


def _masked_salary_block() -> dict:
    return {"monthly_ctc": _MASK, "currency": _MASK}


def _absent_salary_block(currency: str = "INR") -> dict:
    return {"monthly_ctc": None, "currency": currency}


def _bulk_fetch_active_salaries(
    *, salary_db: Session, employee_ids: Iterable[int]
) -> dict[int, EmployeeSalary]:
    ids = [eid for eid in employee_ids if eid is not None]
    if not ids:
        return {}
    rows = (
        salary_db.query(EmployeeSalary)
        .filter(EmployeeSalary.employee_id.in_(ids))
        .filter(EmployeeSalary.is_active == 1)
        .all()
    )
    return {r.employee_id: r for r in rows}


def _decrypt_salary_block(record: EmployeeSalary, encryption_service) -> dict:
    """Decrypt one salary record and return `{monthly_ctc: <float>}`.

    The monthly CTC is stored pre-aggregated and encrypted in
    `ctc_monthly_enc`, so we just decrypt that field directly.
    """
    dek = encryption_service.unwrap_dek(record.dek_wrapped)

    try:
        monthly_ctc = float(encryption_service.decrypt_field(record.ctc_monthly_enc, dek))
    except Exception:
        monthly_ctc = 0.0

    return {"monthly_ctc": round(monthly_ctc, 2), "currency": record.currency}


async def enrich_employees_with_salary(
    *,
    response_data: dict,
    salary_db: Session | None,
    current_user: dict,
) -> dict:
    """Attach a `salary` block to every employee in `response_data['employees']`.

    Masked unless the caller has an active grant in Redis. If `salary_db` is
    None (e.g. salary DB not configured), every employee gets `{present: false}`.

    This function does not touch the cached payload; it is intended to be run
    AFTER cache hit/miss so plaintext is never persisted to the cache.
    """
    employees = (response_data or {}).get("employees") or []
    if not employees:
        return response_data

    user = current_user.data if hasattr(current_user, "data") else current_user
    user_id = (user or {}).get("employee_id")
    grant = await get_salary_grant(user_id) if user_id else None
    grant_active = grant is not None

    # If salary DB isn't wired up, mask pre-verify, null post-verify.
    if salary_db is None:
        block = _absent_salary_block() if grant_active else _masked_salary_block()
        for emp in employees:
            emp["salary"] = block
        response_data["salary_visible"] = grant_active
        if grant_active and grant is not None:
            response_data["salary_grant_expires_in"] = grant.get("ttl", 0)
        return response_data

    employee_ids = [emp.get("employee_id") for emp in employees]
    salaries = _bulk_fetch_active_salaries(salary_db=salary_db, employee_ids=employee_ids)

    encryption_service = get_encryption_service() if (grant_active and salaries) else None

    for emp in employees:
        record = salaries.get(emp.get("employee_id"))
        if not grant_active:
            # Pre-verification: mask uniformly so callers can't enumerate
            # which employees have a salary on file vs. which don't.
            emp["salary"] = _masked_salary_block()
            continue
        if record is None:
            # Post-verification: be honest — no salary on file.
            emp["salary"] = _absent_salary_block()
            continue
        try:
            emp["salary"] = _decrypt_salary_block(record, encryption_service)
        except Exception:
            # Don't blow up the whole list if KMS hiccups for one row.
            emp["salary"] = _absent_salary_block(record.currency)

    response_data["salary_visible"] = grant_active
    if grant_active and grant is not None:
        response_data["salary_grant_expires_in"] = grant.get("ttl", 0)
    return response_data


# ---------------------------------------------------------------------------
# Full salary detail (used by `GET /employee/{id}`)
# ---------------------------------------------------------------------------

# Map DB component_type -> output key on the response payload.
_ALLOWANCE_TYPE_TO_KEY = {
    "BASIC": "basic",
    "HRA": "hra",
    "CONVEYANCE": "conv_allowance",
    "MEDICAL": "medical_allowance",
    "OTHER": "other_allowances",
    "STATUTORY_BONUS": "statutory_bonus",
}

_EMPLOYER_DEDUCTION_TYPE_TO_KEY = {
    "PF": "pf",
    "PF_ADMIN": "pf_admin_charges",
    "ESIC": "esic",
    "INSURANCE": "insurance",
    "LWF": "lwf",
}

_EMPLOYEE_DEDUCTION_TYPE_TO_KEY = {
    "PF": "pf",
    "ESIC": "esic",
    "TDS": "tds",
    "LWF": "lwf",
    "PTAX": "professional_tax",
}


def _empty_full_salary_block(currency: str = "INR") -> dict:
    """Shape used when no active salary record exists (post-verify)."""
    return {
        "basic": 0,
        "hra": 0,
        "conv_allowance": 0,
        "medical_allowance": 0,
        "other_allowances": 0,
        "statutory_bonus": 0,
        "gross_salary": 0,
        "employer_deduction": {k: 0 for k in _EMPLOYER_DEDUCTION_TYPE_TO_KEY.values()},
        "employer_total_deduction": 0,
        "employee_deduction": {k: 0 for k in _EMPLOYEE_DEDUCTION_TYPE_TO_KEY.values()},
        "employee_total_deduction": 0,
        "net_take_home": 0,
        "monthly_ctc": 0,
        "annual_ctc": 0,
        "currency": currency,
        "remarks": None,
        "effective_from": None,
        "effective_to": None,
    }


def _masked_full_salary_block() -> dict:
    """Shape returned when caller has no active salary-view grant."""
    return {
        "basic": _MASK,
        "hra": _MASK,
        "conv_allowance": _MASK,
        "medical_allowance": _MASK,
        "other_allowances": _MASK,
        "statutory_bonus": _MASK,
        "gross_salary": _MASK,
        "employer_deduction": {k: _MASK for k in _EMPLOYER_DEDUCTION_TYPE_TO_KEY.values()},
        "employer_total_deduction": _MASK,
        "employee_deduction": {k: _MASK for k in _EMPLOYEE_DEDUCTION_TYPE_TO_KEY.values()},
        "employee_total_deduction": _MASK,
        "net_take_home": _MASK,
        "monthly_ctc": _MASK,
        "annual_ctc": _MASK,
        "currency": _MASK,
        "remarks": _MASK,
        "effective_from": _MASK,
        "effective_to": _MASK,
    }


def _decrypt_full_salary_block(
    *,
    record: EmployeeSalary,
    allowances: list[SalaryAllowance],
    deductions: list[SalaryDeduction],
    encryption_service,
) -> dict:
    """Decrypt every component of a salary record into the full output shape."""
    dek = encryption_service.unwrap_dek(record.dek_wrapped)

    def _dec_amount(blob: bytes | None) -> float:
        if blob is None:
            return 0.0
        try:
            return round(float(encryption_service.decrypt_field(blob, dek)), 2)
        except Exception:
            return 0.0

    block = _empty_full_salary_block(record.currency)

    # Allowances
    for row in allowances:
        key = _ALLOWANCE_TYPE_TO_KEY.get(row.component_type)
        if key:
            block[key] = _dec_amount(row.amount_enc)

    # Deductions split by category
    for row in deductions:
        if row.deduction_category == "EMPLOYER":
            key = _EMPLOYER_DEDUCTION_TYPE_TO_KEY.get(row.component_type)
            if key:
                block["employer_deduction"][key] = _dec_amount(row.amount_enc)
        elif row.deduction_category == "EMPLOYEE":
            key = _EMPLOYEE_DEDUCTION_TYPE_TO_KEY.get(row.component_type)
            if key:
                block["employee_deduction"][key] = _dec_amount(row.amount_enc)

    # Totals (from the master record)
    block["gross_salary"] = _dec_amount(record.gross_salary_enc)
    block["employer_total_deduction"] = _dec_amount(record.employer_deductions_total_enc)
    block["employee_total_deduction"] = _dec_amount(record.employee_deductions_total_enc)
    block["net_take_home"] = _dec_amount(record.take_home_enc)
    block["monthly_ctc"] = _dec_amount(record.ctc_monthly_enc)
    block["annual_ctc"] = _dec_amount(record.ctc_annual_enc)

    # Remarks (encrypted text, may be None)
    if record.remarks_enc is not None:
        try:
            block["remarks"] = encryption_service.decrypt_field(record.remarks_enc, dek)
        except Exception:
            block["remarks"] = None

    block["effective_from"] = (
        record.effective_from
    )
    block["effective_to"] = (
        record.effective_to
    )

    return block


async def get_full_salary_for_employee(
    *,
    employee_id: int,
    salary_db: Session | None,
    current_user: dict,
) -> dict:
    """Return the detailed salary block for a single employee.

    - Caller must have an active salary-view grant (OTP-verified). If not,
      the entire block is masked with `********`.
    - If the caller has a grant but no active salary record exists for the
      employee, returns the empty/zeroed shape.
    """
    user = current_user.data if hasattr(current_user, "data") else current_user
    user_id = (user or {}).get("employee_id")
    grant = await get_salary_grant(user_id) if user_id else None
    grant_active = grant is not None

    if not grant_active:
        return _masked_full_salary_block()

    if salary_db is None:
        return _empty_full_salary_block()

    record = (
        salary_db.query(EmployeeSalary)
        .filter(EmployeeSalary.employee_id == employee_id)
        .filter(EmployeeSalary.is_active == 1)
        .first()
    )
    if record is None:
        return _empty_full_salary_block()

    allowances = (
        salary_db.query(SalaryAllowance)
        .filter(SalaryAllowance.salary_id == record.id)
        .all()
    )
    deductions = (
        salary_db.query(SalaryDeduction)
        .filter(SalaryDeduction.salary_id == record.id)
        .all()
    )

    try:
        return _decrypt_full_salary_block(
            record=record,
            allowances=allowances,
            deductions=deductions,
            encryption_service=get_encryption_service(),
        )
    except Exception:
        return _empty_full_salary_block(record.currency)
