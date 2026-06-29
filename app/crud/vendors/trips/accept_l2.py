"""
POST /vendor/trips/accept-l2 — L2 acceptance (final approval).
Status: 5 (L1_APPROVED) → 6 (L2_ACCEPTED).
Inserts a fresh approval row keyed on vendor_transport_trip_id.
After this, the trip is eligible for billing.
"""

from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.vendors.trips.constants import VendorTripStatus
from app.crud.vendors.trips.helpers import is_role_allowed_for_trips, now_utc
from app.models.model import VendorTransportTrip, VendorWorkApproval
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_SOURCE = VendorTripStatus.L1_APPROVED
_TARGET = VendorTripStatus.L2_ACCEPTED


def l2_accept_trip(
    *,
    vendor_transport_trip_ids: List[int],
    remarks: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_trips(current_user):
        return ErrorResponse(code=403, message="You don't have permission to L2-accept trips.")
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

    actionable = [t for t in trips if t.status == _SOURCE]
    for t in trips:
        if t.status != _SOURCE:
            errors.append(
                {
                    "id": t.id,
                    "reason": (
                        f"Cannot L2-accept — current status is {VendorTripStatus.name(t.status)}, "
                        "expected L1_APPROVED."
                    ),
                }
            )

    approver_role = str(current_user.get("role", "")).strip().upper() or "ADMIN"

    for t in actionable:
        t.status = _TARGET
        approval = VendorWorkApproval(
            id=generate_random_digit_id(employees_db),
            vendor_transport_trip_id=t.id,
            vendor_id=t.vendor_id,
            step=approver_role,
            approver_id=current_user["employee_id"],
            status=1,
            approved_at=now,
            remarks=remarks,
        )
        attendance_db.add(approval)
        succeeded_ids.append(t.id)

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=f"L2-accepted {len(succeeded_ids)} of {len(requested_ids)} trip(s).",
        data={
            "succeeded": len(succeeded_ids),
            "failed": len(errors),
            "succeeded_ids": succeeded_ids,
            "errors": errors,
        },
    )
