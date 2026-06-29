"""Step 4 -- Project scope (vendors + materials).

Single bulk-upsert payload covers both vendors and materials. Two response
shapes:

  * `ScopeResponse` / `ScopeData` -- the Step-4 endpoint's own response.
  * `VendorsOut` / `MaterialsOut` -- slim per-section builders used by
    `FullBudgetOut` (Step-6 aggregate).
"""

from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.utils.utils import normalize_string
from app.crud.vendors.constants import VendorType

from ._common import _validate_non_negative_number, _validate_positive_int


# ===========================================================================
# Request payloads
# ===========================================================================
class ScopeVendorItem(BaseModel):
    """One vendor scope row.

    Either an existing master vendor (`vendor_id` set) or a free-text new
    one (`vendor_name` set). The server infers which case applies from the
    `vendor_id` presence -- the client does NOT send an `is_existing` flag.

    `row_id` is the originating `budget_vendors.id` returned by the GET
    response. When supplied the server updates that row in place -- this is
    the only way to rename a free-text vendor without losing audit history
    (the natural-key path would soft-delete the old row + insert a new one).
    """

    row_id: Optional[int] = None
    vendor_id: Optional[int] = None
    vendor_name: Optional[str] = None
    vendor_type: str
    rate: float
    number_of_sites: int

    @field_validator("row_id", mode="before")
    @classmethod
    def _row(cls, v):
        if v in (None, 0):
            return None
        return _validate_positive_int(v, "row_id", allow_zero=False)

    @field_validator("vendor_id", mode="before")
    @classmethod
    def _vid(cls, v):
        if v in (None, 0):
            return None
        return _validate_positive_int(v, "vendor_id", allow_zero=False)

    @field_validator("vendor_name", mode="before")
    @classmethod
    def _vname(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "vendor_name must be a string.")
        return normalize_string(v)

    @field_validator("vendor_type", mode="before")
    @classmethod
    def _vtype(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            raise PydanticCustomError("custom", "vendor_type is required.")
        # Accept either the canonical NAME ("SERVICE", "TRANSPORTER", ...)
        # or the int code (1..5). Reject anything else so the API stays
        # in sync with `VendorType` -- the single source of truth.
        if isinstance(v, str):
            normalized = normalize_string(v).upper()
            if normalized not in VendorType.NAMES:
                raise PydanticCustomError(
                    "custom",
                    f"vendor_type must be one of "
                    f"{sorted(VendorType.NAMES.keys())}.",
                )
            return normalized
        if isinstance(v, int) and not isinstance(v, bool):
            if v not in VendorType.LABELS:
                raise PydanticCustomError(
                    "custom",
                    f"vendor_type code must be one of "
                    f"{sorted(VendorType.LABELS.keys())}.",
                )
            # Store the canonical NAME so downstream readers don't need
            # the master to interpret a raw int.
            for name, code in VendorType.NAMES.items():
                if code == v:
                    return name
        raise PydanticCustomError(
            "custom",
            f"vendor_type must be one of {sorted(VendorType.NAMES.keys())}.",
        )

    @field_validator("rate", mode="before")
    @classmethod
    def _rate(cls, v):
        return _validate_non_negative_number(v, "rate")

    @field_validator("number_of_sites", mode="before")
    @classmethod
    def _nos(cls, v):
        return _validate_positive_int(v, "number_of_sites", allow_zero=True)

    @model_validator(mode="after")
    def _exactly_one_identifier(self):
        if self.vendor_id is None and self.vendor_name is None:
            raise PydanticCustomError(
                "custom",
                "Either vendor_id (existing master) or vendor_name (new vendor) is required.",
            )
        return self


class ScopeMaterialItem(BaseModel):
    """One material/procurement line.

    Either an existing inventory master item (`material_id` set) or a
    free-text new line (`item_name` + `unit` provided). The server infers
    which case applies from `material_id` presence -- the client does NOT
    send an `is_existing` flag.

    When `material_id` is set, `item_name`, `unit` and `unit_cost` may be
    omitted and will be snapshotted from the inventory master at save
    time; if supplied they override the master snapshot (lets the planner
    pin a negotiated rate per budget). `quantity` is always required.

    `row_id` is the originating `budget_materials.id` returned by the GET
    response. When supplied the server updates that row in place -- this
    is the only way to rename / re-unit a free-text material without
    losing the row id (the natural-key path would soft-delete + re-insert).
    """

    row_id: Optional[int] = None
    material_id: Optional[int] = None
    item_name: Optional[str] = None
    unit: Optional[str] = None
    quantity: float
    unit_cost: Optional[float] = None

    @field_validator("row_id", mode="before")
    @classmethod
    def _row(cls, v):
        if v in (None, 0):
            return None
        return _validate_positive_int(v, "row_id", allow_zero=False)

    @field_validator("material_id", mode="before")
    @classmethod
    def _mid(cls, v):
        if v in (None, 0):
            return None
        return _validate_positive_int(v, "material_id", allow_zero=False)

    @field_validator("item_name", "unit", mode="before")
    @classmethod
    def _strs(cls, v, info):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", f"{info.field_name} must be a string.")
        return normalize_string(v)

    @field_validator("quantity", mode="before")
    @classmethod
    def _qty(cls, v):
        return _validate_non_negative_number(v, "quantity")

    @field_validator("unit_cost", mode="before")
    @classmethod
    def _unit_cost(cls, v):
        if v is None:
            return None
        return _validate_non_negative_number(v, "unit_cost")

    @model_validator(mode="after")
    def _identity_complete(self):
        # Free-text new material -- the client must provide name + unit +
        # unit_cost (nothing to resolve from a master).
        if self.material_id is None:
            missing = [
                name
                for name, value in (
                    ("item_name", self.item_name),
                    ("unit", self.unit),
                    ("unit_cost", self.unit_cost),
                )
                if value is None
            ]
            if missing:
                raise PydanticCustomError(
                    "custom",
                    "For a new material, " + ", ".join(missing) + " is required.",
                )
        return self


class ScopeBulkUpsert(BaseModel):
    """Bulk upsert for the budget's vendor + material scope.

    Resolution per item is row_id-first:
      * If `row_id` is set, the server targets that existing row in place
        -- safe for renames (e.g. rewording a free-text material) without
        losing the row id / audit history.
      * Otherwise the server falls back to natural-key matching:
        `vendor_id` (else case-folded `vendor_name`) for vendors and
        `material_id` (else case-folded `(item_name, unit)`) for materials.

    Existing active rows whose `id` was neither referenced by `row_id` nor
    matched on natural-key are soft-deleted -- the payload is still the
    authoritative full list for the budget.
    """

    vendors: List[ScopeVendorItem] = Field(default_factory=list)
    materials: List[ScopeMaterialItem] = Field(default_factory=list)


# ===========================================================================
# Step 4 -- Typed response
# ===========================================================================
class ScopeVendorOut(BaseModel):
    id: int
    vendor_id: Optional[int] = None
    vendor_name: Optional[str] = None
    is_existing: bool
    vendor_type: str
    rate: float
    number_of_sites: int
    total_cost: float


class ScopeMaterialOut(BaseModel):
    id: int
    material_id: Optional[int] = None
    item_name: str
    unit: str
    quantity: float
    unit_cost: float
    total_cost: float
    is_existing: bool
    # Master snapshot helpers (only populated when `material_id` is set
    # and the inventory master row still exists). Lets the frontend show
    # a category / SKU pill next to the line without a follow-up call.
    sku: Optional[str] = None
    category_code: Optional[int] = None


class ScopeData(BaseModel):
    budget_id: int
    projected_vendor_cost: float
    projected_material_cost: float
    vendors: List[ScopeVendorOut] = Field(default_factory=list)
    materials: List[ScopeMaterialOut] = Field(default_factory=list)


class ScopeResponse(BaseModel):
    code: int = 200
    message: str = "Project scope saved successfully."
    success: bool = True
    # Optional so the same response_model is reusable for ErrorResponse /
    # unauthenticated early-returns (which carry data=None).
    data: Optional[ScopeData] = None


# ===========================================================================
# Legacy slim shapes used by `FullBudgetOut` (Step-6 aggregate)
# ===========================================================================
class VendorOut(BaseModel):
    id: int
    vendor_type: Optional[str] = None
    vendor_id: Optional[int] = None
    vendor_name: Optional[str] = None
    is_existing: bool = False
    rate: float = 0.0
    number_of_sites: Optional[int] = None
    total_cost: float = 0.0
    notes: Optional[str] = None


class VendorsOut(BaseModel):
    budget_id: int
    projected_vendor_cost: float = 0.0
    vendors: List[VendorOut] = []


class MaterialOut(BaseModel):
    id: int
    material_id: Optional[int] = None
    is_existing: bool = False
    item_name: Optional[str] = None
    unit: Optional[str] = None
    quantity: float = 0.0
    unit_cost: float = 0.0
    total_cost: float = 0.0
    vendor_id: Optional[int] = None
    vendor_name: Optional[str] = None
    notes: Optional[str] = None


class MaterialsOut(BaseModel):
    budget_id: int
    projected_material_cost: float = 0.0
    materials: List[MaterialOut] = []
