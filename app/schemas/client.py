import re
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.utils.response import AddedByResponse
from app.validators.common_validators import PaginationSchema


class ClientSyncRequest(BaseModel):
    """Body for POST /client/sync/zoho."""

    sync_type: Literal["full", "incremental"] = Field(
        default="full",
        description="full = fetch all + soft-delete linked rows missing in Zoho; incremental = only modified",
    )


class ClientCreate(BaseModel):
    company_name: str = Field(..., description="Full company name, e.g., Reliance")
    display_name: str = Field(..., description="Short form, e.g., RL for Reliance")
    gst_number: str = Field(..., description="GST number")
    state: str = Field(..., description="State")
    address: str = Field(..., description="Address line 1")
    alternate_address: Optional[str] = None

    @field_validator("company_name", mode="before")
    def validate_company_name(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Company name must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "Company name is required.")
        return val

    @field_validator("display_name", mode="before")
    def validate_display_name(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Display name must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "Display name is required.")
        return val

    @field_validator("gst_number", mode="before")
    def validate_gst_number(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "GST number must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "GST number is required.")
        if not re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][A-Z0-9]{3}$", val):
            raise PydanticCustomError(
                "custom", "Invalid GST number format. Expected format: 22AAAAA0000A1Z5"
            )
        return val

    @field_validator("state", mode="before")
    def validate_place_of_supply(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Place of supply must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "Place of supply is required.")
        return val

    @field_validator("address", mode="before")
    def validate_address_1(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Address must be a string.")
        if not val.strip():
            raise PydanticCustomError("custom", "Address is required.")
        return val

    @field_validator("alternate_address", mode="before")
    def validate_alternate_address(cls, val):
        if not val:
            return None

        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Alternate address must be a string.")

        return val


class ClientResponse(BaseModel):
    id: int
    company_name: str
    display_name: str
    gst_number: Optional[str] = None
    state: Optional[str] = None
    address: Optional[str] = None
    alternate_address: Optional[str] = None
    is_active: Optional[int] = None
    added_by: Optional[AddedByResponse] = None
    created_at: Optional[datetime] = None
    zoho_contact_id: Optional[str] = None
    zoho_synced_at: Optional[datetime] = None


class ClientFilters(PaginationSchema):
    is_active: Optional[int] = None
    company_name: Optional[str] = None
    display_name: Optional[str] = None
    gst_number: Optional[str] = None
    state: Optional[str] = None
    search: Optional[str] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
