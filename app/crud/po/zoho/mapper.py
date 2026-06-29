"""
Mapping helpers for Zoho Sales Order → WFMS PurchaseOrder.

Concepts on the Zoho side:
- Sales Order has a `customer_id` (first-class header field) → WFMS client
- "End Customer" reporting tag option → WFMS project
- "Location" reporting tag option → WFMS circle (prefix-extracted from
  the option name; see resolve_circle_id docstring)
- "Onaqt sync = yes" reporting tag → eligibility filter

The mapper has NO database access. All resolution happens against
pre-fetched lookup dicts passed in by the orchestrator (see sync.py),
which keeps the per-SO inner loop O(1).
"""

from datetime import datetime
from typing import Optional


# Reporting tag names on the Zoho side. Matched case-insensitively.
PROJECT_TAG_NAME = "End Customer"
# WFMS circle is resolved from Zoho's "Location" tag. Each option's name
# follows the convention "<CIRCLE_CODE>-<location_name>" (e.g. PB-patiala,
# CHD-chandigarh). The prefix before the hyphen IS the circle code.
LOCATION_TAG_NAME = "Location"
LOCATION_CIRCLE_CODE_MAX_LEN = 3
ONAQT_SYNC_TAG_NAME = "onaqt sync"
ONAQT_SYNC_TAG_VALUE = "yes"


def _collect_tags(container: dict) -> list[dict]:
    """Pull either 'reporting_tags' or 'tags' off any dict (defensive)."""
    return container.get("reporting_tags") or container.get("tags") or []


def _tag_lookup(zoho_so: dict) -> dict[str, dict]:
    """
    Build a {tag_name_lower: tag_dict} index from a SO's reporting_tags.
    Reads tags from BOTH the SO header AND every line item — Zoho's UI
    lets directors attach tags at either level, so we accept both.
    Header tags take precedence over line-item tags for the same tag_name.
    """
    index: dict[str, dict] = {}

    # Line-item tags first (lower priority — header can overwrite).
    for li in zoho_so.get("line_items") or []:
        for tag in _collect_tags(li):
            name = (tag.get("tag_name") or "").strip().lower()
            if name and name not in index:
                index[name] = tag

    # Header tags overwrite line-item tags on conflict.
    for tag in _collect_tags(zoho_so):
        name = (tag.get("tag_name") or "").strip().lower()
        if name:
            index[name] = tag

    return index


def should_sync_so(zoho_so: dict) -> bool:
    """True iff this SO carries reporting tag 'Onaqt sync = yes'."""
    tag = _tag_lookup(zoho_so).get(ONAQT_SYNC_TAG_NAME)
    if not tag:
        return False
    value = (tag.get("tag_option_name") or "").strip().lower()
    return value == ONAQT_SYNC_TAG_VALUE


def get_project_tag(zoho_so: dict) -> Optional[dict]:
    """Pull the 'End Customer' reporting tag dict from this SO, or None."""
    return _tag_lookup(zoho_so).get(PROJECT_TAG_NAME.lower())


def get_location_tag(zoho_so: dict) -> Optional[dict]:
    """Pull the 'Location' reporting tag dict from this SO, or None."""
    return _tag_lookup(zoho_so).get(LOCATION_TAG_NAME.lower())


def _extract_circle_code(location_option_name: str) -> Optional[str]:
    """
    Pull the circle code out of a Zoho Location tag option name.

    Convention: option name is "<CODE>-<location>" — e.g. "PB-patiala",
    "CHD-chandigarh". The CODE before the first hyphen IS the circle
    code (case-insensitive match against WFMS circles.code).

    Rules:
      - Split on the FIRST hyphen — everything before it is the prefix.
      - If there's no hyphen, treat the whole value as the prefix.
      - Prefix must be 1-3 characters (LOCATION_CIRCLE_CODE_MAX_LEN).
      - Whitespace is trimmed.
      - Returns None for any invalid input (empty, too long, blank prefix).

    The caller maps the prefix to a WFMS circle id via the circle lookup.
    """
    if not location_option_name:
        return None
    prefix = location_option_name.split("-", 1)[0].strip()
    if not prefix or len(prefix) > LOCATION_CIRCLE_CODE_MAX_LEN:
        return None
    return prefix


