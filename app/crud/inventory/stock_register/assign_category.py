"""
POST /inventory/{id}/category — set/change a synced item's category.

Mirrors the "Assign vendor type" pattern. The category code is one of the
fixed values in ItemCategory (1..5). Pass null to clear.

Sync NEVER overwrites category_code, so once an admin tags an item it
stays tagged through every future Zoho refresh.
"""

from sqlalchemy.orm import Session

from app.crud.inventory.constants import ItemCategory
from app.crud.inventory.helpers import is_role_allowed_for_inventory
from app.models.model import InventoryItem
from app.utils.response import ErrorResponse, SuccessResponse


def assign_item_category(
    *,
    item_id: int,
    category_code: int | None,
    projects_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_inventory(current_user):
        return ErrorResponse(
            code=403,
            message="You don't have permission to update inventory categories.",
        )

    item = (
        projects_db.query(InventoryItem)
        .filter(InventoryItem.id == item_id, InventoryItem.is_active == 1)
        .first()
    )
    if not item:
        return ErrorResponse(code=404, message=f"Item {item_id} not found.")

    if category_code is None:
        item.category_code = None
        projects_db.commit()
        return SuccessResponse(
            code=200,
            message="Item category cleared.",
            data={
                "item_id": item.id,
                "item_name": item.name,
                "category": None,
            },
        )

    if not ItemCategory.is_valid(category_code):
        return ErrorResponse(
            code=400,
            message=(
                f"Invalid category_code: {category_code}. "
                f"Valid codes: {sorted(ItemCategory.LABELS.keys())} "
                f"({', '.join(ItemCategory.LABELS.values())})."
            ),
        )

    item.category_code = int(category_code)
    projects_db.commit()

    block = ItemCategory.block(item.category_code)
    return SuccessResponse(
        code=200,
        message=f"Category set to '{block['label']}'.",
        data={
            "item_id": item.id,
            "item_name": item.name,
            "category": block,
        },
    )
