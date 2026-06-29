"""
Inventory module helpers.

- `is_role_allowed_for_inventory` — role gate used across inventory mutations.
  Same set as bills/trips (pm/ops/finance/admin).
- `compute_stock_status` — derive StockStatus code from a (current, threshold) pair.
- `bulk_stock_balances` — single grouped query that returns the live current
  stock + last_in_at for many (item, project, site) tuples at once. The Stock
  Register list uses this to avoid an N+1 over item_movements.
"""

from datetime import date as _date, timedelta
from decimal import Decimal
from typing import Dict, Iterable, Tuple

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.crud.inventory.constants import ItemMovementType, StockStatus
from app.models.model import (
    InventoryItem,
    InventoryItemMovement,
    InventoryItemSiteAssignment,
)


def is_role_allowed_for_inventory(current_user) -> bool:
    """pm / ops / finance / admin can mutate inventory. Mirrors bills/trips."""
    if not isinstance(current_user, dict):
        return False
    role = str(current_user.get("role", "")).strip().lower()
    return role in {"pm", "ops", "finance", "admin"}


def compute_stock_status(current_stock, min_threshold) -> int:
    """
    Three-state status — see StockStatus docstring for the rules.
    Items with no threshold default to IN_STOCK (we can't compute Low Stock
    without a reorder point).
    """
    try:
        current = Decimal(str(current_stock or 0))
    except Exception:
        current = Decimal(0)

    if current <= 0:
        return StockStatus.OUT_OF_STOCK

    if min_threshold is None:
        return StockStatus.IN_STOCK

    try:
        threshold = Decimal(str(min_threshold))
    except Exception:
        return StockStatus.IN_STOCK

    if current <= threshold:
        return StockStatus.LOW_STOCK
    return StockStatus.IN_STOCK


def bulk_consumed_per_item(
    projects_db: Session, item_ids: Iterable[int]
) -> Dict[int, float]:
    """
    Total OUT quantity per item across the entire ledger.
    Used by GET /inventory to compute real-time in_stock = stock_on_hand − consumed.
    """
    item_ids = list(item_ids)
    if not item_ids:
        return {}
    rows = (
        projects_db.query(
            InventoryItemMovement.item_id,
            func.coalesce(func.sum(InventoryItemMovement.quantity), 0).label("total_out"),
        )
        .filter(
            InventoryItemMovement.item_id.in_(item_ids),
            InventoryItemMovement.movement_type == ItemMovementType.OUT,
        )
        .group_by(InventoryItemMovement.item_id)
        .all()
    )
    return {r.item_id: float(r.total_out or 0) for r in rows}


def compute_inventory_stats(projects_db: Session) -> dict:
    """
    Top-bar KPI tiles shared by Stock Register AND Movement Log.

    All values are real-time:
      - total_skus           = COUNT(active items)
      - low_or_out_of_stock  = items where live in_stock <= min_threshold OR live in_stock == 0
      - total_stock_value    = SUM( live_in_stock × unit_cost )  where live_in_stock = stock_on_hand − consumed
      - out_this_week        = SUM(OUT.quantity) over last 7 days
    """
    active_items = (
        projects_db.query(InventoryItem)
        .filter(InventoryItem.is_active == 1)
        .all()
    )

    total_skus = len(active_items)
    item_ids = [i.id for i in active_items]

    # Real-time stock = stock_on_hand − total OUT (per item)
    consumed_by_item = bulk_consumed_per_item(projects_db, item_ids)

    # Per-item threshold comes from the (single active) assignment row.
    threshold_rows = (
        projects_db.query(
            InventoryItemSiteAssignment.item_id,
            InventoryItemSiteAssignment.min_stock_threshold,
        )
        .filter(
            InventoryItemSiteAssignment.item_id.in_(item_ids),
            InventoryItemSiteAssignment.is_active == 1,
        )
        .all()
    ) if item_ids else []
    threshold_by_item = {
        r.item_id: (float(r.min_stock_threshold) if r.min_stock_threshold is not None else None)
        for r in threshold_rows
    }

    total_stock_value = 0.0
    low_or_out = 0
    for item in active_items:
        live = float(item.stock_on_hand or 0) - consumed_by_item.get(item.id, 0.0)
        total_stock_value += live * float(item.unit_cost or 0)
        threshold = threshold_by_item.get(item.id)
        status = compute_stock_status(live, threshold)
        if status in (StockStatus.LOW_STOCK, StockStatus.OUT_OF_STOCK):
            low_or_out += 1
    total_stock_value = round(total_stock_value, 2)

    week_ago = _date.today() - timedelta(days=7)
    out_this_week_value = (
        projects_db.query(func.coalesce(func.sum(InventoryItemMovement.quantity), 0))
        .filter(
            InventoryItemMovement.movement_type == ItemMovementType.OUT,
            InventoryItemMovement.movement_date >= week_ago,
        )
        .scalar()
    )
    out_this_week = float(out_this_week_value or 0)

    return {
        "total_skus": total_skus,
        "low_or_out_of_stock": low_or_out,
        "total_stock_value": total_stock_value,
        "out_this_week": out_this_week,
    }


def bulk_stock_balances(
    projects_db: Session,
    keys: Iterable[Tuple[int, int, int]],
) -> Dict[Tuple[int, int, int], dict]:
    """
    Compute current_stock and last_in_at for many (item_id, project_id, site_id)
    keys in a single grouped query. Returns a dict keyed by the tuple.

    current_stock = SUM(IN.qty) − SUM(OUT.qty)
    last_in_at    = MAX(movement_date) WHERE movement_type = IN
    """
    keys = list(keys)
    if not keys:
        return {}

    item_ids = {k[0] for k in keys}
    project_ids = {k[1] for k in keys}
    site_ids = {k[2] for k in keys}

    qty_signed = case(
        (InventoryItemMovement.movement_type == ItemMovementType.IN, InventoryItemMovement.quantity),
        else_=-InventoryItemMovement.quantity,
    )
    last_in_expr = func.max(
        case(
            (InventoryItemMovement.movement_type == ItemMovementType.IN, InventoryItemMovement.movement_date),
            else_=None,
        )
    )

    rows = (
        projects_db.query(
            InventoryItemMovement.item_id,
            InventoryItemMovement.project_id,
            InventoryItemMovement.site_id,
            func.coalesce(func.sum(qty_signed), 0).label("current_stock"),
            last_in_expr.label("last_in_at"),
        )
        .filter(
            InventoryItemMovement.item_id.in_(item_ids),
            InventoryItemMovement.project_id.in_(project_ids),
            InventoryItemMovement.site_id.in_(site_ids),
        )
        .group_by(
            InventoryItemMovement.item_id,
            InventoryItemMovement.project_id,
            InventoryItemMovement.site_id,
        )
        .all()
    )

    result: Dict[Tuple[int, int, int], dict] = {}
    for r in rows:
        result[(r.item_id, r.project_id, r.site_id)] = {
            "current_stock": float(r.current_stock or 0),
            "last_in_at": r.last_in_at,
        }
    return result
