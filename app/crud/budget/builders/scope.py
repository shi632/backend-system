"""Step 4 builders -- vendors, materials, combined scope response."""

from typing import Optional

from app.models.model import (
    BudgetMaterial,
    BudgetVendor,
    InventoryItem,
    ProjectBudget,
    Vendor,
)
from app.schemas.budget import (
    MaterialOut,
    MaterialsOut,
    ScopeData,
    ScopeMaterialOut,
    ScopeVendorOut,
    VendorOut,
    VendorsOut,
)

from ._helpers import _ref, _to_float


# ---------------------------------------------------------------------------
# Step 4.1 -- Vendors (legacy slim shapes used by build_full_budget)
# ---------------------------------------------------------------------------
def build_vendor(v: BudgetVendor, refs: dict) -> VendorOut:
    master: Optional[Vendor] = _ref(refs, "vendors", v.vendor_id)
    if v.vendor_id is not None:
        display_name = master.company_name if master else None
    else:
        display_name = v.vendor_name
    return VendorOut(
        id=v.id,
        vendor_type=v.vendor_type,
        vendor_id=v.vendor_id,
        vendor_name=display_name,
        is_existing=v.vendor_id is not None,
        rate=_to_float(v.rate),
        number_of_sites=v.number_of_sites,
        total_cost=_to_float(v.total_cost),
        notes=v.notes,
    )


def build_vendors(
    budget: ProjectBudget, vendors: list[BudgetVendor], refs: dict
) -> VendorsOut:
    return VendorsOut(
        budget_id=budget.id,
        projected_vendor_cost=_to_float(budget.projected_vendor_cost),
        vendors=[build_vendor(v, refs) for v in vendors],
    )


# ---------------------------------------------------------------------------
# Step 4.2 -- Materials
# ---------------------------------------------------------------------------
def build_material(m: BudgetMaterial, refs: dict) -> MaterialOut:
    master_vendor: Optional[Vendor] = _ref(refs, "vendors", m.vendor_id)
    inv: Optional[InventoryItem] = _ref(refs, "inventory_items", m.material_id)
    return MaterialOut(
        id=m.id,
        material_id=m.material_id,
        is_existing=m.material_id is not None,
        item_name=(inv.name if inv else None) or m.item_name,
        unit=(inv.unit if inv else None) or m.unit,
        quantity=_to_float(m.quantity),
        unit_cost=_to_float(m.unit_cost),
        total_cost=_to_float(m.total_cost),
        vendor_id=m.vendor_id,
        vendor_name=master_vendor.company_name if master_vendor else None,
        notes=m.notes,
    )


def build_materials(
    budget: ProjectBudget, materials: list[BudgetMaterial], refs: dict
) -> MaterialsOut:
    return MaterialsOut(
        budget_id=budget.id,
        projected_material_cost=_to_float(budget.projected_material_cost),
        materials=[build_material(m, refs) for m in materials],
    )


# ---------------------------------------------------------------------------
# Step 4 -- Combined scope response (typed -> ScopeData)
# ---------------------------------------------------------------------------
def _build_scope_vendor_out(v: BudgetVendor, refs: dict) -> ScopeVendorOut:
    is_existing = v.vendor_id is not None
    if is_existing:
        master: Optional[Vendor] = _ref(refs, "vendors", v.vendor_id)
        display_name = (
            (master.company_name or master.display_name) if master else None
        )
    else:
        display_name = v.vendor_name
    return ScopeVendorOut(
        id=v.id,
        vendor_id=v.vendor_id,
        vendor_name=display_name,
        is_existing=is_existing,
        vendor_type=v.vendor_type,
        rate=_to_float(v.rate),
        number_of_sites=v.number_of_sites or 0,
        total_cost=_to_float(v.total_cost),
    )


def _build_scope_material_out(m: BudgetMaterial, refs: dict) -> ScopeMaterialOut:
    """Step-4 material output row.

    When `material_id` is set we surface the inventory master snapshot
    (name / unit / sku / category) so the frontend can render a richer
    chip without a separate inventory lookup. The numeric fields
    (`quantity`, `unit_cost`, `total_cost`) always come from the saved
    row so cost figures stay stable across master edits.
    """
    inv: Optional[InventoryItem] = _ref(refs, "inventory_items", m.material_id)
    return ScopeMaterialOut(
        id=m.id,
        material_id=m.material_id,
        item_name=(inv.name if inv else None) or m.item_name,
        unit=(inv.unit if inv else None) or m.unit,
        quantity=_to_float(m.quantity),
        unit_cost=_to_float(m.unit_cost),
        total_cost=_to_float(m.total_cost),
        is_existing=m.material_id is not None,
        sku=inv.sku if inv else None,
        category_code=inv.category_code if inv else None,
    )


def build_scope_response(
    budget: ProjectBudget,
    vendors: list[BudgetVendor],
    materials: list[BudgetMaterial],
    refs: dict,
) -> ScopeData:
    """Typed Step-4 response: vendors + materials in one payload."""
    return ScopeData(
        budget_id=budget.id,
        projected_vendor_cost=_to_float(budget.projected_vendor_cost),
        projected_material_cost=_to_float(budget.projected_material_cost),
        vendors=[_build_scope_vendor_out(v, refs) for v in vendors],
        materials=[_build_scope_material_out(m, refs) for m in materials],
    )
