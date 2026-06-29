"""
Zoho Books HTTP client — Sales Orders.

WFMS calls them "Purchase Orders". On Zoho's side they're "Sales Orders".
Each Zoho Sales Order maps 1:1 to a WFMS PurchaseOrder row.

Reuses the same refresh_token stored in zoho_credentials by the vendor
OAuth flow. No separate OAuth handshake for POs — one Zoho connection
serves vendor + customer + project + inventory + PO sync.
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


class ZohoSalesOrdersClient:
    """
    Stateless-ish client for the sales-orders slice of Zoho Books.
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

    def list_salesorders(self, page: int = 1, per_page: int = 200) -> dict:
        """
        GET /salesorders — paginated list.

        Returns basic fields only (salesorder_id, salesorder_number,
        customer_id, customer_name, date, status, total). reporting_tags
        are NOT included on the list endpoint — call get_salesorder() for
        each one to read tags.
        """
        url = f"{self.api_domain}/books/v3/salesorders"
        params = {
            "organization_id": self.organization_id,
            "page": page,
            "per_page": per_page,
        }
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_salesorders failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def get_salesorder(self, salesorder_id: str) -> dict:
        """
        GET /salesorders/{id} — full payload including reporting_tags,
        line_items, custom_fields, etc. One round-trip per SO.
        """
        url = f"{self.api_domain}/books/v3/salesorders/{salesorder_id}"
        params = {"organization_id": self.organization_id}
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho get_salesorder({salesorder_id}) failed "
                f"(HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()
