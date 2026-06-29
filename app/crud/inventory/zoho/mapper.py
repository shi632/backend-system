"""
Pure function that converts a Zoho Books item payload → our DB row dict.

The Zoho /items response shape (only fields we use):
{
  "item": {
    "item_id": "460000000038080",
    "name": "GI Tower Bolt Set M20",
    "sku": "CI-BLT-020",
    "unit": "Set",
    "rate": 240.0,
    "purchase_rate": 240.0,
    "description": "...",
    "status": "active",
    "item_type": "inventory" | "sales_and_purchases" | ...,
    ...
  }
}

We do NOT pull a category from Zoho — categories are a local concern
(see app.crud.inventory.constants.ItemCategory) and are assigned via
POST /inventory/{id}/category after the item lands in our DB.
"""

from datetime import datetime
from typing import Any


def _safe_float(val) -> float:
    """Zoho sometimes sends rate as string '240.00'. Coerce to float; 0 on bad input."""
    if val is None or val == "":
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _is_active_from_status(status: Any) -> int:
    """Zoho item status is 'active' / 'inactive'. Map to our 1/0 SmallInt."""
    return 1 if str(status or "").strip().lower() == "active" else 0


def _coa_meta(account_id: str | None, coa_lookup: dict) -> dict:
    """
    Resolve a Zoho account_id against the pre-fetched Chart-of-Accounts
    lookup. Returns {'type': ..., 'code': ...} (either may be None).
    Empty dict if account_id is missing or not in the COA.
    """
    if not account_id:
        return {}
    return coa_lookup.get(str(account_id)) or {}


def map_item_fields(zoho_item: dict, coa_lookup: dict | None = None) -> dict:
    """
    Build the column dict for the inventory_items table from a Zoho item payload.

    Does NOT include: id, category_code, added_by, created_at — those are
    set by the sync caller (id on insert; category_code is a local overlay
    that sync NEVER overwrites).

    Stock fields (`stock_on_hand`, `available_stock`, `stock_value_zoho`) come
    straight from Zoho's items API when inventory tracking is enabled on the
    item. For non-inventory items (Service type, or Goods without tracking)
    Zoho omits these fields → we default to 0.

    GL account fields:
      - account_id / account_name come straight off the Zoho item payload
      - account_type / account_code come from `coa_lookup` — a pre-built
        {account_id: {'type': ..., 'code': ...}} dict the sync caller fetches
        once per run from /chartofaccounts. Passing coa_lookup=None leaves
        type/code as NULL (degrades gracefully if COA fetch failed).
    """
    coa_lookup = coa_lookup or {}

    # Prefer purchase_rate for stock value math; fall back to rate if Zoho
    # only set the sale rate.
    cost = _safe_float(zoho_item.get("purchase_rate")) or _safe_float(zoho_item.get("rate"))

    # item_type tells whether Zoho inventory tracking is on. When it's
    # 'inventory', the item carries an inventory account + live stock.
    item_type = (zoho_item.get("item_type") or "").strip().lower() or None
    track_inventory = 1 if item_type == "inventory" else 0

    sales_id = zoho_item.get("account_id") or None
    purchase_id = zoho_item.get("purchase_account_id") or None
    inventory_id = zoho_item.get("inventory_account_id") or None

    sales_meta = _coa_meta(sales_id, coa_lookup)
    purchase_meta = _coa_meta(purchase_id, coa_lookup)
    inventory_meta = _coa_meta(inventory_id, coa_lookup)

    return {
        "zoho_item_id": zoho_item.get("item_id"),
        "name": zoho_item.get("name") or "Unnamed Item",
        "sku": zoho_item.get("sku") or None,
        # 'goods' or 'service' — whether this is a physical good or a service item.
        "product_type": (zoho_item.get("product_type") or "").strip().lower() or None,
        # item_type ('inventory'/'sales'/...) + derived tracking flag.
        "item_type": item_type,
        "track_inventory": track_inventory,
        "unit": zoho_item.get("unit") or None,
        "unit_cost": cost,
        "stock_on_hand": _safe_float(zoho_item.get("stock_on_hand")),
        "available_stock": _safe_float(zoho_item.get("available_stock")),
        # Zoho only returns this on inventory-tracked items; leave NULL otherwise
        # so the API response can decide whether to fall back to stock_on_hand × unit_cost.
        "stock_value_zoho": (
            _safe_float(zoho_item.get("stock_value"))
            if zoho_item.get("stock_value") not in (None, "")
            else None
        ),
        "description": zoho_item.get("description") or None,
        "is_active": _is_active_from_status(zoho_item.get("status")),
        # Chart-of-Accounts refs from Zoho — see InventoryItem model docs.
        # id/name come from the item itself; type/code from the COA lookup.
        "sales_account_id": sales_id,
        "sales_account_name": zoho_item.get("account_name") or None,
        "sales_account_type": sales_meta.get("type"),
        "sales_account_code": sales_meta.get("code"),
        "purchase_account_id": purchase_id,
        "purchase_account_name": zoho_item.get("purchase_account_name") or None,
        "purchase_account_type": purchase_meta.get("type"),
        "purchase_account_code": purchase_meta.get("code"),
        "inventory_account_id": inventory_id,
        "inventory_account_name": zoho_item.get("inventory_account_name") or None,
        "inventory_account_type": inventory_meta.get("type"),
        "inventory_account_code": inventory_meta.get("code"),
        "last_synced_at": datetime.utcnow(),
    }
