"""
POST /vendor/trips/accept — accept submitted trip(s).
Status: 1 (PENDING_ACCEPTANCE) → 2 (IN_PROGRESS).
Action is performed by the ops team on behalf of the vendor.
Per-trip — only the IDs you send move; partial selections supported.
"""

from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.vendors.trips.constants import VendorTripStatus
from app.crud.vendors.trips.helpers import is_role_allowed_for_trips, now_utc
from app.models.model import VendorTransportTrip
from app.utils.response import ErrorResponse, SuccessResponse


_SOURCE = VendorTripStatus.PENDING_ACCEPTANCE
_TARGET = VendorTripStatus.IN_PROGRESS


def accept_vendor_trip(
    *,
    vendor_transport_trip_ids: List[int],
    remarks: Optional[str],
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_trips(current_user):
        return ErrorResponse(code=403, message="You don't have permission to accept vendor trips.")
    if not vendor_transport_trip_ids:
        return ErrorResponse(code=400, message="vendor_transport_trip_ids is required.")

    requested_ids = list(dict.fromkeys(vendor_transport_trip_ids))
    errors = []
    succeeded_ids: List[int] = []
    now = now_utc()

    trips = (
        attendance_db.query(VendorTransportTrip)
        .filter(
            VendorTransportTrip.id.in_(requested_ids),
            VendorTransportTrip.is_active == 1,
        )
        .all()
    )
    found_ids = {t.id for t in trips}
    for missing_id in set(requested_ids) - found_ids:
        errors.append({"id": missing_id, "reason": "Trip not found."})

    for t in trips:
        if t.status != _SOURCE:
            errors.append(
                {
                    "id": t.id,
                    "reason": (
                        f"Cannot accept — current status is {VendorTripStatus.name(t.status)}, "
                        "expected PENDING_ACCEPTANCE."
                    ),
                }
            )
            continue
        t.status = _TARGET
        t.accepted_at = now
        t.started_at = now
        if remarks:
            t.remarks = (t.remarks + "\n" if t.remarks else "") + f"[accept] {remarks}"
        succeeded_ids.append(t.id)

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=f"Accepted {len(succeeded_ids)} of {len(requested_ids)} trip(s).",
        data={
            "succeeded": len(succeeded_ids),
            "failed": len(errors),
            "succeeded_ids": succeeded_ids,
            "errors": errors,
        },
    )
