"""
POST /vendor/trips — create a new trip (transporter or monthly cab).

Multipart body:
  - field `data` = JSON matching schemas.vendor_trips.TripFormPayload
  - file fields whose keys are referenced from data.attachments (optional)

Modes:
  - is_draft = true  → status = DRAFT (0). Editable, deletable.
  - is_draft = false → status = PENDING_ACCEPTANCE (1). Goes through full
                       approval lifecycle (accept → end → submit-l1 →
                       approve-l1 → accept-l2 → bill).
"""

from typing import Dict, Optional

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.crud.vendors.trips.constants import VendorTripStatus
from app.crud.vendors.trips.helpers import (
    compute_total_km,
    is_role_allowed_for_trips,
    now_utc,
    save_trip_attachment,
)
from app.models.model import (
    Site,
    Vendor,
    VendorTransportTrip,
    VendorTransportTripLeg,
)
from app.schemas.vendor_trips import TripFormPayload
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def create_vendor_trip(
    *,
    payload: TripFormPayload,
    files_by_key: Dict[str, UploadFile],
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_trips(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to create vendor trips."
        )

    # Validate vendor exists
    vendor = (
        employees_db.query(Vendor)
        .filter(Vendor.id == payload.vendor_id, Vendor.is_active == 1)
        .first()
    )
    if not vendor:
        return ErrorResponse(
            code=404, message=f"Vendor {payload.vendor_id} not found or inactive."
        )

    # Validate any referenced site IDs exist in the master sites table (projects DB).
    # Sites are optional — only validate the ones actually provided.
    referenced_site_ids = set()
    for leg in payload.legs or []:
        if leg.from_site_id is not None:
            referenced_site_ids.add(leg.from_site_id)
        if leg.to_site_id is not None:
            referenced_site_ids.add(leg.to_site_id)

    # Odometer sanity check — when both readings are present on a leg the
    # `to` reading must be strictly greater than `from`. Equal values mean
    # zero distance was driven (likely a data-entry mistake); lesser values
    # are physically impossible.
    for idx, leg in enumerate(payload.legs or [], start=1):
        from_odo = leg.from_odometer
        to_odo = leg.to_odometer
        if from_odo is None or to_odo is None:
            continue
        try:
            from_val = float(from_odo)
            to_val = float(to_odo)
        except (TypeError, ValueError):
            return ErrorResponse(
                code=400,
                message=f"Leg {idx}: odometer readings must be numeric.",
            )
        if to_val == from_val:
            return ErrorResponse(
                code=400,
                message=(
                    f"Leg {idx}: end odometer reading cannot be the same as "
                    f"the start reading ({from_val}). Please enter the actual "
                    "end-of-leg reading."
                ),
            )
        if to_val < from_val:
            return ErrorResponse(
                code=400,
                message=(
                    f"Leg {idx}: end odometer ({to_val}) cannot be less than "
                    f"start odometer ({from_val})."
                ),
            )

    if referenced_site_ids:
        existing_ids = {
            row.id
            for row in (
                projects_db.query(Site.id)
                .filter(
                    Site.id.in_(referenced_site_ids),
                    Site.is_active == 1,
                )
                .all()
            )
        }
        missing = referenced_site_ids - existing_ids
        if missing:
            return ErrorResponse(
                code=400,
                message=(
                    "Some site IDs were not found in the master sites list "
                    f"(projects DB): {sorted(missing)}"
                ),
            )

    # Compute totals
    total_km = compute_total_km(payload.legs)
    rate_per_km = float(payload.rate_per_km or 0)
    trip_amount = round(total_km * rate_per_km, 2) if rate_per_km else 0.0

    initial_status = (
        VendorTripStatus.DRAFT
        if payload.is_draft
        else VendorTripStatus.PENDING_ACCEPTANCE
    )
    now = now_utc()

    trip = VendorTransportTrip(
        id=generate_random_digit_id(employees_db),
        vendor_id=payload.vendor_id,
        trip_date=payload.trip_date,
        vehicle_no=payload.vehicle_no,
        vehicle_type=payload.vehicle_type,
        driver_name=payload.driver_name,
        total_km=total_km,
        rate_per_km=rate_per_km if rate_per_km else None,
        trip_amount=trip_amount,
        cargo_details=payload.cargo_details,
        weight_kg=payload.weight_kg,
        remarks=payload.remarks,
        status=initial_status,
        created_by=current_user["employee_id"],
        submitted_at=None if payload.is_draft else now,
    )
    attendance_db.add(trip)
    attendance_db.flush()

    # Insert legs
    for idx, leg in enumerate(payload.legs or [], start=1):
        leg_km = leg.leg_km
        if leg_km is None and leg.from_odometer is not None and leg.to_odometer is not None:
            leg_km = max(0.0, float(leg.to_odometer) - float(leg.from_odometer))
        attendance_db.add(
            VendorTransportTripLeg(
                id=generate_random_digit_id(employees_db),
                vendor_transport_trip_id=trip.id,
                leg_order=idx,
                from_location=leg.from_location,
                from_site_id=leg.from_site_id,
                from_odometer=leg.from_odometer,
                to_location=leg.to_location,
                to_site_id=leg.to_site_id,
                to_odometer=leg.to_odometer,
                leg_km=leg_km or 0,
            )
        )

    # Save attachments (start_odometer, end_odometer) if provided
    attachments = payload.attachments or {}
    start_key = attachments.get("start_odometer") if isinstance(attachments, dict) else None
    end_key = attachments.get("end_odometer") if isinstance(attachments, dict) else None

    start_path = _resolve_and_save(trip.id, "start_odometer", start_key, files_by_key)
    end_path = _resolve_and_save(trip.id, "end_odometer", end_key, files_by_key)

    if start_path:
        trip.start_odometer_filepath = start_path
    if end_path:
        trip.end_odometer_filepath = end_path

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=("Trip saved as draft." if payload.is_draft else "Trip submitted."),
        data={
            "id": trip.id,
            "status": {
                "code": trip.status,
                "label": "DRAFT" if payload.is_draft else "PENDING_ACCEPTANCE",
            },
            "total_km": trip.total_km,
            "rate_per_km": trip.rate_per_km,
            "trip_amount": trip.trip_amount,
            "start_odometer_filepath": trip.start_odometer_filepath,
            "end_odometer_filepath": trip.end_odometer_filepath,
        },
    )


def _resolve_and_save(
    trip_id: int,
    slot: str,
    file_key: Optional[str],
    files_by_key: Dict[str, UploadFile],
) -> Optional[str]:
    """
    Pick the upload for `file_key` from the form's file map, save it under
    static/trip_attachments/<trip_id>/, return the file path.
    """
    if not file_key:
        return None
    upload = files_by_key.get(file_key) or files_by_key.get(f"file_{file_key}")
    if not upload:
        return None
    return save_trip_attachment(trip_id, slot, upload)
