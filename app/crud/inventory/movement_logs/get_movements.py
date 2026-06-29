"""
GET /inventory/movements — Movement Log list.

One row per movement. Only OUT movements show up today (IN is reserved
for a future Zoho-bill sync). Employee + vendor names come from the
employees DB and get joined in Python because the movements table lives
in projects DB.
"""

from datetime import date as _date
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from sqlalchemy import desc

from app.crud.inventory.constants import ItemCategory, ItemMovementType
from app.crud.inventory.helpers import compute_inventory_stats
from app.models.model import (
    Employee,
    InventoryBillLine,
    InventoryItem,
    InventoryItemMovement,
    Project,
    Site,
    Vendor,
)
from app.utils.response import SuccessResponse
from app.utils.utils import search_filter


def get_inventory_movements(
    *,
    projects_db: Session,
    employees_db: Session,
    filters: dict,
):
    page = int(filters.get("page") or 1)
    page_size = int(filters.get("page_size") or 50)
    is_export = bool(filters.get("is_export"))

    query = (
        projects_db.query(
            InventoryItemMovement,
            InventoryItem.name.label("item_name"),
            InventoryItem.sku.label("item_sku"),
            InventoryItem.unit.label("item_unit"),
            InventoryItem.zoho_item_id.label("zoho_item_id"),
            Project.name.label("project_name"),
            Site.name.label("site_name"),
            Site.site_id.label("site_code"),
        )
        .join(InventoryItem, InventoryItem.id == InventoryItemMovement.item_id)
        .join(Project, Project.id == InventoryItemMovement.project_id)
        .join(Site, Site.id == InventoryItemMovement.site_id)
    )

    # Hard-filter: only OUT for now (IN reserved for Zoho-bill sync)
    query = query.filter(InventoryItemMovement.movement_type == ItemMovementType.OUT)

    item_id = filters.get("item_id")
    if item_id:
        query = query.filter(InventoryItemMovement.item_id == int(item_id))

    # Category filter — CSV of codes or labels; resolved via ItemCategory.
    category_codes = ItemCategory.resolve_csv(filters.get("category"))
    if category_codes:
        query = query.filter(InventoryItem.category_code.in_(category_codes))

    project_id = filters.get("project_id")
    if project_id:
        query = query.filter(InventoryItemMovement.project_id == int(project_id))

    site_id = filters.get("site_id")
    if site_id:
        query = query.filter(InventoryItemMovement.site_id == int(site_id))

    employee_id = filters.get("employee_id")
    if employee_id:
        query = query.filter(InventoryItemMovement.employee_id == int(employee_id))

    vendor_id = filters.get("vendor_id")
    if vendor_id:
        query = query.filter(InventoryItemMovement.vendor_id == int(vendor_id))

    date_from = _parse_iso(filters.get("date_from"))
    if date_from:
        query = query.filter(InventoryItemMovement.movement_date >= date_from)

    date_to = _parse_iso(filters.get("date_to"))
    if date_to:
        query = query.filter(InventoryItemMovement.movement_date <= date_to)

    search = filters.get("search")
    if search:
        query = search_filter(query, search, InventoryItem.name, InventoryItem.sku)

    total_records = query.count()

    if is_export:
        rows = query.order_by(InventoryItemMovement.movement_date.desc(),
                              InventoryItemMovement.id.desc()).all()
        page = 1
        page_size = total_records or 0
        total_pages = 1 if total_records else 0
    else:
        rows = (
            query.order_by(
                InventoryItemMovement.movement_date.desc(),
                InventoryItemMovement.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        total_pages = (
            (total_records + page_size - 1) // page_size if total_records else 0
        )

    # ── Cross-DB lookup: employee + vendor names ──
    employee_ids = {r.InventoryItemMovement.employee_id for r in rows if r.InventoryItemMovement.employee_id}
    vendor_ids = {r.InventoryItemMovement.vendor_id for r in rows if r.InventoryItemMovement.vendor_id}
    emp_names = _bulk_employee_names(employees_db, employee_ids)
    vendor_names = _bulk_vendor_names(employees_db, vendor_ids)

    # ── Latest bill_number per item (for the `reference` column) ──
    # Keyed by zoho_item_id so this works even if inventory_bill_lines.item_id
    # is NULL (which happens if bills were synced before the matching items).
    page_zoho_item_ids = {r.zoho_item_id for r in rows if r.zoho_item_id}
    latest_bill_by_zoho_item = _bulk_latest_bill_number(projects_db, page_zoho_item_ids)

    data = [_row_to_dict(r, emp_names, vendor_names, latest_bill_by_zoho_item) for r in rows]

    # Top-bar tiles — identical 4-key block used by Stock Register.
    stats = compute_inventory_stats(projects_db)

    return SuccessResponse(
        code=200,
        message="Movements fetched.",
        data={
            "stats": stats,
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": total_pages,
            "data": data,
        },
    )


def _row_to_dict(
    row,
    emp_names: Dict[int, str],
    vendor_names: Dict[int, str],
    latest_bill_by_zoho_item: Dict[str, str],
) -> dict:
    m = row.InventoryItemMovement
    actor = None
    actor_type = None
    if m.employee_id:
        actor = emp_names.get(m.employee_id) or f"Employee {m.employee_id}"
        actor_type = "employee"
    elif m.vendor_id:
        actor = vendor_names.get(m.vendor_id) or f"Vendor {m.vendor_id}"
        actor_type = "vendor"

    return {
        "id": m.id,
        "movement_date": m.movement_date,
        "item": {
            "id": m.item_id,
            "name": row.item_name,
            "sku": row.item_sku,
            "unit": row.item_unit,
        },
        "movement": {
            "code": m.movement_type,
            "label": "Out" if m.movement_type == ItemMovementType.OUT else "In",
        },
        "quantity": float(m.quantity or 0),
        # Reference = the most recent Zoho vendor bill that contained this
        # item. Populated from inventory_bill_lines (kept fresh by the
        # /vendor/bills/sync flow). Lookup is by zoho_item_id so it works
        # even if inventory_bill_lines.item_id wasn't resolved at sync time.
        "reference": latest_bill_by_zoho_item.get(row.zoho_item_id),
        "project": {"id": m.project_id, "name": row.project_name},
        "site": {"id": m.site_id, "name": row.site_name, "site_code": row.site_code},
        "actor": {
            "type": actor_type,
            "id": m.employee_id or m.vendor_id,
            "name": actor,
        },
        "zoho_synced": bool(m.zoho_synced),
        "notes": m.notes,
        "created_at": m.created_at,
    }


def _bulk_latest_bill_number(
    projects_db: Session, zoho_item_ids: set
) -> Dict[str, str]:
    """
    For each Zoho item_id on the page, return the bill_number of the most
    recent active bill line containing that item. Used to populate the
    Movement Log `reference` column.

    Keyed by zoho_item_id (Zoho's natural key) so this works regardless
    of whether inventory_bill_lines.item_id was resolved at sync time.
    """
    if not zoho_item_ids:
        return {}
    rows = (
        projects_db.query(
            InventoryBillLine.zoho_item_id,
            InventoryBillLine.bill_number,
            InventoryBillLine.bill_date,
        )
        .filter(
            InventoryBillLine.zoho_item_id.in_(zoho_item_ids),
            InventoryBillLine.is_active == 1,
            InventoryBillLine.bill_number.isnot(None),
        )
        .order_by(
            InventoryBillLine.zoho_item_id,
            desc(InventoryBillLine.bill_date),
            desc(InventoryBillLine.id),
        )
        .all()
    )
    out: Dict[str, str] = {}
    for r in rows:
        if r.zoho_item_id not in out:   # rows pre-sorted desc → first wins
            out[r.zoho_item_id] = r.bill_number
    return out


def _bulk_employee_names(employees_db: Session, ids: set) -> Dict[int, str]:
    if not ids:
        return {}
    rows = (
        employees_db.query(Employee.employee_id, Employee.first_name, Employee.last_name)
        .filter(Employee.employee_id.in_(ids))
        .all()
    )
    return {
        r.employee_id: f"{r.first_name or ''} {r.last_name or ''}".strip() or f"Employee {r.employee_id}"
        for r in rows
    }


def _bulk_vendor_names(employees_db: Session, ids: set) -> Dict[int, str]:
    if not ids:
        return {}
    rows = (
        employees_db.query(Vendor.id, Vendor.display_name)
        .filter(Vendor.id.in_(ids))
        .all()
    )
    return {r.id: r.display_name or f"Vendor {r.id}" for r in rows}


def _parse_iso(value: Optional[str]):
    if not value:
        return None
    try:
        return _date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None