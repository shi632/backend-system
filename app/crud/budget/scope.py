"""Step 4 -- Project scope (vendors + materials), merged endpoint.

The two used to be separate (`/vendors`, `/materials`); they are now collapsed
because they share the same downstream invariants (snapshot recompute) and
the client edits them as one screen.

Storage rules:
  * `BudgetVendor.vendor_id` set    -> existing master vendor, name resolved
                                       from the master at read time.
  * `BudgetVendor.vendor_id` NULL   -> free-text new vendor; `vendor_name`
                                       carries the typed name. We do NOT
                                       create a real Vendor master row here
                                       (Vendor master is Zoho-synced).
  * `BudgetMaterial.material_id` set  -> existing inventory master item;
                                         name/unit/unit_cost snapshotted
                                         from the master on save.
  * `BudgetMaterial.material_id` NULL -> free-text new line; name/unit/
                                         unit_cost come from the payload.

Per-row upsert keyed by natural identity (NOT replace-all):
  * Vendor identity = `vendor_id` if set, else trimmed/case-folded
    `vendor_name`. Match -> update in place; no match -> insert.
  * Material identity = trimmed/case-folded `(item_name, unit)`. Same rule.
  * Existing active rows whose identity is NOT in the payload are
    soft-deleted.

This preserves row ids across saves so audit history and any future child
references stay stable.
"""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.crud.budget.builders import build_scope_response
from app.crud.budget.data_fetchers import (
    fetch_budget_children,
    fetch_employees_refs,
)
from app.crud.budget.helpers import (
    ensure_editable,
    get_active_budget,
    recompute_budget_snapshot,
)
from app.models.model import BudgetMaterial, BudgetVendor, InventoryItem, Vendor
from app.schemas.budget import ScopeBulkUpsert
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def _vendor_key(vendor_id, vendor_name):
    """Natural identity for a vendor row inside a single budget.

    Existing master vendors are keyed by `vendor_id`; free-text vendors by
    trimmed, case-folded `vendor_name`. Returned tuple is hashable so it
    can be a dict key.
    """
    if vendor_id is not None:
        return ("id", vendor_id)
    return ("name", (vendor_name or "").strip().casefold())


def _material_key(material_id, item_name, unit):
    """Natural identity for a material row inside a single budget.

    Existing inventory items are keyed by `material_id` (FK to
    `inventory_items.id`); free-text materials by trimmed, case-folded
    `(item_name, unit)`.
    """
    if material_id is not None:
        return ("id", material_id)
    return (
        "name",
        (item_name or "").strip().casefold(),
        (unit or "").strip().casefold(),
    )


