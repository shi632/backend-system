"""Pydantic schemas for the vendor module."""

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from app.utils.response import AddedByResponse
from app.validators.common_validators import PaginationSchema


# ── Zoho OAuth ──


class ZohoCallbackQuery(BaseModel):
    """Query params received on the Zoho redirect_uri after user authorizes."""

    code: str = Field(..., description="Auth code returned by Zoho — single-use, ~10 min validity")


# ── Sync ──


class SyncRequest(BaseModel):
    sync_type: Literal["full", "incremental"] = Field(
        default="full",
        description="full = fetch everything + soft-delete missing; incremental = only modified",
    )


# ── Vendor list filters ──


class VendorFilters(PaginationSchema):
    """
    Vendor list filters.
    All ID-style fields accept comma-separated values (CSV) e.g. "Service,Transporter".
    `search` is a single ILIKE term applied across display_name, company_name,
    vendor_code, gst_number, email, mobile.
    """

    search: Optional[str] = None
    vendor_type: Optional[str] = Field(
        default=None,
        description="CSV of vendor type names e.g. 'Service,Transporter'",
    )
    status: Optional[str] = Field(default=None, description="CSV of status codes")
    gst_number: Optional[str] = Field(default=None, description="CSV of GST numbers")
    pan_number: Optional[str] = Field(default=None, description="CSV of PAN numbers")
    is_active: Optional[int] = Field(
        default=1,
        description="1=active (default), 0=soft-deleted, omit to fetch all",
    )


# ── Assign vendor type (single string from frontend) ──


class AssignVendorType(BaseModel):
    vendor_type_code: Optional[int] = Field(
        default=None,
        description=(
            "Vendor type code from the fixed enum: "
            "1=Service (Subcontractor), 2=Transporter, 3=Monthly Cab, "
            "4=Procurement (Material), 5=Time Activity (Resource). "
            "Pass null to unassign."
        ),
    )


class ToggleVendorLogin(BaseModel):
    """Body for POST /vendor/toggle-login/{id}."""

    is_enabled: bool = Field(
        ...,
        description=(
            "true → enable login (first time generates a password, creates the "
            "Supabase Auth user, and emails credentials to vendor.email; subsequent "
            "re-enables only flip the flag). false → disable login (flips flag only; "
            "Supabase user is preserved so re-enabling later keeps the same credentials)."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def check_required(cls, values):
        if not isinstance(values, dict):
            return values
        if "is_enabled" not in values or values["is_enabled"] is None:
            raise PydanticCustomError("custom", "is_enabled is required.")
        if not isinstance(values["is_enabled"], bool):
            raise PydanticCustomError("custom", "is_enabled must be a boolean.")
        return values


# ─────────────────────────────────────────────────────────────
# Vendor work assignment — mirrors AssignWorkRequest for employees
# ─────────────────────────────────────────────────────────────


class VWActivityInput(BaseModel):
    id: int

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Activity ID is required")
        if not isinstance(values["id"], int):
            raise PydanticCustomError("custom", "Activity ID must be an integer")
        return values


class VWTypeInput(BaseModel):
    id: int
    activity: List[VWActivityInput]

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Type ID is required")
        if not isinstance(values["id"], int):
            raise PydanticCustomError("custom", "Type ID must be an integer")
        if (
            "activity" not in values
            or not isinstance(values["activity"], list)
            or not values["activity"]
        ):
            raise PydanticCustomError("custom", "Activity list is required")
        return values


class VWSiteInput(BaseModel):
    id: int

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Site ID is required")
        if not isinstance(values["id"], int):
            raise PydanticCustomError("custom", "Site ID must be an integer")
        return values


class VendorInput(BaseModel):
    id: int
    site: List[VWSiteInput]
    type: List[VWTypeInput]

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Vendor ID is required")
        if not isinstance(values["id"], int):
            raise PydanticCustomError("custom", "Vendor ID must be an integer")
        if (
            "site" not in values
            or not isinstance(values["site"], list)
            or not values["site"]
        ):
            raise PydanticCustomError("custom", "Site list is required")
        if (
            "type" not in values
            or not isinstance(values["type"], list)
            or not values["type"]
        ):
            raise PydanticCustomError("custom", "Type list is required")
        return values


class VendorAssignWorkRequest(BaseModel):
    po_id: int
    client_id: int
    project_id: int
    circle_id: int
    vendor: List[VendorInput]

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "client_id" not in values or values["client_id"] is None:
            raise PydanticCustomError("custom", "Client ID is required")
        if not isinstance(values["client_id"], int):
            raise PydanticCustomError("custom", "Client ID must be an integer")
        if "project_id" not in values or values["project_id"] is None:
            raise PydanticCustomError("custom", "Project ID is required")
        if not isinstance(values["project_id"], int):
            raise PydanticCustomError("custom", "Project ID must be an integer")
        if "circle_id" not in values or values["circle_id"] is None:
            raise PydanticCustomError("custom", "Circle ID is required")
        if not isinstance(values["circle_id"], int):
            raise PydanticCustomError("custom", "Circle ID must be an integer")
        if (
            "vendor" not in values
            or not isinstance(values["vendor"], list)
            or not values["vendor"]
        ):
            raise PydanticCustomError("custom", "Vendor list is required")
        if "po_id" not in values or values["po_id"] is None:
            raise PydanticCustomError("custom", "PO ID is required")
        if not isinstance(values["po_id"], int):
            raise PydanticCustomError("custom", "PO ID must be an integer")
        return values


# ── Response schemas ──


class VWActivityResponse(BaseModel):
    id: int
    name: str


class VWTypeResponse(BaseModel):
    id: int
    name: str
    activity: List[VWActivityResponse]


class VWSiteResponse(BaseModel):
    id: int
    site_id: str
    name: str


class VendorEntityResponse(BaseModel):
    id: int
    vendor_code: Optional[str] = None
    name: str
    site: List[VWSiteResponse]
    type: List[VWTypeResponse]
    status: str
    assigned_by: AddedByResponse
    created_at: datetime


class VWClientResponse(BaseModel):
    id: int
    name: str


class VWProjectResponse(BaseModel):
    id: int
    name: str


class VWCircleResponse(BaseModel):
    id: int
    name: str


# ── List filters ──


# ── Shared batch-action body for accept / end / submit-l1 / approve-l1 / accept-l2 ──


class VendorWorkBatchAction(BaseModel):
    vendor_work_assignment_ids: List[int] = Field(
        ...,
        description="List of vendor_work_assignments.id values to act on (must be non-empty).",
    )
    remarks: Optional[str] = Field(
        default=None, description="Optional remark recorded with the action."
    )

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        ids = values.get("vendor_work_assignment_ids") if isinstance(values, dict) else None
        if not isinstance(ids, list) or not ids:
            raise PydanticCustomError(
                "custom",
                "vendor_work_assignment_ids must be a non-empty list of integers.",
            )
        for i in ids:
            if not isinstance(i, int):
                raise PydanticCustomError(
                    "custom",
                    "vendor_work_assignment_ids must contain integers only.",
                )
        return values


class VendorWorkAssignmentFilters(PaginationSchema):
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    date: Optional[str] = None
    vendor_id: Optional[str] = None
    assigned_by: Optional[str] = None
    project_id: Optional[str] = None
    site_id: Optional[str] = None
    type_id: Optional[str] = None
    activity_id: Optional[str] = None
    status: Optional[str] = None
    po_id: Optional[str] = None
    visit_no: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
    circle_code: Optional[str] = None
    search: Optional[str] = None
