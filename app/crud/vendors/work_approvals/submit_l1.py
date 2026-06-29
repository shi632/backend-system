"""
Submit vendor work for L1 Review — moves status READY_TO_SUBMIT (3) → L1_REVIEW (4).
Each assignment id is processed individually (no auto-expansion to siblings).
Inserts one pending approval row per assignment in vendor_work_approvals.
"""

from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.crud.vendors.work_operations.helpers import is_role_allowed
from app.models.model import VendorWorkApproval, VendorWorkAssignment, WorkSiteActivity
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_SOURCE_STATUS = VendorWorkStatus.READY_TO_SUBMIT
_TARGET_STATUS = VendorWorkStatus.L1_REVIEW


def submit_for_l1_review(
    *,
    vendor_work_assignment_ids: List[int],
    remarks: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to submit for L1 review."
        )
    if not vendor_work_assignment_ids:
        return ErrorResponse(
            code=400, message="vendor_work_assignment_ids is required."
        )

    requested_ids = list(dict.fromkeys(vendor_work_assignment_ids))
    errors = []
    succeeded_ids: List[int] = []

    assignments = (
        attendance_db.query(VendorWorkAssignment)
        .filter(VendorWorkAssignment.id.in_(requested_ids))
        .all()
    )
    found_ids = {a.id for a in assignments}
    for missing_id in set(requested_ids) - found_ids:
        errors.append({"id": missing_id, "reason": "Assignment not found."})

    actionable = [a for a in assignments if a.status == _SOURCE_STATUS]
    for a in assignments:
        if a.status != _SOURCE_STATUS:
            errors.append(
                {
                    "id": a.id,
                    "reason": (
                        f"Cannot submit — current status is {VendorWorkStatus.name(a.status)}, "
                        "expected READY_TO_SUBMIT."
                    ),
                }
            )

    wsa_ids = {a.work_site_activity_id for a in actionable}
    wsas = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(wsa_ids))
        .all()
        if wsa_ids
        else []
    )
    wsa_map = {w.id: w for w in wsas}

    submitter_role = str(current_user.get("role", "")).strip().upper() or "OPS"

    for a in actionable:
        wsa = wsa_map.get(a.work_site_activity_id)
        if not wsa:
            continue
        a.status = _TARGET_STATUS
        approval = VendorWorkApproval(
            id=generate_random_digit_id(employees_db),
            vendor_work_assignment_id=a.id,
            work_site_id=a.work_site_id,
            type_id=wsa.type_id,
            vendor_id=a.vendor_id,
            step=submitter_role,
            approver_id=current_user["employee_id"],
            status=0,
            remarks=remarks,
        )
        attendance_db.add(approval)
        succeeded_ids.append(a.id)

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=f"Submitted {len(succeeded_ids)} of {len(requested_ids)} assignment(s) for L1 review.",
        data={
            "succeeded": len(succeeded_ids),
            "failed": len(errors),
            "succeeded_ids": succeeded_ids,
            "errors": errors,
        },
    )
