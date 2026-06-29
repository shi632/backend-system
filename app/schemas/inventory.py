"""Pydantic schemas for the inventory module."""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from app.validators.common_validators import PaginationSchema


# ── Sync ──


class InventorySyncRequest(BaseModel):
    """Body for POST /inventory/sync/zoho."""

    sync_type: Literal["full", "incremental"] = Field(
        default="full",
        description="full = fetch everything + soft-delete missing; incremental = only modified",
    )


# ── Stock Register list filters ──


class InventoryItemFilters(PaginationSchema):
    """
    Filters for GET /inventory (Stock Register).
    All multi-value fields accept CSV.
    `search` is a single ILIKE term across name, sku, description.
    """

    search: Optional[str] = Field(
        default=None,
        description="ILIKE term across item name, SKU, description",
    )
    category: Optional[str] = Field(
        default=None,
        description=(
            "CSV of ItemCategory codes (1..5) or labels (e.g. 'Electrical,Civil'). "
            "Unknown tokens are ignored."
        ),
    )
    is_active: Optional[int] = Field(
        default=1,
        description="1=active (default), 0=soft-deleted, omit to fetch both",
    )
    is_export: Optional[bool] = Field(
        default=False,
        description="true → return ALL rows ignoring pagination (for CSV/Excel export)",
    )


# ── Assign category ──


class AssignItemCategory(BaseModel):
    """Body for POST /inventory/{id}/category."""

    category_code: Optional[int] = Field(
        default=None,
        description=(
            "ItemCategory code from the fixed enum: "
            "1=Electrical, 2=Civil, 3=Mechanical, 4=Safety, 5=General. "
            "Pass null to clear the current category."
        ),
    )


# ── Item consumption (used inside work-end payload) ──


class ItemUsageInput(BaseModel):
    """
    One line in the `items_used` array on the end-work payload.

    No `unit` — that's on the item master.
    No `site_id` / `project_id` / `employee_id` — derived from work_site.
    """

    item_id: int = Field(..., description="inventory_items.id")
    quantity: float = Field(
        ...,
        gt=0,
        description="Quantity consumed (must be > 0). Supports decimals (e.g. 2.5 bags).",
    )

    @model_validator(mode="before")
    @classmethod
    def check_required(cls, values):
        if not isinstance(values, dict):
            return values
        if "item_id" not in values or values["item_id"] is None:
            raise PydanticCustomError("custom", "item_id is required.")
        if not isinstance(values["item_id"], int):
            raise PydanticCustomError("custom", "item_id must be an integer.")
        qty = values.get("quantity")
        if qty is None:
            raise PydanticCustomError("custom", "quantity is required.")
        try:
            qty_f = float(qty)
        except (TypeError, ValueError):
            raise PydanticCustomError("custom", "quantity must be a number.")
        if qty_f <= 0:
            raise PydanticCustomError("custom", "quantity must be greater than zero.")
        return values


# ── Reorder Alerts filters ──


class InventoryAlertFilters(PaginationSchema):
    """Filters for GET /inventory/alerts (Reorder Alerts tab)."""

    search: Optional[str] = Field(
        default=None,
        description="ILIKE term across item name, SKU, description",
    )
    category: Optional[str] = Field(
        default=None,
        description="CSV of ItemCategory codes (1..5) or labels",
    )
    project_id: Optional[int] = Field(
        default=None,
        description="Restrict alerts to items assigned to this project",
    )
    status: Optional[str] = Field(
        default=None,
        description=(
            "CSV of 'low' / 'out' (or codes 2 / 3). Default = both Low + Out. "
            "IN_STOCK rows never appear in this feed."
        ),
    )
    is_export: Optional[bool] = Field(
        default=False, description="true → return all rows ignoring pagination"
    )


# ── Movement Log filters ──


class InventoryMovementFilters(PaginationSchema):
    """Filters for GET /inventory/movements (Movement Log)."""

    search: Optional[str] = Field(
        default=None,
        description="ILIKE term across item name, SKU",
    )
    category: Optional[str] = Field(
        default=None,
        description="CSV of ItemCategory codes (1..5) or labels (e.g. 'Electrical,Civil')",
    )
    item_id: Optional[int] = None
    project_id: Optional[int] = None
    site_id: Optional[int] = None
    employee_id: Optional[int] = None
    vendor_id: Optional[int] = None
    date_from: Optional[str] = Field(
        default=None, description="ISO date (YYYY-MM-DD) lower bound for movement_date"
    )
    date_to: Optional[str] = Field(
        default=None, description="ISO date (YYYY-MM-DD) upper bound for movement_date"
    )
    is_export: Optional[bool] = Field(
        default=False, description="true → return all rows ignoring pagination"
    )


# ── Assign item to projects (multi-select) ──


class AssignItemProjectInput(BaseModel):
    """One (project_id, threshold) entry in the assign-to-projects payload."""

    project_id: int = Field(..., description="projects.id this item is assigned to")
    min_stock_threshold: Optional[float] = Field(
        default=None,
        ge=0,
        description=(
            "Per-project reorder point. When live in_stock falls AT or BELOW "
            "this value, the item surfaces in GET /inventory/alerts for this "
            "project. Optional — null means no threshold for that project."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def check_project_id(cls, values):
        if not isinstance(values, dict):
            return values
        if "project_id" not in values or values["project_id"] is None:
            raise PydanticCustomError("custom", "project_id is required.")
        if not isinstance(values["project_id"], int):
            raise PydanticCustomError("custom", "project_id must be an integer.")
        mst = values.get("min_stock_threshold")
        if mst is not None:
            try:
                mst_f = float(mst)
            except (TypeError, ValueError):
                raise PydanticCustomError(
                    "custom", "min_stock_threshold must be a number."
                )
            if mst_f < 0:
                raise PydanticCustomError(
                    "custom", "min_stock_threshold cannot be negative."
                )
            values["min_stock_threshold"] = mst_f
        return values


class AssignItemToProjects(BaseModel):
    """
    Body for POST /inventory/{item_id}/assignments.

    An item can be assigned to one OR many projects, each with its own
    reorder threshold. Replace-set semantics: the call sets the item's
    active project list to EXACTLY what's sent — projects already assigned
    but missing from the payload are soft-unassigned.
    """

    projects: List[AssignItemProjectInput] = Field(
        ...,
        min_length=1,
        description="Non-empty list of {project_id, min_stock_threshold} entries.",
    )

    @model_validator(mode="before")
    @classmethod
    def check_required(cls, values):
        if not isinstance(values, dict):
            return values
        projects = values.get("projects")
        if not isinstance(projects, list) or not projects:
            raise PydanticCustomError(
                "custom", "projects must be a non-empty list."
            )
        return values