def upsert_scope(
    *,
    budget_id: int,
    payload: ScopeBulkUpsert,
    db: Session,
    employees_db: Session,
    current_user: dict,
):
    """Per-row upsert for the budget's vendor + material scope."""
    employee_id = current_user["employee_id"]

    budget = get_active_budget(db, budget_id)
    err = ensure_editable(budget)
    if err:
        return err

    # ---------------- Collapse duplicates within the payload --------------
    # Payload items carrying `row_id` are processed first (they target a
    # specific existing row, even if the user renamed it). The rest fall
    # back to natural-key dedupe: if the same identity appears twice, the
    # LAST occurrence wins -- the whole point of identity-keyed upsert is
    # "don't add the same thing twice".
    payload_vendors_by_row_id = {
        v.row_id: v for v in payload.vendors if v.row_id is not None
    }
    payload_vendors_by_key = {
        _vendor_key(v.vendor_id, v.vendor_name): v
        for v in payload.vendors
        if v.row_id is None
    }
    payload_materials_by_row_id = {
        m.row_id: m for m in payload.materials if m.row_id is not None
    }
    payload_materials_by_key = {
        _material_key(m.material_id, m.item_name, m.unit): m
        for m in payload.materials
        if m.row_id is None
    }

    # ---------------- Validate referenced master vendors ------------------
    referenced_vendor_ids = {
        v.vendor_id
        for v in (
            list(payload_vendors_by_key.values())
            + list(payload_vendors_by_row_id.values())
        )
        if v.vendor_id is not None
    }
    if referenced_vendor_ids:
        valid = {
            vid
            for (vid,) in employees_db.query(Vendor.id)
            .filter(Vendor.id.in_(referenced_vendor_ids), Vendor.status == 1)
            .all()
        }
        if referenced_vendor_ids - valid:
            return ErrorResponse(
                code=400,
                message="One or more selected vendors are invalid.",
                success=False,
            )

    # ---------------- Validate + snapshot inventory master items ----------
    referenced_material_ids = {
        m.material_id
        for m in (
            list(payload_materials_by_key.values())
            + list(payload_materials_by_row_id.values())
        )
        if m.material_id is not None
    }
    inventory_master_by_id: dict[int, InventoryItem] = {}
    if referenced_material_ids:
        inventory_master_by_id = {
            item.id: item
            for item in db.query(InventoryItem)
            .filter(
                InventoryItem.id.in_(referenced_material_ids),
                InventoryItem.is_active == 1,
            )
            .all()
        }
        missing_materials = referenced_material_ids - inventory_master_by_id.keys()
        if missing_materials:
            return ErrorResponse(
                code=400,
                message="One or more selected inventory items are invalid.",
                success=False,
            )

    # ---------------- Vendors: row_id-first upsert ------------------------
    existing_vendors = (
        db.query(BudgetVendor)
        .filter(
            BudgetVendor.budget_id == budget_id,
            BudgetVendor.is_active == 1,
        )
        .all()
    )
    existing_vendors_by_id = {row.id: row for row in existing_vendors}
    existing_vendors_by_key = {
        _vendor_key(row.vendor_id, row.vendor_name): row for row in existing_vendors
    }

    # Validate every supplied row_id resolves to an active row of THIS
    # budget -- prevents one budget from mutating another budget's rows.
    unknown_vendor_row_ids = (
        payload_vendors_by_row_id.keys() - existing_vendors_by_id.keys()
    )
    if unknown_vendor_row_ids:
        return ErrorResponse(
            code=400,
            message=(
                f"Vendor row_id {sorted(unknown_vendor_row_ids)} is not an "
                f"active row of this budget."
            ),
            success=False,
        )

    touched_vendor_row_ids: set[int] = set()

    # Pass 1: row_id-targeted updates (can change identity fields).
    for rid, v in payload_vendors_by_row_id.items():
        row = existing_vendors_by_id[rid]
        rate = Decimal(str(v.rate))
        row.vendor_type = v.vendor_type
        row.vendor_id = v.vendor_id
        row.vendor_name = v.vendor_name if v.vendor_id is None else None
        row.rate = rate
        row.number_of_sites = v.number_of_sites
        row.total_cost = rate * Decimal(v.number_of_sites)
        touched_vendor_row_ids.add(rid)

    # Pass 2: natural-key upsert for items without row_id. Skip any key
    # whose existing row was already claimed via row_id above.
    for key, v in payload_vendors_by_key.items():
        rate = Decimal(str(v.rate))
        total = rate * Decimal(v.number_of_sites)
        row = existing_vendors_by_key.get(key)
        if row is not None and row.id not in touched_vendor_row_ids:
            row.vendor_type = v.vendor_type
            row.rate = rate
            row.number_of_sites = v.number_of_sites
            row.total_cost = total
            touched_vendor_row_ids.add(row.id)
        else:
            db.add(
                BudgetVendor(
                    id=generate_random_digit_id(employees_db),
                    budget_id=budget_id,
                    vendor_type=v.vendor_type,
                    vendor_id=v.vendor_id,
                    vendor_name=v.vendor_name if v.vendor_id is None else None,
                    rate=rate,
                    number_of_sites=v.number_of_sites,
                    total_cost=total,
                    added_by=employee_id,
                    is_active=1,
                )
            )

    # Soft-delete any active row left untouched (= removed by client).
    for row in existing_vendors:
        if row.id not in touched_vendor_row_ids:
            row.is_active = 0

    # ---------------- Materials: row_id-first upsert ----------------------
    existing_materials = (
        db.query(BudgetMaterial)
        .filter(
            BudgetMaterial.budget_id == budget_id,
            BudgetMaterial.is_active == 1,
        )
        .all()
    )
    existing_materials_by_id = {row.id: row for row in existing_materials}
    existing_materials_by_key = {
        _material_key(row.material_id, row.item_name, row.unit): row
        for row in existing_materials
    }

    unknown_material_row_ids = (
        payload_materials_by_row_id.keys() - existing_materials_by_id.keys()
    )
    if unknown_material_row_ids:
        return ErrorResponse(
            code=400,
            message=(
                f"Material row_id {sorted(unknown_material_row_ids)} is not "
                f"an active row of this budget."
            ),
            success=False,
        )

    touched_material_row_ids: set[int] = set()

    def _resolve_material_fields(m):
        """Snapshot name/unit/unit_cost from inventory master when needed.

        Returns (item_name, unit, qty, unit_cost) or an ErrorResponse on
        missing master fields.
        """
        master = (
            inventory_master_by_id.get(m.material_id)
            if m.material_id is not None
            else None
        )
        item_name = m.item_name or (master.name if master else None)
        unit = m.unit or (master.unit if master else None)
        unit_cost_value = (
            m.unit_cost
            if m.unit_cost is not None
            else (float(master.unit_cost) if master else 0.0)
        )
        if not item_name or not unit:
            return ErrorResponse(
                code=400,
                message=(
                    "Inventory item is missing name or unit -- contact your "
                    "administrator before referencing it in a budget."
                ),
                success=False,
            )
        return (
            item_name,
            unit,
            Decimal(str(m.quantity)),
            Decimal(str(unit_cost_value)),
        )

    # Pass 1: row_id-targeted updates (can change identity fields).
    for rid, m in payload_materials_by_row_id.items():
        resolved = _resolve_material_fields(m)
        if isinstance(resolved, ErrorResponse):
            return resolved
        item_name, unit, qty, unit_cost = resolved
        row = existing_materials_by_id[rid]
        row.material_id = m.material_id
        row.item_name = item_name
        row.unit = unit
        row.quantity = qty
        row.unit_cost = unit_cost
        row.total_cost = qty * unit_cost
        touched_material_row_ids.add(rid)

    # Pass 2: natural-key upsert for items without row_id.
    for key, m in payload_materials_by_key.items():
        resolved = _resolve_material_fields(m)
        if isinstance(resolved, ErrorResponse):
            return resolved
        item_name, unit, qty, unit_cost = resolved
        row = existing_materials_by_key.get(key)
        if row is not None and row.id not in touched_material_row_ids:
            row.material_id = m.material_id
            row.item_name = item_name
            row.unit = unit
            row.quantity = qty
            row.unit_cost = unit_cost
            row.total_cost = qty * unit_cost
            touched_material_row_ids.add(row.id)
        else:
            db.add(
                BudgetMaterial(
                    id=generate_random_digit_id(employees_db),
                    budget_id=budget_id,
                    material_id=m.material_id,
                    item_name=item_name,
                    unit=unit,
                    quantity=qty,
                    unit_cost=unit_cost,
                    total_cost=qty * unit_cost,
                    vendor_id=None,
                    added_by=employee_id,
                    is_active=1,
                )
            )

    # Soft-delete any active row left untouched (= removed by client).
    for row in existing_materials:
        if row.id not in touched_material_row_ids:
            row.is_active = 0

    # ---------------- Snapshot + response ----------------
    db.flush()
    recompute_budget_snapshot(db, budget)
    db.commit()
    db.refresh(budget)

    children = fetch_budget_children(db, budget.id)
    refs = fetch_employees_refs(
        employees_db,
        vendor_ids={v.vendor_id for v in children["vendors"] if v.vendor_id},
    )
    material_ids = {
        m.material_id
        for m in children["materials"]
        if m.material_id
    }
    if material_ids:
        refs["inventory_items"] = {
            it.id: it
            for it in db.query(InventoryItem)
            .filter(InventoryItem.id.in_(material_ids))
            .all()
        }
    else:
        refs["inventory_items"] = {}
    return SuccessResponse(
        code=200,
        message="Project scope saved successfully.",
        data=build_scope_response(
            budget,
            children["vendors"],
            children["materials"],
            refs,
        ),
    )
