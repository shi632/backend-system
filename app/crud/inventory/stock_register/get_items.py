"""
GET /inventory — Stock Register list.

One row per item. Each row carries the column set the screen renders.
All numbers are computed at query time — nothing about stock is stored
as a counter.

Top-bar stats (4 KPI tiles) come back via the shared helper.

Field map → screen column:
  sku                  → SKU
  name                 → ITEM NAME
  category             → CATEGORY
  unit                 → UNIT
  in_stock             → IN STOCK     (Zoho stock_on_hand − consumed)
  min_stock            → MIN STOCK    (tightest threshold across assigned projects)
  unit_cost            → UNIT COST
  stock_value          → STOCK VALUE  (in_stock × unit_cost)
  last_in_at           → LAST IN      (last sync timestamp)
  projects[]           → PROJECT      (every project the item is assigned to)
  zoho_synced          → ZOHO
  stock_status         → STATUS       (worst status across assigned projects)
"""

from typing import Dict, List

from sqlalchemy.orm import Session

from app.crud.inventory.constants import ItemCategory, StockStatus
from app.crud.inventory.helpers import (
    bulk_consumed_per_item,
    compute_inventory_stats,
    compute_stock_status,
)
from app.models.model import (
    InventoryItem,
    InventoryItemSiteAssignment,
    Project,
)
from app.utils.response import SuccessResponse
from app.utils.utils import search_filter


