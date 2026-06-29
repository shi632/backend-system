"""
One-time OAuth handshake with Zoho Books.

Flow:
1. Frontend hits GET /vendor/zoho/auth-url → backend returns Zoho's auth URL
2. Frontend redirects user to that URL (or opens popup)
3. User authorizes in Zoho → Zoho redirects to ZOHO_REDIRECT_URI?code=...
4. Frontend (or the redirect_uri page) calls GET /vendor/zoho/callback?code=...
5. This module exchanges the code → refresh_token + access_token
6. refresh_token is stored in zoho_credentials table for all future syncs

After this one-time setup, POST /vendor/sync/zoho works without any further OAuth.
"""

from urllib.parse import urlencode

import requests
from sqlalchemy.orm import Session

from app.config import (
    ZOHO_CLIENT_ID,
    ZOHO_CLIENT_SECRET,
    ZOHO_ORGANIZATION_ID,
    ZOHO_REDIRECT_URI,
)
from app.crud.vendors.zoho.client import ZOHO_ACCOUNTS_DOMAIN
from app.models.model import ZohoCredential
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id

# Scopes required for everything we use:
#   contacts.*       → vendor sync
#   bills.*          → create / read bills
#   vendorpayments.READ → vendor detail's transaction list (payments)
#   expenses.READ    → vendor detail's transaction list (expenses)
#   vendorcredits.READ → vendor detail's transaction list (credit notes)
#   settings.READ    → chart of accounts (Subcontractor account_id lookup)
ZOHO_SCOPES = "ZohoBooks.fullaccess.all"

def get_auth_url():
    """
    Build the Zoho OAuth authorization URL the user must visit in their browser.
    Returns the full URL — frontend should redirect the user here.
    """
    if not all([ZOHO_CLIENT_ID, ZOHO_REDIRECT_URI]):
        return ErrorResponse(
            code=500,
            message="Zoho OAuth not configured. Set ZOHO_CLIENT_ID and ZOHO_REDIRECT_URI in env.",
        )

    params = {
        "scope": ZOHO_SCOPES,
        "client_id": ZOHO_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": ZOHO_REDIRECT_URI,
        "access_type": "offline",  # required to receive a refresh_token
        "prompt": "consent",
    }
    auth_url = f"{ZOHO_ACCOUNTS_DOMAIN}/oauth/v2/auth?{urlencode(params)}"
    return SuccessResponse(
        code=200,
        message="Open this URL to authorize Zoho. After authorization, Zoho will "
        "redirect to your redirect_uri with ?code=... — pass that code to "
        "GET /vendor/zoho/callback.",
        data={"auth_url": auth_url, "redirect_uri": ZOHO_REDIRECT_URI},
    )


def handle_callback(*, code: str, employees_db: Session, current_user: dict):
    """
    Exchange the auth code for refresh_token + access_token, then persist
    the refresh_token to zoho_credentials. Marks any older active row inactive
    so only the latest credential is used.
    """
    if not all(
        [ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, ZOHO_REDIRECT_URI, ZOHO_ORGANIZATION_ID]
    ):
        return ErrorResponse(
            code=500,
            message="Zoho config missing. Set ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, "
            "ZOHO_REDIRECT_URI, ZOHO_ORGANIZATION_ID in your env file.",
        )

    if not code:
        return ErrorResponse(code=400, message="Auth code is required.")

    # Exchange code → refresh_token + access_token
    url = f"{ZOHO_ACCOUNTS_DOMAIN}/oauth/v2/token"
    params = {
        "code": code,
        "client_id": ZOHO_CLIENT_ID,
        "client_secret": ZOHO_CLIENT_SECRET,
        "redirect_uri": ZOHO_REDIRECT_URI,
        "grant_type": "authorization_code",
    }
    try:
        resp = requests.post(url, params=params, timeout=30)
    except requests.RequestException as e:
        return ErrorResponse(
            code=502, message=f"Network error talking to Zoho: {e}"
        )

    if resp.status_code != 200:
        return ErrorResponse(
            code=resp.status_code,
            message=f"Zoho token exchange failed: {resp.text}",
        )

    data = resp.json()
    refresh_token = data.get("refresh_token")
    api_domain = data.get("api_domain")

    if not refresh_token:
        # Common cause: code already used, expired (10 min), or scope mismatch.
        return ErrorResponse(
            code=400,
            message=(
                "Zoho did not return a refresh_token. The code may be expired or "
                "already used. Generate a fresh code from /vendor/zoho/auth-url. "
                f"Zoho response: {data}"
            ),
        )

    # Deactivate any previous credential rows
    employees_db.query(ZohoCredential).filter(ZohoCredential.is_active == 1).update(
        {"is_active": 0}
    )

    new_id = generate_random_digit_id(employees_db)
    cred = ZohoCredential(
        id=new_id,
        organization_id=ZOHO_ORGANIZATION_ID,
        refresh_token=refresh_token,
        api_domain=api_domain,
        connected_by=current_user["employee_id"],
        is_active=1,
    )
    employees_db.add(cred)
    employees_db.commit()

    return SuccessResponse(
        code=200,
        message="Zoho connected successfully. You can now click Sync Zoho.",
        data={"credential_id": new_id, "api_domain": api_domain},
    )


