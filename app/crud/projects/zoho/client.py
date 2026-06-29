"""
Zoho Books HTTP client — reporting tags.

Projects in WFMS map to **reporting-tag options** under a parent tag
named (by convention) "End Customer". Tag definitions are read from
`GET /settings/tags`.

Reuses the same OAuth credential as vendor + customer sync. No separate
connect flow.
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


class ZohoTagsClient:
    """
    Stateless-ish client for the reporting-tags slice of Zoho Books.
    Refreshes its access_token from the latest active credential on init.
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

    def list_tags(self) -> dict:
        """
        GET /settings/tags — returns every reporting tag in the org along
        with its options. Single call, no pagination.

        Response shape:
            {
              "reporting_tags": [
                {
                  "tag_id": "...",
                  "tag_name": "End Customer",
                  "tag_options": [
                    { "tag_option_id": "...", "tag_option_name": "ATS-JK-HFCL-IPMPLS" },
                    ...
                  ]
                },
                ...
              ]
            }

        Note: this endpoint stops working once "Advanced Reporting Tags" is
        enabled in the Zoho org. Don't enable that feature without first
        updating this client to use /settings/advancedreportingtags.
        """
        url = f"{self.api_domain}/books/v3/settings/tags"
        params = {"organization_id": self.organization_id}
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho list_tags failed (HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()

    def get_tag_detail(self, tag_id: str) -> dict:
        """
        GET /settings/tags/{tag_id} — single reporting tag with its FULL
        option detail. Unlike the list endpoint (which degrades to a CSV
        string of option names under Advanced Reporting Tags), the detail
        endpoint typically returns tag_options as structured dicts that
        include per-option id + active/inactive status.
        """
        url = f"{self.api_domain}/books/v3/settings/tags/{tag_id}"
        params = {"organization_id": self.organization_id}
        resp = requests.get(url, params=params, headers=self._headers(), timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Zoho get_tag_detail({tag_id}) failed "
                f"(HTTP {resp.status_code}): {resp.text}"
            )
        return resp.json()
