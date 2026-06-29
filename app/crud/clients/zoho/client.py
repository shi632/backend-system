"""
Zoho Books HTTP client — customers (contact_type=customer).

Reuses the same refresh_token stored in zoho_credentials by the vendor
OAuth flow. No separate OAuth handshake for clients — one Zoho connection
serves both vendor sync and customer sync.
"""

import requests
from sqlalchemy.orm import Session

from app.config import (
    ZOHO_ACCOUNTS_DOMAIN,
    ZOHO_API_DOMAIN,
    ZOHO_CLIENT_ID,
    ZOHO_CLIENT_SECRET,
    ZOHO_ORGANIZATION_ID,
)
from app.models.model import ZohoCredential


class ZohoCustomersClient:
    """
    Stateless-ish client for the customers slice of Zoho Books.
    Pulls the latest active refresh_token from zoho_credentials and
    exchanges it for an access_token on every instantiation.
    """

    def __init__(self, employees_db: Session):
        if not all([ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, ZOHO_ORGANIZATION_ID]):
            raise RuntimeError(
                "Zoho config missing. Set ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, "
                "ZOHO_ORGANIZATION_ID in your env file."
            )

        cred = (
            employees_db.query(ZohoCredential)
            .filter(ZohoCredential.is_active == 1)
            .order_by(ZohoCredential.id.desc())
            .first()
        )
        if not cred:
            raise RuntimeError(
                "No active Zoho credential found. "
                "Complete the OAuth connect flow first: "
                "GET /vendor/zoho/auth-url then GET /vendor/zoho/callback?code=..."
            )

        self.refresh_token = cred.refresh_token
        self.organization_id = ZOHO_ORGANIZATION_ID
        self.api_domain = cred.api_domain or ZOHO_API_DOMAIN
        self.access_token = self._refresh_access_token()

    def _refresh_access_token(self) -> str:
        url = f"{ZOHO_ACCOUNTS_DOMAIN}/oauth/v2/token"
        params = {
            "refresh_token": self.refresh_token,
            "client_id": ZOHO_CLIENT_ID,
            "client_secret": ZOHO_CLIENT_SECRET,
            "grant_type": "refresh_token",
        }
        resp = requests.post(url, params=params, timeout=30)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho token refresh failed (HTTP {resp.status_code}): {resp.text}"
            )
        data = resp.json()
        access_token = data.get("access_token")
        if not access_token:
            raise RuntimeError(f"Zoho token refresh returned no access_token: {data}")
        return access_token

    def _headers(self) -> dict:
        return {"Authorization": f"Zoho-oauthtoken {self.access_token}"}

    def list_customers(self, page: int = 1, per_page: int = 200) -> dict:
        """
        GET /contacts?contact_type=customer — paginated list.

        `filter_by=Status.All` so INACTIVE customers come through too (Zoho
        defaults to active-only). The sync mirrors each contact's `status`
        onto WFMS is_active, so we must see the inactive ones to mark them
        inactive in WFMS.
        """
        url = f"{self.api_domain}/books/v3/contacts"
        params = {
            "organization_id": self.organization_id,
            "contact_type": "customer",
            "filter_by": "Status.All",
            "page": page,
            "per_page": per_page,
        }
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_customers failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def get_customer(self, contact_id: str) -> dict:
        """GET /contacts/{id} — full payload with addresses, contact_persons, etc."""
        url = f"{self.api_domain}/books/v3/contacts/{contact_id}"
        params = {"organization_id": self.organization_id}
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho get_customer({contact_id}) failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()
