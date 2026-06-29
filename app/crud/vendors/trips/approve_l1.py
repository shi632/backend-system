"""
POST /vendor/trips/approve-l1 — L1 approval.
Status: 4 (L1_REVIEW) → 5 (L1_APPROVED).
Updates the existing pending approval row (matched by vendor_transport_trip_id).
"""

from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.vendors.trips.constants import VendorTripStatus
from app.crud.vendors.trips.helpers import is_role_allowed_for_trips, now_utc
from app.models.model import VendorTransportTrip, VendorWorkApproval
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_SOURCE = VendorTripStatus.L1_REVIEW
_TARGET = VendorTripStatus.L1_APPROVED


def l1_approve_trip(
    *,
    vendor_transport_trip_ids: List[int],
    remarks: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_trips(current_user):
        return ErrorResponse(code=403, message="You don't have permission to L1-approve trips.")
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
                        f"Cannot L1-approve — current status is {VendorTripStatus.name(t.status)}, "
                        "expected L1_REVIEW."
                    ),
                }
            )

    actionable_ids = [t.id for t in actionable]
    pending_rows = (
        attendance_db.query(VendorWorkApproval)
        .filter(
            VendorWorkApproval.vendor_transport_trip_id.in_(actionable_ids),
            VendorWorkApproval.status == 0,
        )
        .order_by(VendorWorkApproval.id.desc())
        .all()
        if actionable_ids
        else []
    )
    pending_by_trip: dict = {}
    for p in pending_rows:
        pending_by_trip.setdefault(p.vendor_transport_trip_id, p)

    approver_role = str(current_user.get("role", "")).strip().upper() or "ADMIN"

    for t in actionable:
        t.status = _TARGET
        pending_row = pending_by_trip.get(t.id)
        if pending_row:
            pending_row.status = 1
            pending_row.step = approver_role
            pending_row.approver_id = current_user["employee_id"]
            pending_row.approved_at = now
            if remarks:
                pending_row.remarks = remarks
        else:
            attendance_db.add(
                VendorWorkApproval(
                    id=generate_random_digit_id(employees_db),
                    vendor_transport_trip_id=t.id,
                    vendor_id=t.vendor_id,
                    step=approver_role,
                    approver_id=current_user["employee_id"],
                    status=1,
                    approved_at=now,
                    remarks=remarks,
                )
            )
        succeeded_ids.append(t.id)

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=f"L1-approved {len(succeeded_ids)} of {len(requested_ids)} trip(s).",
        data={
            "succeeded": len(succeeded_ids),
            "failed": len(errors),
            "succeeded_ids": succeeded_ids,
            "errors": errors,
        },
    )