def _extract_location_name(location_option_name: str) -> Optional[str]:
    """
    Pull the location part out of a Zoho Location tag option name.

    Convention "<CODE>-<location>": everything AFTER the first hyphen is the
    location name — e.g. "PB-patiala" → "patiala", "CHD-chandigarh" →
    "chandigarh", "PB-new-delhi" → "new-delhi" (only the first hyphen splits
    code from location). Returns None when there's no hyphen or nothing
    follows it (then the caller falls back to the Zoho address city).
    """
    if not location_option_name or "-" not in location_option_name:
        return None
    after = location_option_name.split("-", 1)[1].strip()
    return after or None


def get_location_name(zoho_so: dict) -> Optional[str]:
    """
    The location name (part after the hyphen) from the SO/PO's 'Location'
    reporting tag, or None if the tag is absent / malformed. This is what
    fills the WFMS purchase_orders.location column.
    """
    tag = get_location_tag(zoho_so)
    if not tag:
        return None
    return _extract_location_name((tag.get("tag_option_name") or "").strip())


def _parse_iso_date(val):
    """Zoho returns dates as 'YYYY-MM-DD' strings or empty. Return date or None."""
    if not val:
        return None
    if isinstance(val, str):
        try:
            return datetime.strptime(val[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    return val


def _read_zoho_total(zoho_doc: dict) -> Optional[float]:
    """
    Pull the pre-tax document total off a Zoho SO or PO.

    Prefers `sub_total` (line-item sum BEFORE taxes — matches the figures
    director enters as rates × qty). Falls back to `total` (grand total
    incl. taxes) if sub_total isn't present.

    Returns None for genuinely blank docs (or non-numeric values) so the
    assign-types-activities endpoint can distinguish "no Zoho value to
    validate against" from "Zoho says ₹0".
    """
    raw = zoho_doc.get("sub_total")
    if raw is None or raw == "":
        raw = zoho_doc.get("total")
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _sum_line_item_quantity(zoho_so: dict) -> Optional[int]:
    """
    Total quantity for the WFMS PO = sum of every line item's quantity.

    Director enters the real per-line quantity on the placeholder item
    (or on multiple lines if the SO has more than one). Falls back to
    the SO's top-level salesorder.quantity (which Zoho auto-sums) if
    line_items is missing for some reason.
    """
    line_items = zoho_so.get("line_items") or []
    if line_items:
        total = 0
        for li in line_items:
            try:
                total += int(float(li.get("quantity") or 0))
            except (TypeError, ValueError):
                continue
        return total or None
    try:
        return int(float(zoho_so.get("quantity") or 0)) or None
    except (TypeError, ValueError):
        return None


def _to_number(val):
    """Coerce a Zoho numeric (str/num/blank) to float, or None."""
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def map_line_items(zoho_doc: dict) -> list[dict]:
    """
    Extract per-line-item data from a Zoho Sales Order OR Purchase Order.

    Both document types share the same line_items shape:
      line_item_id, item_id, name, description, quantity, rate, item_total.

    Returns one dict per line carrying the columns the `po_line_items`
    table stores (NOT id / purchase_order_id / is_active — the sync caller
    fills those). Empty list if the doc has no line items.

    `amount` prefers `item_total` (pre-tax line total = rate × quantity);
    falls back to `amount` if a payload variant uses that key instead.
    """
    out: list[dict] = []
    for li in zoho_doc.get("line_items") or []:
        line_item_id = li.get("line_item_id")
        item_id = li.get("item_id")
        out.append(
            {
                "zoho_line_item_id": (
                    str(line_item_id) if line_item_id not in (None, "") else None
                ),
                "zoho_item_id": str(item_id) if item_id not in (None, "") else None,
                "item_name": (li.get("name") or li.get("item_name") or "").strip()
                or None,
                "description": (li.get("description") or "").strip() or None,
                "quantity": _to_number(li.get("quantity")),
                "rate": _to_number(li.get("rate")),
                "amount": _to_number(
                    li.get("item_total")
                    if li.get("item_total") is not None
                    else li.get("amount")
                ),
            }
        )
    return out


def map_so_header_fields(zoho_so: dict) -> dict:
    """
    Build the column dict for a WFMS `purchase_orders` row from a Zoho SO.

    Returns ONLY the columns sync writes — NOT id, NOT client_id/project_id
    (resolved separately by the caller), NOT created_by (filled from
    current_user), NOT is_active.

    po_number := salesorder_number (per agreed contract: director keeps
    WFMS po_number identical to Zoho salesorder_number, so one column
    holds the value on both sides).

    quantity := sum of line_items[*].quantity (director fills the real
    quantity on the placeholder line item in Zoho).
    """
    return {
        "po_number": (zoho_so.get("salesorder_number") or "").strip(),
        "po_date": _parse_iso_date(zoho_so.get("date")),
        "valid_from": _parse_iso_date(zoho_so.get("date")),
        "valid_to": _parse_iso_date(
            zoho_so.get("shipment_date") or zoho_so.get("expected_shipment_date")
        ),
        "quantity": _sum_line_item_quantity(zoho_so),
        # Location = the part after the hyphen in the 'Location' tag option
        # (e.g. 'PB-patiala' → 'patiala'). Falls back to the Zoho address
        # city only if the tag is missing/malformed.
        "location": get_location_name(zoho_so)
        or (zoho_so.get("delivery_address", {}) or {}).get("city")
        or (zoho_so.get("shipping_address", {}) or {}).get("city"),
        "zoho_salesorder_id": zoho_so.get("salesorder_id"),
        "zoho_total_amount": _read_zoho_total(zoho_so),
        "zoho_synced_at": datetime.utcnow(),
    }


def map_po_header_fields(zoho_po: dict) -> dict:
    """
    Build the column dict for a WFMS `purchase_orders` row (vendor side)
    from a Zoho Purchase Order.

    Mirrors map_so_header_fields but for Zoho POs:
      po_number              := purchaseorder_number
      zoho_purchaseorder_id  := purchaseorder_id

    Date fields:
      po_date / valid_from := date (PO creation date in Zoho)
      valid_to             := delivery_date / expected_delivery_date

    Quantity is summed from line items (director fills real quantity on
    the placeholder line item the same way as SOs).
    """
    return {
        "po_number": (zoho_po.get("purchaseorder_number") or "").strip(),
        "po_date": _parse_iso_date(zoho_po.get("date")),
        "valid_from": _parse_iso_date(zoho_po.get("date")),
        "valid_to": _parse_iso_date(
            zoho_po.get("delivery_date") or zoho_po.get("expected_delivery_date")
        ),
        "quantity": _sum_line_item_quantity(zoho_po),
        # Location = the part after the hyphen in the 'Location' tag option
        # (e.g. 'PB-patiala' → 'patiala'). Falls back to the Zoho address
        # city only if the tag is missing/malformed.
        "location": get_location_name(zoho_po)
        or (zoho_po.get("delivery_address", {}) or {}).get("city")
        or (zoho_po.get("shipping_address", {}) or {}).get("city"),
        "zoho_purchaseorder_id": zoho_po.get("purchaseorder_id"),
        "zoho_total_amount": _read_zoho_total(zoho_po),
        "zoho_synced_at": datetime.utcnow(),
    }


def resolve_vendor_id(
    zoho_po: dict, vendor_lookup_by_zoho_contact_id: dict[str, int]
) -> tuple[Optional[int], Optional[str]]:
    """
    Resolve WFMS vendor_id from the Zoho PO's vendor_id field.

    vendor_lookup_by_zoho_contact_id: {zoho_contact_id (str): wfms_vendor_id}
    (pre-fetched once per sync run from vendors.zoho_contact_id).

    Returns (vendor_id_or_None, error_message_or_None).
    """
    zoho_vendor_id = zoho_po.get("vendor_id")
    if not zoho_vendor_id:
        return None, "Zoho PO has no vendor_id."
    vendor_id = vendor_lookup_by_zoho_contact_id.get(str(zoho_vendor_id))
    if not vendor_id:
        return None, (
            f"Vendor '{zoho_po.get('vendor_name') or zoho_vendor_id}' "
            f"(zoho_contact_id={zoho_vendor_id}) is not yet linked in WFMS. "
            f"Run vendor sync first."
        )
    return vendor_id, None


def resolve_client_id(
    zoho_so: dict, client_lookup_by_zoho_contact_id: dict[str, int]
) -> tuple[Optional[int], Optional[str]]:
    """
    Resolve WFMS client_id from the SO's customer_id.

    client_lookup_by_zoho_contact_id: {zoho_contact_id: wfms_client_id}
    (pre-fetched once per sync run).

    Returns (client_id_or_None, error_message_or_None).
    """
    zoho_customer_id = zoho_so.get("customer_id")
    if not zoho_customer_id:
        return None, "Zoho SO has no customer_id."
    client_id = client_lookup_by_zoho_contact_id.get(str(zoho_customer_id))
    if not client_id:
        return None, (
            f"Customer '{zoho_so.get('customer_name') or zoho_customer_id}' "
            f"(zoho_contact_id={zoho_customer_id}) is not yet linked in WFMS. "
            f"Run client sync first."
        )
    return client_id, None


def resolve_project_id(
    zoho_so: dict, project_lookup_by_zoho_tag_option_id: dict[str, int]
) -> tuple[Optional[int], Optional[str]]:
    """
    Resolve WFMS project_id from the SO's 'End Customer' reporting tag.

    project_lookup_by_zoho_tag_option_id: {zoho_tag_option_id: wfms_project_id}

    Match order:
      1. Real Zoho tag_option_id (e.g. '3835624000000136023')
      2. Synthetic 'name::<lowercased option name>' (e.g. 'name::jio_4g')

    The synthetic fallback exists because /settings/tags degrades to CSV
    under Advanced Reporting Tags and doesn't return real option ids, so
    project sync stores synthetic 'name::xxx' ids. SOs DO return real ids,
    so we need both lookup keys to bridge them.
    """
    tag = get_project_tag(zoho_so)
    if not tag:
        return None, (
            f"Zoho SO has no '{PROJECT_TAG_NAME}' reporting tag. "
            f"Add it on the SO in Zoho Books."
        )
    option_id = tag.get("tag_option_id")
    option_name = (tag.get("tag_option_name") or "").strip()

    if option_id:
        project_id = project_lookup_by_zoho_tag_option_id.get(str(option_id))
        if project_id:
            return project_id, None

    if option_name:
        synthetic = f"name::{option_name.lower()}"
        project_id = project_lookup_by_zoho_tag_option_id.get(synthetic)
        if project_id:
            return project_id, None

    return None, (
        f"Project tag '{option_name}' (zoho_tag_option_id={option_id}) "
        f"is not yet linked in WFMS. Run project sync first."
    )


def resolve_circle_id(
    zoho_so: dict, circle_lookup_by_code_or_name: dict[str, int]
) -> tuple[Optional[int], Optional[str]]:
    """
    Resolve WFMS circle_id from the SO/PO's 'Location' reporting tag.

    Convention: each Location tag option name follows the format
    "<CIRCLE_CODE>-<location_name>" (e.g. "PB-patiala", "CHD-chandigarh").
    The CODE part — case-insensitive, 1-3 letters before the first hyphen —
    is matched against WFMS circles.code. Everything after the hyphen
    (the location name) is ignored at the WFMS layer.

    circle_lookup_by_code_or_name: {lowercased(code|name): wfms_circle_id}
    Matches by code first (HP, HR, MH, PB, CHD) then by full name.

    Circles are NOT synced from Zoho — director maintains the WFMS circles
    table; Zoho's Location tag prefixes must align with circles.code.
    """
    tag = get_location_tag(zoho_so)
    if not tag:
        return None, (
            f"Zoho document has no '{LOCATION_TAG_NAME}' reporting tag. "
            f"Add it on the SO/PO in Zoho Books."
        )
    option_name = (tag.get("tag_option_name") or "").strip()
    if not option_name:
        return None, f"'{LOCATION_TAG_NAME}' tag has no option name."

    circle_code = _extract_circle_code(option_name)
    if not circle_code:
        return None, (
            f"Location '{option_name}' doesn't follow the expected "
            f"'<CIRCLE_CODE>-<location>' format (the prefix before '-' must "
            f"be 1-{LOCATION_CIRCLE_CODE_MAX_LEN} characters). Fix the Zoho tag option."
        )

    circle_id = circle_lookup_by_code_or_name.get(circle_code.lower())
    if not circle_id:
        return None, (
            f"Circle code '{circle_code}' (from Location '{option_name}') "
            f"doesn't match any WFMS circle code. Add the circle in WFMS or "
            f"fix the Zoho tag option."
        )
    return circle_id, None
