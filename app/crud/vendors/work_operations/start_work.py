"""
Vendor accept-work — moves status PENDING_ACCEPTANCE (1) → IN_PROGRESS (2).
Each assignment id is processed individually (no auto-expansion to siblings).
Frontend sends however many IDs it wants in the batch.
Also writes a vendor_work_progress row per accepted assignment.
"""

from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.crud.vendors.work_operations.helpers import is_role_allowed
from app.models.model import VendorWorkAssignment, VendorWorkProgress
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_SOURCE_STATUS = VendorWorkStatus.PENDING_ACCEPTANCE
_TARGET_STATUS = VendorWorkStatus.IN_PROGRESS


def accept_vendor_work(
    *,
    vendor_work_assignment_ids: List[int],
    remarks: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to accept vendor work."
        )
    if not vendor_work_assignment_ids:
        return ErrorResponse(
            code=400, message="vendor_work_assignment_ids is required."
        )

    requested_ids = list(dict.fromkeys(vendor_work_assignment_ids))
    errors = []
    succeeded_ids: List[int] = []
    now = datetime.utcnow()

    assignments = (
        attendance_db.query(VendorWorkAssignment)
        .filter(VendorWorkAssignment.id.in_(requested_ids))
        .all()
    )
    found_ids = {a.id for a in assignments}
    for missing_id in set(requested_ids) - found_ids:
        errors.append({"id": missing_id, "reason": "Assignment not found."})

    for a in assignments:
        if a.status != _SOURCE_STATUS:
            errors.append(
                {
                    "id": a.id,
                    "reason": (
                        f"Cannot accept — current status is {VendorWorkStatus.name(a.status)}, "
                        "expected PENDING_ACCEPTANCE."
                    ),
                }
            )
            continue
        a.status = _TARGET_STATUS
        a.accepted_at = now
        a.started_at = now

        progress = VendorWorkProgress(
            id=generate_random_digit_id(employees_db),
            vendor_work_assignment_id=a.id,
            work_site_id=a.work_site_id,
            vendor_id=a.vendor_id,
            started_at=now,
            status=_TARGET_STATUS,
            remarks=remarks,
        )
        attendance_db.add(progress)
        succeeded_ids.append(a.id)

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=f"Accepted {len(succeeded_ids)} of {len(requested_ids)} assignment(s).",
        data={
            "succeeded": len(succeeded_ids),
            "failed": len(errors),
            "succeeded_ids": succeeded_ids,
            "errors": errors,
        },
    )
