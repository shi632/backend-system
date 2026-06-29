"""
record_item_consumption — called from inside the end-work flow.

This is NOT an endpoint; it's a helper the work end-work routine invokes
to persist consumption as OUT movements in the inventory_item_movements
ledger.

Contract:
  - Validates EVERY line first. If any fails, returns ErrorResponse and
    DOES NOT add anything to either session.
  - On success, ADDS movement rows to projects_db but does NOT commit.
    The caller (end_work) commits both sessions atomically.

Validations per line:
  1. Item exists and is active.
  2. Item is assigned (active row in inventory_item_site_assignments)
     to the work-site's project.
  3. Available stock (Zoho stock_on_hand minus prior OUT) is >= quantity.

Movement row columns:
  - movement_type = 2 (OUT)
  - movement_date = today (UTC)
  - employee_id  / vendor_id  — one of them, from caller
  - work_assignment_id = NULL (end-work spans multiple assignments)
  - zoho_synced = 0 (we don't push back to Zoho yet)
"""

from datetime import date
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.crud.inventory.constants import ItemMovementType
from app.models.model import (
    InventoryItem,
    InventoryItemMovement,
    InventoryItemSiteAssignment,
)
from app.utils.response import ErrorResponse
from app.utils.utils import generate_random_digit_id


def record_item_consumption(
    *,
    items_used: List,
    project_id: int,
    site_id: int,
    employee_id: Optional[int],
    vendor_id: Optional[int],
    projects_db: Session,
    employees_db: Session,
    current_user: dict,
):
    """
    Returns:
      - None on success (rows added to projects_db session, NOT committed)
      - ErrorResponse on any validation failure (no rows added)

    Caller must commit `projects_db` if it gets None back.
    """
    if not items_used:
        return None

    # Tolerate either pydantic models or plain dicts
    lines = [
        {"item_id": getattr(li, "item_id", None) or li.get("item_id"),
         "quantity": getattr(li, "quantity", None) or li.get("quantity")}
        for li in items_used
    ]
    item_ids = [li["item_id"] for li in lines]

    if len(set(item_ids)) != len(item_ids):
        return ErrorResponse(
            code=400,
            message="Duplicate item_id in items_used — combine the quantities into a single line.",
        )

    # Bulk-fetch all referenced items
    items_by_id = {
        i.id: i
        for i in projects_db.query(InventoryItem)
        .filter(InventoryItem.id.in_(item_ids), InventoryItem.is_active == 1)
        .all()
    }
    missing_items = [iid for iid in item_ids if iid not in items_by_id]
    if missing_items:
        return ErrorResponse(
            code=404,
            message=f"Inventory items not found or inactive: {sorted(missing_items)}",
        )

    # Confirm each item is assigned to the work-site's project
    assigned_item_ids = {
        row.item_id
        for row in projects_db.query(InventoryItemSiteAssignment.item_id)
        .filter(
            InventoryItemSiteAssignment.item_id.in_(item_ids),
            InventoryItemSiteAssignment.project_id == project_id,
            InventoryItemSiteAssignment.is_active == 1,
        )
        .all()
    }
    unassigned_items = [iid for iid in item_ids if iid not in assigned_item_ids]
    if unassigned_items:
        names = [items_by_id[iid].name for iid in unassigned_items]
        return ErrorResponse(
            code=400,
            message=(
                f"Items not assigned to this project: {names}. "
                "Assign them via POST /inventory/{id}/assignments first."
            ),
        )

    # Stock check — Zoho stock_on_hand minus prior OUT (per item).
    # IN movements are reserved for future Zoho-bill sync (don't affect math today).
    prior_out_by_item = _prior_out_per_item(projects_db, item_ids)

    errors = []
    for li in lines:
        iid = li["item_id"]
        qty = Decimal(str(li["quantity"]))
        zoho_stock = Decimal(str(items_by_id[iid].stock_on_hand or 0))
        prior_out = prior_out_by_item.get(iid, Decimal(0))
        available = zoho_stock - prior_out
        if qty > available:
            errors.append(
                f"'{items_by_id[iid].name}': requested {qty}, "
                f"only {available} available (Zoho stock {zoho_stock} − consumed {prior_out})."
            )
    if errors:
        return ErrorResponse(
            code=400,
            message="Insufficient stock for one or more items. " + " ".join(errors),
        )

    # Validations passed — queue movement rows on projects_db.
    today = date.today()
    for li in lines:
        movement = InventoryItemMovement(
            id=generate_random_digit_id(employees_db),
            item_id=li["item_id"],
            project_id=project_id,
            site_id=site_id,
            movement_type=ItemMovementType.OUT,
            quantity=Decimal(str(li["quantity"])),
            movement_date=today,
            employee_id=employee_id,
            vendor_id=vendor_id,
            work_assignment_id=None,
            notes=None,
            zoho_synced=0,
            created_by=current_user.get("employee_id") or 0,
        )
        projects_db.add(movement)

    projects_db.flush()
    return None


def _prior_out_per_item(projects_db: Session, item_ids: List[int]) -> dict:
    """SUM of OUT.quantity per item across the entire ledger (all sites)."""
    if not item_ids:
        return {}
    rows = (
        projects_db.query(
            InventoryItemMovement.item_id,
            func.coalesce(
                func.sum(
                    case(
                        (
                            InventoryItemMovement.movement_type == ItemMovementType.OUT,
                            InventoryItemMovement.quantity,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("total_out"),
        )
        .filter(InventoryItemMovement.item_id.in_(item_ids))
        .group_by(InventoryItemMovement.item_id)
        .all()
    )
    return {r.item_id: Decimal(str(r.total_out or 0)) for r in rows}
