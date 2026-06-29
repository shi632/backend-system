"""
Pure functions that convert Zoho Books contact payload → our DB row dicts.

The Zoho /contacts/{id} response shape (only fields we use):
{
  "contact": {
    "contact_id": "460000000038080",
    "contact_name": "Sharma Infra",
    "company_name": "Sharma Infra Pvt Ltd",
    "contact_type": "vendor",
    "salutation": "Mr.",
    "first_name": "Rajan",
    "last_name": "Sharma",
    "email": "rajan@sharmainfra.com",
    "phone": "9876543210",
    "mobile": "9876543210",
    "language_code": "en",
    "gst_no": "06AABCS1429B1ZM",
    "gst_treatment": "business_gst",
    "place_of_contact": "HR",
    "is_msme_registered": true,
    "msme_no": "...",
    "tax_id": "...",            // TDS tax id at vendor level
    "tax_name": "...",
    "tax_percentage": 10.0,
    "currency_code": "INR",
    "payment_terms": 30,
    "payment_terms_label": "Net 30",
    "ap_account_id": "...",
    "ap_account_name": "Accounts Payable",
    "opening_balance_amount": 0,
    "outstanding_payable_amount": 85000,
    "vendor_status": "active",
    "notes": "...",
    "billing_address": {...},
    "shipping_address": {...},
    "contact_persons": [...],
    "bank_details": [...]
  }
}
"""

from datetime import datetime


def _to_int_bool(val) -> int:
    """Zoho returns true/false; we store 0/1 SmallInts."""
    if val is True or val == 1 or val == "true":
        return 1
    return 0


def _safe_float(val):
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _safe_int(val):
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def map_vendor_fields(zoho_contact: dict) -> dict:
    """
    Build the column dict for the vendors table from a Zoho contact payload.
    Does NOT include id, vendor_code, vendor_type_id, status, added_by — those
    are set by the sync caller (id/vendor_code on insert; overlay fields are
    preserved on update and never overwritten by sync).
    """
    return {
        "zoho_contact_id": zoho_contact.get("contact_id"),
        # primary contact
        "salutation": zoho_contact.get("salutation") or None,
        "first_name": zoho_contact.get("first_name") or None,
        "last_name": zoho_contact.get("last_name") or None,
        "company_name": zoho_contact.get("company_name") or None,
        "display_name": zoho_contact.get("contact_name") or zoho_contact.get("company_name") or "Unnamed Vendor",
        # contact info
        "email": zoho_contact.get("email") or None,
        "work_phone": zoho_contact.get("phone") or None,
        "mobile": zoho_contact.get("mobile") or None,
        "vendor_language": zoho_contact.get("language_code") or None,
        # tax / compliance
        "pan_number": zoho_contact.get("pan_no") or None,
        "gst_number": zoho_contact.get("gst_no") or None,
        "gst_treatment": zoho_contact.get("gst_treatment") or None,
        "place_of_contact": zoho_contact.get("place_of_contact") or None,
        "is_msme_registered": _to_int_bool(zoho_contact.get("is_msme_registered")),
        "msme_number": zoho_contact.get("msme_no") or None,
        "tds_tax_id": zoho_contact.get("tax_id") or None,
        "tds_tax_name": zoho_contact.get("tax_name") or None,
        "tds_percentage": _safe_float(zoho_contact.get("tax_percentage")),
        # financial
        "currency": zoho_contact.get("currency_code") or "INR",
        "payment_terms": zoho_contact.get("payment_terms_label") or None,
        "payment_terms_days": _safe_int(zoho_contact.get("payment_terms")),
        "accounts_payable_id": zoho_contact.get("ap_account_id") or None,
        "accounts_payable_name": zoho_contact.get("ap_account_name") or None,
        "opening_balance": _safe_float(zoho_contact.get("opening_balance_amount")) or 0,
        "outstanding_payable_amount": _safe_float(
            zoho_contact.get("outstanding_payable_amount")
        )
        or 0,
        # misc
        "remarks": zoho_contact.get("notes") or None,
        # sync metadata
        "zoho_synced_at": datetime.utcnow(),
    }


def map_contact_persons(zoho_contact: dict) -> list[dict]:
    """Build rows for vendor_contact_persons from contact_persons[] array."""
    persons = zoho_contact.get("contact_persons") or []
    rows = []
    for p in persons:
        rows.append(
            {
                "zoho_contact_person_id": p.get("contact_person_id"),
                "salutation": p.get("salutation") or None,
                "first_name": p.get("first_name") or None,
                "last_name": p.get("last_name") or None,
                "email": p.get("email") or None,
                "work_phone": p.get("phone") or None,
                "mobile": p.get("mobile") or None,
                "designation": p.get("designation") or None,
                "is_primary": _to_int_bool(p.get("is_primary_contact")),
            }
        )
    return rows


def map_addresses(zoho_contact: dict) -> list[dict]:
    """
    Build rows for vendor_addresses from billing_address + shipping_address.
    address_type: 1=Billing, 2=Shipping.
    """
    rows = []
    for key, kind in [("billing_address", 1), ("shipping_address", 2)]:
        addr = zoho_contact.get(key) or {}
        # Skip empty / blank addresses
        if not any(addr.get(f) for f in ("address", "street2", "city", "state", "country", "zip")):
            continue
        rows.append(
            {
                "address_type": kind,
                "attention": addr.get("attention") or None,
                "address_line_1": addr.get("address") or None,
                "address_line_2": addr.get("street2") or None,
                "city": addr.get("city") or None,
                "state": addr.get("state") or None,
                "state_code": addr.get("state_code") or None,
                "country": addr.get("country") or None,
                "zip_code": addr.get("zip") or None,
                "phone": addr.get("phone") or None,
                "fax": addr.get("fax") or None,
            }
        )
    return rows


def map_bank_accounts(zoho_contact: dict) -> list[dict]:
    """Build rows for vendor_bank_accounts from bank_details[] array."""
    banks = zoho_contact.get("bank_details") or zoho_contact.get("banks") or []
    rows = []
    for i, b in enumerate(banks):
        rows.append(
            {
                "beneficiary_name": b.get("beneficiary_name") or b.get("account_name") or None,
                "account_number": b.get("account_number") or None,
                "ifsc_code": b.get("ifsc") or b.get("ifsc_code") or None,
                "bank_name": b.get("bank_name") or None,
                "branch": b.get("branch") or None,
                "account_type": b.get("account_type") or None,
                # First bank in the array is treated as primary unless Zoho marks otherwise
                "is_primary": _to_int_bool(b.get("is_primary")) if "is_primary" in b else (1 if i == 0 else 0),
            }
        )
    return rows
