"""
Vendor end-work — moves status IN_PROGRESS (2) → READY_TO_SUBMIT (3).
Each assignment id is processed individually (no auto-expansion to siblings).
Updates the latest vendor_work_progress row for that assignment with ended_at.
"""

from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.crud.vendors.work_operations.helpers import is_role_allowed
from app.models.model import VendorWorkAssignment, VendorWorkProgress
from app.utils.response import ErrorResponse, SuccessResponse


_SOURCE_STATUS = VendorWorkStatus.IN_PROGRESS
_TARGET_STATUS = VendorWorkStatus.READY_TO_SUBMIT


def end_vendor_work(
    *,
    vendor_work_assignment_ids: List[int],
    remarks: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to end vendor work."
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

    actionable_ids = [a.id for a in assignments if a.status == _SOURCE_STATUS]
    progress_rows = (
        attendance_db.query(VendorWorkProgress)
        .filter(VendorWorkProgress.vendor_work_assignment_id.in_(actionable_ids))
        .order_by(VendorWorkProgress.id.desc())
        .all()
        if actionable_ids
        else []
    )
    latest_progress: dict = {}
    for p in progress_rows:
        latest_progress.setdefault(p.vendor_work_assignment_id, p)

    for a in assignments:
        if a.status != _SOURCE_STATUS:
            errors.append(
                {
                    "id": a.id,
                    "reason": (
                        f"Cannot end — current status is {VendorWorkStatus.name(a.status)}, "
                        "expected IN_PROGRESS."
                    ),
                }
            )
            continue
        a.status = _TARGET_STATUS
        a.completed_at = now

        progress = latest_progress.get(a.id)
        if progress:
            progress.ended_at = now
            progress.status = _TARGET_STATUS
            if remarks:
                progress.remarks = remarks
        succeeded_ids.append(a.id)

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=f"Ended {len(succeeded_ids)} of {len(requested_ids)} assignment(s).",
        data={
            "succeeded": len(succeeded_ids),
            "failed": len(errors),
            "succeeded_ids": succeeded_ids,
            "errors": errors,
        },
    )
