"""
POST /inventory/{item_id}/assignments — assign an item to one or many
projects, each with its own reorder threshold.

Replace-set semantics:
  - Projects in the payload → fresh row created, or existing row reactivated.
  - Projects currently active but NOT in the payload → soft-deleted.
  - Result: after one POST, the item is active on exactly the projects sent.

Each project carries its own `min_stock_threshold` on its assignment row.
Passing null keeps that project without a threshold.

Validations (whole call rolls back if any fails):
  - item exists and is active
  - every project_id exists and is active
  - no duplicate project_id inside the payload
"""

from typing import List

from sqlalchemy.orm import Session

from app.crud.inventory.helpers import is_role_allowed_for_inventory
from app.models.model import InventoryItem, InventoryItemSiteAssignment, Project
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def assign_item_to_projects(
    *,
    item_id: int,
    projects: List[dict],
    projects_db: Session,
    employees_db: Session,
    current_user: dict,
):
    """
    `projects` is a list of dicts: {"project_id": int, "min_stock_threshold": float|None}.
    """
    if not is_role_allowed_for_inventory(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to assign inventory items."
        )

    project_ids = [p["project_id"] for p in projects]
    if len(set(project_ids)) != len(project_ids):
        return ErrorResponse(
            code=400,
            message="Duplicate project_id in payload — each project can only appear once.",
        )

    item = (
        projects_db.query(InventoryItem)
        .filter(InventoryItem.id == item_id, InventoryItem.is_active == 1)
        .first()
    )
    if not item:
        return ErrorResponse(code=404, message=f"Item {item_id} not found.")

    existing_projects = {
        row.id: row
        for row in projects_db.query(Project)
        .filter(Project.id.in_(project_ids), Project.is_active == 1)
        .all()
    }
    missing_project_ids = [pid for pid in project_ids if pid not in existing_projects]
    if missing_project_ids:
        return ErrorResponse(
            code=400,
            message=f"Projects not found or inactive: {sorted(missing_project_ids)}",
        )

    actor_id = current_user.get("employee_id") or 0
    requested_set = set(project_ids)

    # ── 1. Soft-deactivate rows for projects no longer in the payload ──
    (
        projects_db.query(InventoryItemSiteAssignment)
        .filter(
            InventoryItemSiteAssignment.item_id == item.id,
            InventoryItemSiteAssignment.is_active == 1,
            InventoryItemSiteAssignment.project_id.notin_(requested_set),
        )
        .update({"is_active": 0}, synchronize_session=False)
    )

    # ── 2. Reactivate or insert per requested project ──
    created = []
    refreshed = []
    for entry in projects:
        pid = entry["project_id"]
        threshold = entry.get("min_stock_threshold")

        existing = (
            projects_db.query(InventoryItemSiteAssignment)
            .filter(
                InventoryItemSiteAssignment.item_id == item.id,
                InventoryItemSiteAssignment.project_id == pid,
            )
            .first()
        )
        if existing:
            existing.is_active = 1
            existing.assigned_by = actor_id
            existing.site_id = None
            existing.min_stock_threshold = threshold
            refreshed.append(existing.id)
        else:
            new_row = InventoryItemSiteAssignment(
                id=generate_random_digit_id(employees_db),
                item_id=item.id,
                project_id=pid,
                site_id=None,
                min_stock_threshold=threshold,
                assigned_by=actor_id,
                is_active=1,
            )
            projects_db.add(new_row)
            projects_db.flush()
            created.append(new_row.id)

    projects_db.commit()

    return SuccessResponse(
        code=200,
        message=(
            f"Item '{item.name}' is now assigned to {len(projects)} project(s)."
        ),
        data={
            "item_id": item.id,
            "item_name": item.name,
            "project_ids": project_ids,
            "created_assignment_ids": created,
            "refreshed_assignment_ids": refreshed,
            "total_active": len(projects),
        },
    )
