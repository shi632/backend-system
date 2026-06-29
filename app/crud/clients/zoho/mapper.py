"""
Convert a Zoho Books customer contact payload → WFMS clients row dict.

WFMS Client columns (required): company_name, display_name, gst_number,
state, address. Optional: alternate_address.

The mapper does NOT set id or added_by — those are set by the sync caller
(id on insert; added_by from current_user). It DOES set is_active, mirrored
from Zoho's per-contact `status` ('active' → 1, 'inactive' → 0).
"""

from datetime import datetime


def _is_active_from_status(status) -> int:
    """Zoho contact status is 'active' / 'inactive'. Map to our 1/0 SmallInt."""
    return 1 if str(status or "").strip().lower() == "active" else 0


def _first_nonempty(*vals) -> str | None:
    for v in vals:
        if v is None:
            continue
        s = str(v).strip()
        if s:
            return s
    return None


def map_client_fields(zoho_contact: dict) -> dict:
    """
    Build the column dict for the clients table from a Zoho customer payload.

    Field map:
      contact_name / company_name → company_name (NOT NULL)
      contact_name                → display_name (NOT NULL)
      gst_no                      → gst_number  (NOT NULL — caller must pre-filter)
      billing_address.state       → state       (NOT NULL — falls back to place_of_contact)
      billing_address (joined)    → address     (NOT NULL — falls back to a placeholder)
      shipping_address (joined)   → alternate_address
    """
    billing = zoho_contact.get("billing_address") or {}
    shipping = zoho_contact.get("shipping_address") or {}

    company_name = _first_nonempty(
        zoho_contact.get("company_name"),
        zoho_contact.get("contact_name"),
    ) or "Unnamed"

    display_name = _first_nonempty(
        zoho_contact.get("contact_name"),
        zoho_contact.get("company_name"),
    ) or "Unnamed"

    gst_number = (zoho_contact.get("gst_no") or "").strip().upper()

    state = _first_nonempty(
        billing.get("state"),
        zoho_contact.get("place_of_contact"),
    ) or "Unknown"

    address = _join_address(billing) or _join_address(shipping) or "Address not provided"
    alternate_address = _join_address(shipping) if billing else None
    # If billing and shipping are identical, don't duplicate
    if alternate_address and alternate_address == address:
        alternate_address = None

    return {
        "company_name": company_name,
        "display_name": display_name,
        "gst_number": gst_number,
        "state": state,
        "address": address,
        "alternate_address": alternate_address,
        "zoho_contact_id": zoho_contact.get("contact_id"),
        # Mirror Zoho's status — inactive customers land/stay is_active=0.
        "is_active": _is_active_from_status(zoho_contact.get("status")),
        "zoho_synced_at": datetime.utcnow(),
    }


def _join_address(addr: dict) -> str | None:
    """Flatten Zoho address dict into a single-line string. Empty → None."""
    if not addr:
        return None
    parts = [
        addr.get("attention"),
        addr.get("address"),
        addr.get("street2"),
        addr.get("city"),
        addr.get("state"),
        addr.get("zip"),
        addr.get("country"),
    ]
    cleaned = [str(p).strip() for p in parts if p and str(p).strip()]
    if not cleaned:
        return None
    return ", ".join(cleaned)