def get_connection_status(employees_db: Session):
    """For the UI to know whether the Zoho OAuth connect is already done."""
    cred = (
        employees_db.query(ZohoCredential)
        .filter(ZohoCredential.is_active == 1)
        .order_by(ZohoCredential.id.desc())
        .first()
    )
    if not cred:
        return SuccessResponse(
            code=200,
            message="Zoho is not connected.",
            data={"connected": False},
        )
    return SuccessResponse(
        code=200,
        message="Zoho is connected.",
        data={
            "connected": True,
            "organization_id": cred.organization_id,
            "api_domain": cred.api_domain,
            "connected_at": cred.created_at,
        },
    )


def disconnect(*, employees_db: Session, current_user: dict):
    """
    Disconnect Zoho integration.

    Steps:
      1. Find the currently active ZohoCredential row (if any).
      2. Best-effort revoke the refresh_token at Zoho (/oauth/v2/token/revoke).
         Network/HTTP failures here are non-fatal — we still deactivate locally
         so the UI can re-connect cleanly.
      3. Mark all active credential rows as is_active = 0 so subsequent calls
         to `get_zoho_client()` raise "Complete the OAuth connect flow first".
    """
    active_creds = (
        employees_db.query(ZohoCredential)
        .filter(ZohoCredential.is_active == 1)
        .all()
    )

    if not active_creds:
        return SuccessResponse(
            code=200,
            message="Zoho is already disconnected.",
            data={"connected": False, "revoked_count": 0},
        )

    # Best-effort revoke at Zoho. Iterate every active row in case multiple
    # exist (defensive — handle_callback normally keeps just one).
    revoke_url = f"{ZOHO_ACCOUNTS_DOMAIN}/oauth/v2/token/revoke"
    revoked_count = 0
    revoke_errors = []
    for cred in active_creds:
        token = cred.refresh_token
        if not token:
            continue
        try:
            resp = requests.post(
                revoke_url, params={"token": token}, timeout=15
            )
            if resp.status_code == 200:
                revoked_count += 1
            else:
                revoke_errors.append(
                    f"cred_id={cred.id} status={resp.status_code} body={resp.text[:200]}"
                )
        except requests.RequestException as e:
            revoke_errors.append(f"cred_id={cred.id} error={e}")

    # Always deactivate locally, even if remote revoke failed.
    employees_db.query(ZohoCredential).filter(
        ZohoCredential.is_active == 1
    ).update({"is_active": 0})
    employees_db.commit()

    return SuccessResponse(
        code=200,
        message="Zoho disconnected successfully.",
        data={
            "connected": False,
            "revoked_count": revoked_count,
            "deactivated_count": len(active_creds),
            "disconnected_by": current_user.get("employee_id"),
            "revoke_warnings": revoke_errors or None,
        },
    )
