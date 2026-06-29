"""
Minimal Zoho Books HTTP client.

No caching — fresh access_token is obtained from the refresh_token on every
client instantiation. The refresh_token is loaded from the zoho_credentials
table (latest is_active=1 row).

The 4 env vars used here:
- ZOHO_CLIENT_ID
- ZOHO_CLIENT_SECRET
- ZOHO_ORGANIZATION_ID
- ZOHO_REDIRECT_URI
Region domains (zohoapis.in / accounts.zoho.in) are hardcoded for India.
"""

import requests
from sqlalchemy.orm import Session

from app.config import (
    ZOHO_CLIENT_ID,
    ZOHO_CLIENT_SECRET,
    ZOHO_ORGANIZATION_ID,
)
from app.models.model import ZohoCredential

# India region — change here if you ever switch to another Zoho data center.
ZOHO_API_DOMAIN = "https://www.zohoapis.in"
ZOHO_ACCOUNTS_DOMAIN = "https://accounts.zoho.in"


class ZohoBooksClient:
    """
    Stateless-ish client.
    Creates a fresh access_token on init by exchanging the latest stored
    refresh_token via the OAuth refresh-token grant.
    """

    def __init__(self, employees_db: Session):
        if not all([ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, ZOHO_ORGANIZATION_ID]):
            raise RuntimeError(
                "Zoho config missing. Set ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, "
                "ZOHO_ORGANIZATION_ID in your env file."
            )

        # Fetch the latest active stored credential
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
        """Exchange refresh_token → access_token (1-hour TTL, not cached)."""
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

    def list_vendors(self, page: int = 1, per_page: int = 200) -> dict:
        """
        GET /contacts?contact_type=vendor — paginated.
        Returns the raw Zoho list-response JSON (contains 'contacts' + 'page_context').
        """
        url = f"{self.api_domain}/books/v3/contacts"
        params = {
            "organization_id": self.organization_id,
            "contact_type": "vendor",
            "page": page,
            "per_page": per_page,
        }
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_vendors failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def get_vendor(self, contact_id: str) -> dict:
        """GET /contacts/{id} — full payload with nested arrays (contact_persons, addresses, bank_details)."""
        url = f"{self.api_domain}/books/v3/contacts/{contact_id}"
        params = {"organization_id": self.organization_id}
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho get_vendor({contact_id}) failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    # ── Bills ──

    def create_bill(self, payload: dict) -> dict:
        """
        POST /bills — create a new bill on Zoho Books.
        payload mirrors the New Bill form: vendor_id, bill_number, date,
        due_date, line_items[], notes, etc. No tax sent — user adds GST on
        Zoho later (per ops decision).
        """
        url = f"{self.api_domain}/books/v3/bills"
        params = {"organization_id": self.organization_id}
        resp = requests.post(
            url,
            params=params,
            json=payload,
            headers=self._headers(),
            timeout=60,
        )
        if resp.status_code not in (200, 201):
            raise RuntimeError(
                f"Zoho create_bill failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def get_bill(self, bill_id: str) -> dict:
        """GET /bills/{id} — full payload with line_items, payments, totals."""
        url = f"{self.api_domain}/books/v3/bills/{bill_id}"
        params = {"organization_id": self.organization_id}
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho get_bill({bill_id}) failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def list_chart_of_accounts(
        self,
        filter_by: str | None = None,
    ) -> dict:
        """
        GET /chartofaccounts — returns every account in the Zoho org's chart
        of accounts. Use this to look up the Subcontractor account_id once,
        then put it in the env file as ZOHO_SUBCONTRACTOR_ACCOUNT_ID.

        Pass filter_by='AccountType.Expense' to narrow the list (Subcontractor
        is typically classified as an expense account).
        """
        url = f"{self.api_domain}/books/v3/chartofaccounts"
        params: dict = {"organization_id": self.organization_id}
        if filter_by:
            params["filter_by"] = filter_by
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_chart_of_accounts failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def list_bills(
        self,
        page: int = 1,
        per_page: int = 200,
        last_modified_time: str | None = None,
    ) -> dict:
        """
        GET /bills — paginated list. Pass last_modified_time (ISO-8601) to
        only fetch bills modified after that timestamp (incremental sync).
        """
        url = f"{self.api_domain}/books/v3/bills"
        params: dict = {
            "organization_id": self.organization_id,
            "page": page,
            "per_page": per_page,
        }
        if last_modified_time:
            params["last_modified_time"] = last_modified_time
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_bills failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    # ── Vendor Payments / Expenses / Vendor Credits (read-only, used by vendor detail) ──

    def list_vendor_payments(
        self, vendor_id: str, page: int = 1, per_page: int = 200
    ) -> dict:
        """
        GET /vendorpayments?vendor_id=... — every payment recorded against
        this vendor. Each payment carries `payment_mode` (NEFT / Cash / etc),
        amount, date, reference_number.
        """
        url = f"{self.api_domain}/books/v3/vendorpayments"
        params = {
            "organization_id": self.organization_id,
            "vendor_id": vendor_id,
            "page": page,
            "per_page": per_page,
        }
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_vendor_payments failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def list_expenses(
        self, vendor_id: str, page: int = 1, per_page: int = 200
    ) -> dict:
        """GET /expenses?vendor_id=... — vendor-tagged expenses only."""
        url = f"{self.api_domain}/books/v3/expenses"
        params = {
            "organization_id": self.organization_id,
            "vendor_id": vendor_id,
            "page": page,
            "per_page": per_page,
        }
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_expenses failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def list_vendor_credits(
        self, vendor_id: str, page: int = 1, per_page: int = 200
    ) -> dict:
        """GET /vendorcredits?vendor_id=... — credit notes for this vendor."""
        url = f"{self.api_domain}/books/v3/vendorcredits"
        params = {
            "organization_id": self.organization_id,
            "vendor_id": vendor_id,
            "page": page,
            "per_page": per_page,
        }
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_vendor_credits failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    # ── Items (Inventory module) ──

    def list_items(self, page: int = 1, per_page: int = 200) -> dict:
        """
        GET /items — paginated list of Zoho line items.
        Returns the raw Zoho list-response JSON (contains 'items' + 'page_context').
        """
        url = f"{self.api_domain}/books/v3/items"
        params = {
            "organization_id": self.organization_id,
            "page": page,
            "per_page": per_page,
        }
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_items failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def get_item(self, item_id: str) -> dict:
        """GET /items/{id} — single Zoho item (full detail)."""
        url = f"{self.api_domain}/books/v3/items/{item_id}"
        params = {"organization_id": self.organization_id}
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho get_item({item_id}) failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()
