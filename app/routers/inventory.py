"""
Inventory module routes — Zoho item sync + Stock Register list +
category assignment + project assignment.

Endpoints:
  1. POST /inventory/sync/zoho           — pull line items from Zoho Books
  2. GET  /inventory/sync/zoho/status    — last-sync timestamp for the page header
  3. GET  /inventory                     — Stock Register list (paginated, filterable)
  4. POST /inventory/{id}/category       — tag a synced item with one of 5 categories
  5. POST /inventory/{id}/assignments    — assign item to one project (replaces any existing)

Subsequent modules (movement log, reorder alerts) wire up later.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.crud.inventory.movement_logs.get_movements import get_inventory_movements
from app.crud.inventory.reorder_alerts.get_alerts import get_reorder_alerts
from app.crud.inventory.stock_register.assign_category import assign_item_category
from app.crud.inventory.stock_register.assign_to_projects import (
    assign_item_to_projects,
)
from app.crud.inventory.stock_register.get_by_project import (
    get_inventory_by_project,
)
from app.crud.inventory.stock_register.get_items import get_inventory_items
from app.crud.inventory.zoho.sync import (
    get_latest_sync_status,
    sync_items_from_zoho,
)
from app.database.sqlalchemy_models import get_employees_db, get_projects_db
from app.schemas.inventory import (
    AssignItemCategory,
    AssignItemToProjects,
    InventoryAlertFilters,
    InventoryItemFilters,
    InventoryMovementFilters,
    InventorySyncRequest,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


# ─── Zoho sync ───


@router.post("/sync/zoho", response_model=SuccessResponse)
def sync_inventory_zoho_route(
    payload: InventorySyncRequest = InventorySyncRequest(),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("material", "edit")),
):
    """
    "Sync Zoho" button on the Inventory page. Pulls Zoho Books line items
    and upserts them into our `inventory_items` table.

    **Body**:
    ```
    { "sync_type": "full" | "incremental" }
    ```
    - `full` (default) — fetches all items + soft-deletes items removed on Zoho.
    - `incremental` — skips the soft-delete pass.

    Sync NEVER overwrites `category_code` — the local category assigned via
    `POST /inventory/{id}/category` is preserved through every refresh.

    OAuth must already be connected (Zoho credentials are shared with the
    vendor module — see `/vendor/zoho/connection-status`).
    """
    if not current_user.data:
        return current_user
    return sync_items_from_zoho(
        projects_db=projects_db,
        current_user=current_user.data,
        sync_type=payload.sync_type,
    )


@router.get("/sync/zoho/status", response_model=SuccessResponse)
def sync_inventory_status_route(
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("material", "view")),
):
    """
    Latest inventory-sync run from `inventory_zoho_sync_logs`. Use to show
    "Last synced X ago" on the Inventory page header.
    """
    if not current_user.data:
        return current_user
    return get_latest_sync_status(projects_db)


# ─── Stock Register list ───


@router.get("", response_model=SuccessResponse)
def get_inventory_items_route(
    filters: InventoryItemFilters = Depends(),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("material", "view")),
):
    """
    Inventory → Stock Register list (one row per item).

    **Filters** (all optional, all CSV-friendly where applicable):
    - `search` — ILIKE term across item name, SKU, description
    - `category` — CSV of `ItemCategory` codes (1..5) OR labels
      (e.g. `"Electrical,Civil"`)
    - `is_active` — `1` (default), `0` for soft-deleted, omit for both
    - `is_export` — `true` returns all rows ignoring pagination
    - `page`, `page_size`

    **Response** (stats + pagination + counts at top, then `data`):
    ```
    {
      "stats": {                                // identical block on Movement Log
        "total_skus": 28,
        "low_or_out_of_stock": null,            // pending threshold design
        "total_stock_value": 1240000.0,
        "out_this_week": 43.0                   // SUM(OUT.qty) last 7 days
      },
      "page": 1,
      "page_size": 50,
      "total_records": 28,
      "total_pages": 1,
      "category_counts": {
        "1": 6, "2": 14, "3": 3, "4": 2, "5": 1,
        "uncategorized": 2
      },
      "data": [
        {
          "id": 42,
          "zoho_item_id": "460000000038080",
          "name": "GI Tower Bolt Set M20",
          "sku": "CI-BLT-020",
          "category": { "code": 2, "label": "Civil" },
          "unit": "Set",
          "in_stock": 100,                              // Zoho stock_on_hand
          "available_stock": 100,
          "unit_cost": 240.0,
          "stock_value": 24000.0,
          "last_in_at": null,
          "project": { "assignment_id": 1234, "id": 9, "name": "Indus Towers" },
          "stock_status": { "code": 1, "label": "In Stock" },
          ...
        }
      ]
    }
    ```

    `category` is `null` until `POST /inventory/{id}/category`. `project`
    is `null` until `POST /inventory/{id}/assignments`. `last_in_at` stays
    `null` until bill-line history is wired.
    """
    if not current_user.data:
        return current_user
    return get_inventory_items(
        projects_db=projects_db,
        filters=filters.dict(),
    )


# ─── Stock Register by project ───


@router.get("/by-project/{project_id:int}", response_model=SuccessResponse)
def get_inventory_by_project_route(
    project_id: int,
    filters: InventoryItemFilters = Depends(),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("material", "view")),
):
    """
    Inventory items assigned to a single project.

    Path param:
    - `project_id` — target project id (must be active).

    Same query-filter surface as `GET /inventory` — `search`, `category`,
    `is_active`, `is_export`, `page`, `page_size` — applied within the
    project scope.

    Response mirrors `GET /inventory` (stats + pagination + `category_counts`
    + `data` rows) plus a top-level `project: { id, name }` block.

    Returns 404 if `project_id` doesn't exist or is inactive.
    """
    if not current_user.data:
        return current_user
    return get_inventory_by_project(
        project_id=project_id,
        projects_db=projects_db,
        filters=filters.dict(),
    )


# ─── Assign category ───


@router.post("/{id:int}/category", response_model=SuccessResponse)
def assign_item_category_route(
    id: int,
    payload: AssignItemCategory,
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("material", "edit")),
):
    """
    Tag a synced inventory item with a category, or clear it.

    **Body**: `{ "category_code": <int|null> }`

    **Valid codes** (fixed enum, no DB row):
    - 1 = Electrical
    - 2 = Civil
    - 3 = Mechanical
    - 4 = Safety
    - 5 = General

    Pass `null` to clear an item's category (it'll show up under
    `category_counts.uncategorized` again).
    """
    if not current_user.data:
        return current_user
    return assign_item_category(
        item_id=id,
        category_code=payload.category_code,
        projects_db=projects_db,
        current_user=current_user.data,
    )


# ─── Movement Log ───


@router.get("/movements", response_model=SuccessResponse)
def get_inventory_movements_route(
    filters: InventoryMovementFilters = Depends(),
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("material", "view")),
):
    """
    Inventory → Movement Log list.

    Returns OUT movements (item consumption recorded during end-work).
    IN movements are reserved for future Zoho-bill sync and don't show
    up in this feed today.

    **Response shape** — `stats` is the SAME 4-key block as `GET /inventory`
    (`total_skus`, `low_or_out_of_stock`, `total_stock_value`, `out_this_week`),
    then standard pagination meta, then `data`.

    **Filters** (all optional):
    - `search` — ILIKE term across item name / SKU
    - `item_id`, `project_id`, `site_id`, `employee_id`, `vendor_id`
    - `date_from`, `date_to` — ISO dates (YYYY-MM-DD), inclusive
    - `is_export` — true returns all rows ignoring pagination
    - `page`, `page_size`

    **Response** (per row — matches the Movement Log screen columns):
    ```
    {
      "id": 88123,
      "movement_date": "2026-04-14",         // DATE
      "item": {                              // ITEM, SKU
        "id": 42, "name": "ACSR Conductor Cable",
        "sku": "EL-CAB-001", "unit": "Meter"
      },
      "movement": { "code": 2, "label": "Out" },          // MOVEMENT
      "quantity": 50.0,                                   // QTY  (FE prefixes +/- by movement.code)
      "reference": null,                                  // REFERENCE — Zoho bill number for IN, null for OUT today
      "project": { "id": 9, "name": "Voult Project" },    // PROJECT / SITE
      "site": { "id": 12, "name": "Patiala 030", "site_code": "HR-001" },
      "actor": {                                          // EMPLOYEE / VENDOR
        "type": "employee", "id": 1001, "name": "Ravi Kumar"
      },
      "zoho_synced": false,                               // ZOHO
      "notes": null,
      "created_at": "..."
    }
    ```

    `source` column is intentionally absent — it's been removed from the
    Movement Log design. `reference` will populate once IN movements come
    in via Zoho-bill sync (carries the Zoho `bill_number`).
    """
    if not current_user.data:
        return current_user
    return get_inventory_movements(
        projects_db=projects_db,
        employees_db=employees_db,
        filters=filters.dict(),
    )


# ─── Reorder Alerts ───


@router.get("/alerts", response_model=SuccessResponse)
def get_reorder_alerts_route(
    filters: InventoryAlertFilters = Depends(),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("material", "view")),
):
    """
    Inventory → Reorder Alerts list.

    Returns items whose live in_stock is at or below their reorder point
    (Low Stock) or has hit zero (Out of Stock). Items without a threshold
    are excluded UNLESS they're sitting at 0 stock — then they alert too.

    **Filters** (all optional):
    - `search` — ILIKE across item name, SKU, description
    - `category` — CSV of `ItemCategory` codes (1..5) or labels
    - `project_id` — restrict to items assigned to this project
    - `status` — CSV of `'low'` / `'out'` (or codes `2` / `3`). Default = both
    - `is_export`, `page`, `page_size`

    **Response shape** — `stats` is the SAME 4-key block as `GET /inventory`
    and `GET /inventory/movements`, then pagination meta, then `data`.

    Each row carries: id, name, sku, category, unit, in_stock, min_stock,
    unit_cost, stock_value, project, stock_status. FE can re-use the
    Stock Register row component.
    """
    if not current_user.data:
        return current_user
    return get_reorder_alerts(
        projects_db=projects_db,
        filters=filters.dict(),
    )


# ─── Assign item to projects ───


@router.post("/{id:int}/assignments", response_model=SuccessResponse)
def assign_item_to_projects_route(
    id: int,
    payload: AssignItemToProjects,
    projects_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("material", "edit")),
):
    """
    Assign an item to one OR many projects, each with its own reorder
    threshold.

    **Body**:
    ```
    {
      "projects": [
        { "project_id": 9,  "min_stock_threshold": 50 },
        { "project_id": 11, "min_stock_threshold": 30 },
        { "project_id": 14, "min_stock_threshold": null }
      ]
    }
    ```

    **Replace-set semantics** — the call sets the item's active project
    list to EXACTLY what's sent:
    - Projects in the payload but not assigned yet → fresh rows created.
    - Projects currently assigned but missing from the payload → unassigned.
    - Projects in both → reactivated, threshold refreshed.

    **Validations** (call rolls back if any fail):
    - item exists and is_active = 1
    - every project_id exists and is_active = 1
    - no duplicate project_id in the payload
    """
    if not current_user.data:
        return current_user
    return assign_item_to_projects(
        item_id=id,
        projects=[p.dict() for p in payload.projects],
        projects_db=projects_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )