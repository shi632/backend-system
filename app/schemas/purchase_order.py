from datetime import date, datetime
from enum import Enum
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.utils.utils import normalize_string
from app.validators.common_validators import PaginationSchema, parse_iso_date


def validate_file_id(val):
    """
    Validate that file_id is not empty or None.
    """
    if not isinstance(val, str):
        raise PydanticCustomError("custom", "File ID must be a string.")

    if not val or val.strip() == "":
        raise PydanticCustomError("custom", "File ID is required.")

    return normalize_string(val)


def validate_mapped_columns(val):
    """
    Validate that mapped_columns is a dictionary and not empty.
    """
    if not isinstance(val, dict):
        raise PydanticCustomError("custom", "Mapped columns must be a dictionary.")

    if not val:
        raise PydanticCustomError("custom", "Mapped columns cannot be empty.")

    return val


class POActivityCreate(BaseModel):
    activity_id: int
    amount: float


class POTypeCreate(BaseModel):
    type_id: int
    activities: Optional[List[POActivityCreate]] = None


class CircleRef(BaseModel):
    id: int
    name: Optional[str] = None


class PurchaseOrderCreate(BaseModel):
    po_number: str
    work_order_number: Optional[str] = None
    field_order: Optional[str] = None
    client_id: int
    project_id: int
    # circle_id: Optional[int] = None
    po_date: Optional[date] = None
    quantity: Optional[int] = None
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    location: Optional[str] = None
    is_milestone_po: Optional[bool] = False
    circles: Optional[List[CircleRef]] = None
    types: Optional[List[POTypeCreate]] = None  # <-- Add this line

    @field_validator("po_number", mode="before")
    @classmethod
    def validate_po_number(cls, v):
        if not v:
            raise PydanticCustomError("custom", "PO number is required.")
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "PO number must be a string.")
        return normalize_string(v)

    @field_validator("work_order_number", "field_order", mode="before")
    @classmethod
    def validate_order_fields(cls, v):
        if not v:
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "Field must be a string.")
        return normalize_string(v)

    @field_validator("client_id", "project_id", mode="before")
    @classmethod
    def validate_ids(cls, v, info):
        field_name = info.field_name.replace("_", " ").capitalize()

        if not isinstance(v, int):
            raise PydanticCustomError("custom", f"{field_name} must be an integer.")
        return v

    # @field_validator("circle_id", mode="before")
    # @classmethod
    # def validate_circle_id(cls, v):
    #     if v is None:
    #         return None
    #     if not isinstance(v, int):
    #         raise PydanticCustomError("custom", "Circle ID must be an integer.")
    #     return v

    @field_validator("quantity", mode="before")
    @classmethod
    def validate_quantity(cls, v):
        if not v:
            return None
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "Quantity must be an integer.")
        return v

    @field_validator("po_date", "valid_from", "valid_to", mode="before")
    @classmethod
    def validate_dates(cls, v, field):
        if not v:
            return None
        return parse_iso_date(value=v, field=field)

    @field_validator("location", mode="before")
    @classmethod
    def validate_location(cls, v):
        if not v:
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "Location must be a string.")
        return normalize_string(v)

    @field_validator("types", mode="before")
    @classmethod
    def types_is_optional_and_valid(cls, val):
        if not val:
            return None
        if not isinstance(val, list):
            raise PydanticCustomError("custom", "Types must be a list")
        for po_type in val:
            if not isinstance(po_type, dict):
                raise PydanticCustomError("custom", "Each type must be a valid object")
            if "type_id" not in po_type:
                raise PydanticCustomError(
                    "custom", "Each type must have a 'type_id' attribute"
                )
            if not isinstance(po_type["type_id"], int):
                raise PydanticCustomError("custom", "Type ID must be an integer")
            if "activities" in po_type and po_type["activities"] is not None:
                if not isinstance(po_type["activities"], list):
                    raise PydanticCustomError(
                        "custom", "Type activities must be a list"
                    )
                for activity in po_type["activities"]:
                    if not isinstance(activity, dict):
                        raise PydanticCustomError(
                            "custom", "Each activity must be a valid object"
                        )
                    if "activity_id" not in activity:
                        raise PydanticCustomError(
                            "custom",
                            "Each activity must have an 'activity_id' attribute",
                        )
                    if not isinstance(activity["activity_id"], int):
                        raise PydanticCustomError(
                            "custom", "Activity ID must be an integer"
                        )
        return val


class PurchaseOrderUpdate(PurchaseOrderCreate):
    pass


class POActivityOut(BaseModel):
    id: int
    name: str
    amount: Optional[float] = None  # <-- Add amount to output


class POTypeOut(BaseModel):
    id: int
    name: str
    activities: Optional[List[POActivityOut]] = None


# class ClonePurchaseOrderRequest(BaseModel):
#     new_po_number: str

#     @field_validator("new_po_number", mode="before")
#     @classmethod
#     def validate_new_po_number(cls, v):
#         if not v:
#             raise PydanticCustomError("custom", " PO number is required.")
#         if not isinstance(v, str):
#             raise PydanticCustomError("custom", " PO number must be a string.")
#         return normalize_string(v)


class PurchaseOrderResponse(BaseModel):
    id: int
    po_number: str
    work_order_number: Optional[str] = None
    field_order: Optional[str] = None
    po_date: Optional[date]
    circle: Optional[dict] = None
    client: Optional[dict] = None
    project: Optional[dict] = None
    quantity: Optional[int]
    valid_from: Optional[date]
    valid_to: Optional[date]
    location: Optional[str]
    created_at: datetime
    types: Optional[List[POTypeOut]] = None
    created_by: Optional[dict] = None
    is_active: Optional[bool] = True

    model_config = {"from_attributes": True}


class PurchaseOrderFilters(PaginationSchema):
    po_number: Optional[str] = None
    project_id: Optional[str] = None
    client_id: Optional[str] = None
    vendor_id: Optional[str] = None
    circle_id: Optional[str] = None
    search: Optional[str] = None
    po_date: Optional[str] = None
    quantity: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
    action: Optional[int] = None  # 0=PENDING, 1=APPROVED, 2=REJECTED
    po_kind: Optional[Literal["client", "vendor"]] = Field(
        default=None,
        description=(
            "Filter by PO kind. 'client' → client POs (synced from Zoho Sales Orders), "
            "'vendor' → vendor POs (synced from Zoho Purchase Orders). Omit → both kinds."
        ),
    )

    @field_validator("action", mode="before")
    @classmethod
    def validate_action(cls, v):
        if v is None:
            return None
        if not isinstance(v, int):
            try:
                v = int(v)
            except (ValueError, TypeError):
                raise PydanticCustomError("custom", "action must be an integer")
        if v not in [0, 1, 2]:
            raise PydanticCustomError(
                "custom", "action must be 0 (PENDING), 1 (APPROVED), or 2 (REJECTED)"
            )
        return v


class POBulkPreview(BaseModel):
    file_id: str
    mapped_columns: dict

    @field_validator("file_id", mode="before")
    def validate_file_id(cls, val):
        """
        Validate that file_id is not empty or None.
        """
        return validate_file_id(val)

    @field_validator("mapped_columns", mode="before")
    def validate_mapped_columns(cls, val):
        """
        Validate that mapped_columns is not empty or None.
        """
        return validate_mapped_columns(val)


class POBulkImport(BaseModel):
    file_id: str
    mapped_columns: dict

    @field_validator("file_id", mode="before")
    def validate_file_id(cls, val):
        """
        Validate that file_id is not empty or None.
        """
        return validate_file_id(val)

    @field_validator("mapped_columns", mode="before")
    def validate_mapped_columns(cls, val):
        """
        Validate that mapped_columns is not empty or None.
        """
        return validate_mapped_columns(val)


# PO Approval Schemas
class POApprovalStatus(int, Enum):
    PENDING = 0
    APPROVED = 1
    REJECTED = 2


class POApprovalRequest(BaseModel):
    po_id: int
    status: POApprovalStatus
    remarks: Optional[str] = None

    @field_validator("po_id", mode="before")
    @classmethod
    def validate_po_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "po_id is required")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "po_id must be an integer")
        return v

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "status is required")
        if not isinstance(v, (int, POApprovalStatus)):
            raise PydanticCustomError("custom", "status must be an integer or POApprovalStatus enum")
        if isinstance(v, int) and v not in [0, 1, 2]:
            raise PydanticCustomError("custom", "status must be 0 (PENDING), 1 (APPROVED), or 2 (REJECTED)")
        return v
    
    @field_validator("remarks", mode="before")
    @classmethod
    def validate_remarks(cls, v):
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "remarks must be a string")
        # Return None for empty strings to store NULL in database
        if v.strip() == "":
            return None
        return v



class POApprovalResponse(BaseModel):
    po_id: int
    step: str
    approver_id: int
    status: int
    remarks: Optional[str]
    approved_at: Optional[datetime]

    model_config = {"from_attributes": True}


class POSyncRequest(BaseModel):
    """Body for POST /po/sync/zoho."""

    sync_type: Literal["full", "incremental"] = Field(
        default="full",
        description=(
            "full = fetch all + skip-and-report SOs whose deps aren't linked; "
            "incremental = same behavior; reserved for future divergence."
        ),
    )


class VendorPOSyncRequest(BaseModel):
    """Body for POST /po/vendor/sync/zoho."""

    sync_type: Literal["full", "incremental"] = Field(
        default="full",
        description=(
            "full = fetch all Zoho Purchase Orders + skip-and-report POs whose "
            "deps (vendor / project / circle) aren't linked; incremental = "
            "same behavior; reserved for future divergence."
        ),
    )


class POActivityAssign(BaseModel):
    activity_id: int
    amount: Optional[float] = None

    @field_validator("activity_id", mode="before")
    @classmethod
    def check_activity_id(cls, v):
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "activity_id must be an integer.")
        return v


class POTypeAssign(BaseModel):
    type_id: int
    activities: Optional[List[POActivityAssign]] = None

    @field_validator("type_id", mode="before")
    @classmethod
    def check_type_id(cls, v):
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "type_id must be an integer.")
        return v


class AssignTypesActivitiesToPO(BaseModel):
    """
    Body for POST /po/{id}/assign-types-activities.

    Mirrors the types/activities portion of update_po. Replace-set semantics
    (old POType / POTypeActivity rows are soft-deactivated, fresh ones are
    inserted from the payload) — same as update_po does today.
    """

    types: List[POTypeAssign] = Field(
        ...,
        min_length=1,
        description="Non-empty list of types with their activities.",
    )

    @field_validator("types", mode="before")
    @classmethod
    def check_types(cls, val):
        if val is None:
            raise PydanticCustomError("custom", "types is required.")
        if not isinstance(val, list):
            raise PydanticCustomError("custom", "types must be a list.")
        if len(val) == 0:
            raise PydanticCustomError(
                "custom", "types must contain at least one type."
            )
        for t in val:
            if not isinstance(t, dict):
                raise PydanticCustomError(
                    "custom", "Each type must be a valid object."
                )
            if "type_id" not in t or not isinstance(t["type_id"], int):
                raise PydanticCustomError(
                    "custom", "Each type must have an integer 'type_id'."
                )
            if "activities" in t and t["activities"] is not None:
                if not isinstance(t["activities"], list):
                    raise PydanticCustomError(
                        "custom", "Type 'activities' must be a list."
                    )
                for a in t["activities"]:
                    if not isinstance(a, dict):
                        raise PydanticCustomError(
                            "custom", "Each activity must be a valid object."
                        )
                    if "activity_id" not in a or not isinstance(
                        a["activity_id"], int
                    ):
                        raise PydanticCustomError(
                            "custom",
                            "Each activity must have an integer 'activity_id'.",
                        )
        return val
