"""Pydantic schemas for vendor bills (and Zoho webhook payloads)."""

from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from app.validators.common_validators import PaginationSchema


# ── Generate bill ──


class GenerateVendorBillRequest(BaseModel):
    """Body for POST /vendor/bills/generate."""

    vendor_work_assignment_ids: List[int] = Field(
        ...,
        description="L2_ACCEPTED assignment IDs to bill. All must belong to one vendor.",
    )
    bill_number: str = Field(
        ...,
        min_length=1,
        description="Vendor's invoice number (the Bill# field on Zoho's New Bill screen).",
    )
    bill_date: date
    due_date: Optional[date] = None
    notes: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def check_required(cls, values):
        if not isinstance(values, dict):
            return values
        ids = values.get("vendor_work_assignment_ids")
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
        bill_number = values.get("bill_number")
        if not isinstance(bill_number, str) or not bill_number.strip():
            raise PydanticCustomError("custom", "bill_number is required.")
        if not values.get("bill_date"):
            raise PydanticCustomError("custom", "bill_date is required.")
        return values


# ── Generate trip bill ──


class GenerateTripBillRequest(BaseModel):
    """Body for POST /vendor/trips/generate-bill."""

    vendor_transport_trip_ids: List[int] = Field(
        ...,
        description="L2_ACCEPTED trip IDs to bill. All must belong to one vendor.",
    )
    bill_number: str = Field(
        ...,
        min_length=1,
        description="Vendor's invoice number (Zoho's Bill# field).",
    )
    bill_date: date
    due_date: Optional[date] = None
    notes: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def check_required(cls, values):
        if not isinstance(values, dict):
            return values
        ids = values.get("vendor_transport_trip_ids")
        if not isinstance(ids, list) or not ids:
            raise PydanticCustomError(
                "custom",
                "vendor_transport_trip_ids must be a non-empty list of integers.",
            )
        for i in ids:
            if not isinstance(i, int):
                raise PydanticCustomError(
                    "custom",
                    "vendor_transport_trip_ids must contain integers only.",
                )
        bill_number = values.get("bill_number")
        if not isinstance(bill_number, str) or not bill_number.strip():
            raise PydanticCustomError("custom", "bill_number is required.")
        if not values.get("bill_date"):
            raise PydanticCustomError("custom", "bill_date is required.")
        return values


# ── Bill list filters ──


class VendorBillFilters(PaginationSchema):
    """
    Filters for GET /vendor/bills.
    All CSV-style fields accept comma-separated values. Stats and status counts
    are GLOBAL — independent of filters and pagination.
    """

    status: Optional[str] = Field(
        default=None,
        description=(
            "CSV of int status codes: "
            "1=Unpaid (open/overdue on Zoho), "
            "2=Paid (fully paid on Zoho), "
            "3=Partially Paid (partial payment received). "
            "Omit to fetch all."
        ),
    )

    vendor_id: Optional[str] = Field(default=None, description="CSV of vendor IDs")
    vendor_type: Optional[str] = Field(
        default=None, description="CSV of vendor type names"
    )

    from_date: Optional[str] = Field(default=None, description="bill_date >= YYYY-MM-DD")
    to_date: Optional[str] = Field(default=None, description="bill_date <= YYYY-MM-DD")
    period: Optional[str] = Field(
        default=None,
        description="Convenience preset: 'this_month' | 'last_month' | 'last_30_days'.",
    )

    search: Optional[str] = Field(
        default=None, description="ILIKE on bill_number + vendor name"
    )

    is_export: Optional[bool] = Field(
        default=False,
        description="If true, returns all rows (no pagination), formatted flat for CSV/Excel.",
    )
    columns: Optional[str] = Field(
        default=None,
        description="CSV of column names — when is_export=true, only these columns are returned.",
    )


# ── Webhook payloads (defensive — Zoho payload shape varies per workflow rule) ──


class ZohoBillWebhookPayload(BaseModel):
    """
    Generic shape for Zoho bill webhook events. Zoho's payload format is
    configurable per workflow rule; we accept extra keys and only require
    the bill_id + an event_type discriminator.
    """

    bill_id: Optional[str] = None
    bill_number: Optional[str] = None
    event_type: Optional[str] = None  # e.g. "bill.updated", "bill.deleted"

    model_config = {"extra": "allow"}


class ZohoPaymentWebhookPayload(BaseModel):
    """Generic shape for Zoho vendor-payment webhook events."""

    payment_id: Optional[str] = None
    bill_id: Optional[str] = None
    event_type: Optional[str] = None

    model_config = {"extra": "allow"}