def get_inventory_items(
    *,
    projects_db: Session,
    filters: dict,
):
    """
    List inventory items with pagination + filters.

    Filters:
      - search   — ILIKE term across name, sku, description
      - category — CSV of ItemCategory codes (or labels/names)
      - is_active — 1/0, omit for all (default 1)
      - is_export — true returns ALL rows, ignoring pagination
      - page, page_size
    """
    page = int(filters.get("page") or 1)
    page_size = int(filters.get("page_size") or 50)
    is_export = bool(filters.get("is_export"))

    query = projects_db.query(InventoryItem)

    is_active = filters.get("is_active")
    if is_active is not None:
        query = query.filter(InventoryItem.is_active == int(is_active))
    else:
        query = query.filter(InventoryItem.is_active.in_([0, 1]))

    category_codes = ItemCategory.resolve_csv(filters.get("category"))
    if category_codes:
        query = query.filter(InventoryItem.category_code.in_(category_codes))

    search = filters.get("search")
    if search:
        query = search_filter(
            query,
            search,
            InventoryItem.name,
            InventoryItem.sku,
            InventoryItem.description,
        )

    total_records = query.count()

    if is_export:
        rows = query.order_by(InventoryItem.id.desc()).all()
        page = 1
        page_size = total_records or 0
        total_pages = 1 if total_records else 0
    else:
        rows = (
            query.order_by(InventoryItem.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        total_pages = (
            (total_records + page_size - 1) // page_size if total_records else 0
        )

    # ── Bulk-fetch project assignments + consumption per item ──
    page_item_ids = [item.id for item in rows]
    projects_by_item = _bulk_projects_for_items(projects_db, page_item_ids)
    consumed_by_item = bulk_consumed_per_item(projects_db, page_item_ids)

    # ── Top-bar tiles (shared with Movement Log + Reorder Alerts) ──
    stats = compute_inventory_stats(projects_db)

    # ── Per-category chips ────────────────────────────────────────
    count_query = projects_db.query(InventoryItem).filter(
        InventoryItem.is_active == 1
    )
    category_counts: dict = {}
    for code in ItemCategory.LABELS.keys():
        category_counts[str(code)] = count_query.filter(
            InventoryItem.category_code == code
        ).count()
    category_counts["uncategorized"] = count_query.filter(
        InventoryItem.category_code.is_(None)
    ).count()

    data = [
        _item_to_row(
            item,
            projects_by_item.get(item.id, []),
            consumed_by_item.get(item.id, 0.0),
        )
        for item in rows
    ]

    return SuccessResponse(
        code=200,
        message="Inventory items fetched.",
        data={
            "stats": stats,
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "category_counts": category_counts,
            "data": data,
        },
    )


def _bulk_projects_for_items(
    projects_db: Session, item_ids: List[int]
) -> Dict[int, List[dict]]:
    """
    Return {item_id: [project_block, ...]} for active assignments.
    Each project_block = {assignment_id, id, name, min_stock_threshold}.
    An item can be assigned to multiple projects.
    """
    if not item_ids:
        return {}

    rows = (
        projects_db.query(
            InventoryItemSiteAssignment.id.label("assignment_id"),
            InventoryItemSiteAssignment.item_id,
            InventoryItemSiteAssignment.project_id,
            InventoryItemSiteAssignment.min_stock_threshold,
            Project.name.label("project_name"),
        )
        .join(Project, Project.id == InventoryItemSiteAssignment.project_id)
        .filter(
            InventoryItemSiteAssignment.item_id.in_(item_ids),
            InventoryItemSiteAssignment.is_active == 1,
        )
        .order_by(InventoryItemSiteAssignment.id.asc())
        .all()
    )

    out: Dict[int, List[dict]] = {iid: [] for iid in item_ids}
    for r in rows:
        out[r.item_id].append(
            {
                "assignment_id": r.assignment_id,
                "id": r.project_id,
                "name": r.project_name,
                "min_stock_threshold": (
                    float(r.min_stock_threshold)
                    if r.min_stock_threshold is not None
                    else None
                ),
            }
        )
    return out


def _item_to_row(
    item: InventoryItem,
    project_blocks: List[dict],
    consumed: float,
) -> dict:
    """
    One row in the Stock Register response.

    `in_stock` is REAL-TIME: Zoho's stock_on_hand minus total OUT
    consumption. `stock_value` follows the live in_stock.

    An item can be assigned to multiple projects — `projects` is the full
    list, each entry carrying its own `min_stock_threshold` and a
    per-project `stock_status`. Row-level `min_stock` is the tightest
    (highest) threshold across projects; row-level `stock_status` is the
    worst status across projects.
    """
    zoho_stock = float(item.stock_on_hand or 0)
    in_stock = max(zoho_stock - float(consumed or 0), 0.0)
    unit_cost = float(item.unit_cost or 0)
    stock_value = round(in_stock * unit_cost, 2)

    # Per-project blocks with their own status
    projects = []
    thresholds = []
    worst = StockStatus.IN_STOCK
    for pb in project_blocks:
        threshold = pb.get("min_stock_threshold")
        p_status = compute_stock_status(in_stock, threshold)
        if threshold is not None:
            thresholds.append(threshold)
        if p_status == StockStatus.OUT_OF_STOCK:
            worst = StockStatus.OUT_OF_STOCK
        elif p_status == StockStatus.LOW_STOCK and worst != StockStatus.OUT_OF_STOCK:
            worst = StockStatus.LOW_STOCK
        projects.append(
            {
                "assignment_id": pb["assignment_id"],
                "id": pb["id"],
                "name": pb["name"],
                "min_stock_threshold": threshold,
                "stock_status": StockStatus.block(p_status),
            }
        )

    # Row-level min_stock — tightest (highest) threshold; null if none set.
    row_min_stock = max(thresholds) if thresholds else None
    # Row-level status — if there are no assignments at all, fall back to
    # a plain in_stock check; otherwise it's the worst across projects.
    row_status = worst if project_blocks else compute_stock_status(in_stock, None)

    return {
        "id": item.id,
        "zoho_item_id": item.zoho_item_id,
        "name": item.name,
        "sku": item.sku,
        "product_type": item.product_type,  # 'goods' or 'service'
        "item_type": item.item_type,  # Zoho item_type ('inventory'/'sales'/...)
        "track_inventory": bool(item.track_inventory),  # inventory tracking on?
        "category": ItemCategory.block(item.category_code),
        "unit": item.unit,
        # Stock — real-time
        "in_stock": in_stock,
        "min_stock": row_min_stock,
        "available_stock": float(item.available_stock or 0),
        "unit_cost": unit_cost,
        "stock_value": stock_value,
        "last_in_at": item.last_synced_at,
        # Allocation — every project the item is assigned to
        "projects": projects,
        # Status — worst across assigned projects
        "stock_status": StockStatus.block(row_status),
        # Master / sync metadata
        "description": item.description,
        "is_active": bool(item.is_active),
        "zoho_synced": item.zoho_item_id is not None,
        "last_synced_at": item.last_synced_at,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }
