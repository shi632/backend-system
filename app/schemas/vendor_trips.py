"""Pydantic schemas for vendor trips (transporter + monthly-cab)."""

from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from app.crud.vendors.trips.constants import VehicleType
from app.validators.common_validators import PaginationSchema


# ── Trip leg (one waypoint hop) ──


class TripLegInput(BaseModel):
    from_location: str = Field(..., min_length=1)
    from_site_id: Optional[int] = Field(
        default=None,
        description=(
            "Integer PK of a row in the master sites table (projects DB). "
            "Optional — leave null for free-text origin/destination."
        ),
    )
    from_odometer: Optional[float] = None

    to_location: str = Field(..., min_length=1)
    to_site_id: Optional[int] = Field(
        default=None,
        description="Integer PK of a row in the master sites table (projects DB). Optional.",
    )
    to_odometer: Optional[float] = None

    leg_km: Optional[float] = Field(
        default=None,
        description="If null, computed from to_odometer - from_odometer",
    )


# ── Create / Update trip ──


class TripFormPayload(BaseModel):
    """
    JSON body of the multipart form (sent in the `data` field).

    Vendor type ('Transporter' / 'Monthly Cab') drives field expectations:
    - Transporter trips usually have multiple legs.
    - Monthly Cab trips usually have one leg (a single from→to).
    Both store legs in the same vendor_transport_trip_legs table for uniformity.
    """

    vendor_id: int
    trip_date: date
    vehicle_no: Optional[str] = None
    vehicle_type: Optional[str] = Field(
        default=None,
        description="Vehicle classification. One of: 'private' or 'commercial' (case-insensitive).",
    )
    driver_name: Optional[str] = None

    rate_per_km: Optional[float] = Field(
        default=None,
        description="Per-trip dynamic rate. Required when not saving as draft.",
    )

    legs: List[TripLegInput] = Field(default_factory=list)

    cargo_details: Optional[str] = None
    weight_kg: Optional[float] = None
    remarks: Optional[str] = None

    is_draft: bool = Field(
        default=False,
        description="True → saved as draft (status=0). False → submit (status=1).",
    )

    # Attachment file-keys map. The matching multipart fields contain the actual
    # files. Pattern mirrors how /create-claim handles attachments.
    attachments: Optional[dict] = Field(
        default=None,
        description=(
            'Optional map: {"start_odometer": "<file_key>", "end_odometer": "<file_key>"}. '
            'The named file_keys must match multipart file fields in the same form.'
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def check_required(cls, values):
        if not isinstance(values, dict):
            return values
        if not values.get("vendor_id"):
            raise PydanticCustomError("custom", "vendor_id is required.")
        if not values.get("trip_date"):
            raise PydanticCustomError("custom", "trip_date is required.")
        if values.get("vehicle_type") not in (None, ""):
            try:
                values["vehicle_type"] = VehicleType.normalize(values.get("vehicle_type"))
            except ValueError as e:
                raise PydanticCustomError("custom", str(e))
        legs = values.get("legs") or []
        is_draft = bool(values.get("is_draft"))
        if not is_draft:
            if not legs:
                raise PydanticCustomError(
                    "custom",
                    "At least one leg (from→to) is required to submit a trip.",
                )
            if values.get("rate_per_km") in (None, ""):
                raise PydanticCustomError(
                    "custom", "rate_per_km is required to submit a trip."
                )
        return values


# ── List filters ──


class TripFilters(PaginationSchema):
    """
    Filters for GET /vendor/trips. Mirrors the overview-page filter set.
    """

    status: Optional[str] = Field(
        default=None,
        description=(
            "CSV of status codes. 0=DRAFT, 1=PENDING_ACCEPTANCE, 2=IN_PROGRESS, "
            "3=READY_TO_SUBMIT, 4=L1_REVIEW, 5=L1_APPROVED, 6=L2_ACCEPTED, 7=BILLED"
        ),
    )
    vendor_id: Optional[str] = Field(default=None, description="CSV of vendor IDs")
    vendor_type: Optional[str] = Field(
        default=None,
        description="CSV of vendor type names — e.g. 'Transporter,Monthly Cab'",
    )
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    period: Optional[str] = Field(
        default=None,
        description="Convenience preset: 'this_month' | 'last_month' | 'last_30_days'.",
    )
    vehicle_no: Optional[str] = None
    vehicle_type: Optional[str] = Field(
        default=None,
        description="CSV of vehicle types. One or more of: 'private', 'commercial'.",
    )
    driver_name: Optional[str] = None
    search: Optional[str] = Field(
        default=None,
        description="ILIKE across vehicle_no, vehicle_type, driver_name, cargo_details, remarks, vendor name",
    )
    is_export: Optional[bool] = False
    columns: Optional[str] = None


# ── Batch action body for the 5 approval endpoints ──


class TripBatchAction(BaseModel):
    """Body for /vendor/trips/accept, end, submit-l1, approve-l1, accept-l2."""

    vendor_transport_trip_ids: List[int] = Field(
        ...,
        description="Trip IDs to act on (must be non-empty).",
    )
    remarks: Optional[str] = None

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
        return values


