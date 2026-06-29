"""
GET /inventory/alerts — Reorder Alerts list.

Returns items whose live in_stock has dropped to or below a reorder
threshold on at least one of their assigned projects.

All math is real-time:
  - live_in_stock = stock_on_hand (from Zoho) − SUM(OUT.quantity)
  - an item can be assigned to multiple projects; each project assignment
    carries its own min_stock_threshold
  - per-project status = LOW_STOCK / OUT_OF_STOCK / IN_STOCK

An item appears here if ANY of its project assignments has a threshold
set AND live in_stock is at or below it. Projects with no threshold
don't trigger alerts. Each alert row lists every breached project.

Stats block at the top is the shared 4-key block.
"""

from typing import Dict, List, Optional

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


def get_reorder_alerts(
    *,
    projects_db: Session,
    filters: dict,
):
    """
    Filters:
      - search   — ILIKE term across name, sku, description
      - category — CSV of ItemCategory codes or labels
      - project_id — only consider this project's assignment when alerting
      - status   — CSV: 'low' / 'out' (or codes 2 / 3). Default both.
      - is_export — true returns all rows ignoring pagination
      - page, page_size
    """
    page = int(filters.get("page") or 1)
    page_size = int(filters.get("page_size") or 50)
    is_export = bool(filters.get("is_export"))
    filter_project_id = filters.get("project_id")

    item_query = projects_db.query(InventoryItem).filter(
        InventoryItem.is_active == 1
    )

    category_codes = ItemCategory.resolve_csv(filters.get("category"))
    if category_codes:
        item_query = item_query.filter(InventoryItem.category_code.in_(category_codes))

    search = filters.get("search")
    if search:
        item_query = search_filter(
            item_query,
            search,
            InventoryItem.name,
            InventoryItem.sku,
            InventoryItem.description,
        )

    all_items = item_query.order_by(InventoryItem.id.desc()).all()
    item_ids = [i.id for i in all_items]

    consumed_by_item = bulk_consumed_per_item(projects_db, item_ids)
    projects_by_item = _bulk_projects_for_items(
        projects_db, item_ids, filter_project_id=filter_project_id
    )

    requested_statuses = _resolve_status_filter(filters.get("status"))

    alerts = []
    for item in all_items:
        zoho_stock = float(item.stock_on_hand or 0)
        in_stock = max(zoho_stock - consumed_by_item.get(item.id, 0.0), 0.0)

        project_blocks = projects_by_item.get(item.id, [])
        if not project_blocks:
            # No assignment (or none matching the project_id filter) → skip.
            continue

        # Evaluate every project assignment. An item alerts if at least one
        # project has a threshold set AND is breached.
        breached = []
        worst = None
        for pb in project_blocks:
            threshold = pb.get("min_stock_threshold")
            if threshold is None:
                continue  # no threshold on this project → no alert from it
            status_code = compute_stock_status(in_stock, threshold)
            if status_code == StockStatus.IN_STOCK:
                continue
            if status_code not in requested_statuses:
                continue
            breached.append(
                {
                    "assignment_id": pb["assignment_id"],
                    "id": pb["id"],
                    "name": pb["name"],
                    "min_stock_threshold": threshold,
                    "stock_status": StockStatus.block(status_code),
                }
            )
            # Track worst (Out > Low)
            if status_code == StockStatus.OUT_OF_STOCK:
                worst = StockStatus.OUT_OF_STOCK
            elif worst != StockStatus.OUT_OF_STOCK:
                worst = StockStatus.LOW_STOCK

        if not breached:
            continue

        alerts.append((item, breached, in_stock, worst))

    total_records = len(alerts)

    if is_export:
        page = 1
        page_size = total_records or 0
        total_pages = 1 if total_records else 0
        sliced = alerts
    else:
        total_pages = (
            (total_records + page_size - 1) // page_size if total_records else 0
        )
        start = (page - 1) * page_size
        sliced = alerts[start : start + page_size]

    stats = compute_inventory_stats(projects_db)

    data = [
        _alert_to_row(item, breached, in_stock, worst)
        for item, breached, in_stock, worst in sliced
    ]

    return SuccessResponse(
        code=200,
        message="Reorder alerts fetched.",
        data={
            "stats": stats,
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "data": data,
        },
    )


def _bulk_projects_for_items(
    projects_db: Session,
    item_ids: List[int],
    filter_project_id: Optional[int] = None,
) -> Dict[int, List[dict]]:
    """
    {item_id: [project_block, ...]} for active assignments.
    Optionally narrow to a single project_id.
    """
    if not item_ids:
        return {}

    q = (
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
    )
    if filter_project_id:
        q = q.filter(InventoryItemSiteAssignment.project_id == int(filter_project_id))

    out: Dict[int, List[dict]] = {iid: [] for iid in item_ids}
    for r in q.all():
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


def _resolve_status_filter(value) -> set:
    """
    Accept CSV of 'low', 'out', or codes (2, 3). Default = both Low + Out.
    IN_STOCK can never be returned by this endpoint.
    """
    default = {StockStatus.LOW_STOCK, StockStatus.OUT_OF_STOCK}
    if not value:
        return default

    label_map = {
        "low": StockStatus.LOW_STOCK,
        "low_stock": StockStatus.LOW_STOCK,
        "out": StockStatus.OUT_OF_STOCK,
        "out_of_stock": StockStatus.OUT_OF_STOCK,
    }
    out = set()
    for raw in str(value).split(","):
        token = raw.strip().lower()
        if not token:
            continue
        if token in label_map:
            out.add(label_map[token])
            continue
        try:
            code = int(token)
            if code in (StockStatus.LOW_STOCK, StockStatus.OUT_OF_STOCK):
                out.add(code)
        except ValueError:
            pass
    return out or default


def _alert_to_row(
    item: InventoryItem,
    breached_projects: List[dict],
    in_stock: float,
    worst_status: int,
) -> dict:
    """
    One row in the Reorder Alerts response. `projects` lists only the
    breached project assignments (the ones that triggered the alert).
    """
    unit_cost = float(item.unit_cost or 0)
    stock_value = round(in_stock * unit_cost, 2)
    # Tightest (highest) breached threshold for the row-level min_stock.
    thresholds = [
        p["min_stock_threshold"]
        for p in breached_projects
        if p["min_stock_threshold"] is not None
    ]
    row_min_stock = max(thresholds) if thresholds else None

    return {
        "id": item.id,
        "zoho_item_id": item.zoho_item_id,
        "name": item.name,
        "sku": item.sku,
        "category": ItemCategory.block(item.category_code),
        "unit": item.unit,
        "in_stock": in_stock,
        "min_stock": row_min_stock,
        "unit_cost": unit_cost,
        "stock_value": stock_value,
        "projects": breached_projects,
        "stock_status": StockStatus.block(worst_status),
        "last_synced_at": item.last_synced_at,
    }
