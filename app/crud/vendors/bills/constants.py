"""
Vendor bill status constants.

Bill statuses are derived from Zoho's bill `status` string. We keep 3 codes:
  1 = UNPAID          — bill exists on Zoho, unpaid (zoho status: open / overdue)
  2 = PAID            — bill fully paid             (zoho status: paid)
  3 = PARTIALLY_PAID  — partial payment received    (zoho status: partially_paid)

Bills in any other Zoho status (draft, pending_approval, void, etc.) keep
their raw zoho_status string locally but DON'T get a numeric code — they
won't appear in any of the 3 status filters. Voided/deleted bills are
soft-deleted (is_active=0) and never returned.
"""

from typing import Optional


class VendorBillStatus:
    """Status codes for vendor_bills.status — derived from Zoho's bill status."""

    UNPAID = 1
    PAID = 2
    PARTIALLY_PAID = 3

    LABELS = {
        UNPAID: "Unpaid",
        PAID: "Paid",
        PARTIALLY_PAID: "Partially Paid",
    }

    # Zoho status string → our int code. Anything else → None.
    ZOHO_STATUS_TO_CODE = {
        "open": UNPAID,
        "overdue": UNPAID,
        "paid": PAID,
        "partially_paid": PARTIALLY_PAID,
    }

    # Reverse — int code → Zoho status strings (used in DB filters).
    CODE_TO_ZOHO_STATUSES = {
        UNPAID: ["open", "overdue"],
        PAID: ["paid"],
        PARTIALLY_PAID: ["partially_paid"],
    }

    @classmethod
    def code_from_zoho(cls, zoho_status) -> Optional[int]:
        """Map a Zoho bill status string to our int code (or None)."""
        if not zoho_status:
            return None
        return cls.ZOHO_STATUS_TO_CODE.get(str(zoho_status).strip().lower())

    @classmethod
    def block(cls, zoho_status) -> Optional[dict]:
        """
        Standardized response block: { code, label }.
        For unmapped Zoho statuses, returns code=None with the raw label
        (e.g. {code: None, label: "Draft"}).
        """
        if zoho_status is None:
            return None
        code = cls.code_from_zoho(zoho_status)
        if code is not None:
            return {"code": code, "label": cls.LABELS[code]}
        return {
            "code": None,
            "label": str(zoho_status).replace("_", " ").title(),
        }

    @classmethod
    def resolve_csv(cls, csv_value) -> list:
        """Parse a CSV of int codes into valid bill status codes. Drops unknowns."""
        if not csv_value:
            return []
        out = []
        for part in str(csv_value).split(","):
            token = part.strip()
            if not token:
                continue
            try:
                code = int(token)
                if code in cls.LABELS:
                    out.append(code)
            except ValueError:
                continue
        return out
