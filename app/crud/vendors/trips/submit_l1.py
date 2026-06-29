"""
POST /vendor/trips/submit-l1 — submit ready-to-submit trips for L1 review.
Status: 3 (READY_TO_SUBMIT) → 4 (L1_REVIEW).

Inserts a pending row in vendor_work_approvals (polymorphic — keyed by
vendor_transport_trip_id, leaves vendor_work_assignment_id null).
"""

from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.vendors.trips.constants import VendorTripStatus
from app.crud.vendors.trips.helpers import is_role_allowed_for_trips
from app.models.model import VendorTransportTrip, VendorWorkApproval
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_SOURCE = VendorTripStatus.READY_TO_SUBMIT
_TARGET = VendorTripStatus.L1_REVIEW


def submit_trip_for_l1_review(
    *,
    vendor_transport_trip_ids: List[int],
    remarks: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_trips(current_user):
        return ErrorResponse(code=403, message="You don't have permission to submit trips for L1 review.")
    if not vendor_transport_trip_ids:
        return ErrorResponse(code=400, message="vendor_transport_trip_ids is required.")

    requested_ids = list(dict.fromkeys(vendor_transport_trip_ids))
    errors = []
    succeeded_ids: List[int] = []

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
                        f"Cannot submit — current status is {VendorTripStatus.name(t.status)}, "
                        "expected READY_TO_SUBMIT."
                    ),
                }
            )

    submitter_role = str(current_user.get("role", "")).strip().upper() or "OPS"

    for t in actionable:
        t.status = _TARGET
        approval = VendorWorkApproval(
            id=generate_random_digit_id(employees_db),
            vendor_transport_trip_id=t.id,
            vendor_id=t.vendor_id,
            step=submitter_role,
            approver_id=current_user["employee_id"],
            status=0,
            remarks=remarks,
        )
        attendance_db.add(approval)
        succeeded_ids.append(t.id)

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=f"Submitted {len(succeeded_ids)} of {len(requested_ids)} trip(s) for L1 review.",
        data={
            "succeeded": len(succeeded_ids),
            "failed": len(errors),
            "succeeded_ids": succeeded_ids,
            "errors": errors,
        },
    )
