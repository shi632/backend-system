"""
GET /inventory/by-project/{project_id}

Returns a slim list of inventory items assigned to a given project — only
the columns the consumer needs: id, name, unit, quantity (live in_stock).

No stats / category chips / pagination meta — just the raw items array.
"""

from sqlalchemy.orm import Session

from app.crud.inventory.constants import ItemCategory
from app.crud.inventory.helpers import bulk_consumed_per_item
from app.models.model import (
    InventoryItem,
    InventoryItemSiteAssignment,
    Project,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import search_filter


def get_inventory_by_project(
    *,
    project_id: int,
    projects_db: Session,
    filters: dict,
):
    """
    Slim list of items assigned to `project_id`.

    Filters (all optional):
      - search   — ILIKE across item name, SKU, description
      - category — CSV of ItemCategory codes / labels
    """
    if not project_id:
        return ErrorResponse(code=400, message="project_id is required.")

    project = (
        projects_db.query(Project)
        .filter(Project.id == project_id, Project.is_active == 1)
        .first()
    )
    if not project:
        return ErrorResponse(
            code=404,
            message=f"Project {project_id} not found or inactive.",
        )

    # Items in scope: those with an active assignment to this project.
    assigned_item_ids_subq = (
        projects_db.query(InventoryItemSiteAssignment.item_id)
        .filter(
            InventoryItemSiteAssignment.project_id == project_id,
            InventoryItemSiteAssignment.is_active == 1,
        )
        .subquery()
    )

    query = projects_db.query(InventoryItem).filter(
        InventoryItem.id.in_(assigned_item_ids_subq),
        InventoryItem.is_active == 1,
    )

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

    rows = query.order_by(InventoryItem.name.asc()).all()
    consumed_by_item = bulk_consumed_per_item(projects_db, [r.id for r in rows])

    data = []
    for item in rows:
        zoho_stock = float(item.stock_on_hand or 0)
        consumed = float(consumed_by_item.get(item.id, 0.0) or 0)
        quantity = max(zoho_stock - consumed, 0.0)
        # Mobile only shows items that are actually available to consume —
        # hide anything with no live stock left.
        if quantity <= 0:
            continue
        data.append(
            {
                "id": item.id,
                "name": item.name,
                "unit": item.unit,
                "quantity": quantity,
            }
        )

    return SuccessResponse(
        code=200,
        message="Inventory items for project fetched.",
        data=data,
    )
