"""
L1 approve vendor work — moves status L1_REVIEW (4) → L1_APPROVED (5).
Each assignment is processed individually. Updates the existing pending
submission row (matched by vendor_work_assignment_id) with the APPROVER's
actual role (admin/pm/ops/finance) so the audit trail reflects who really
approved it.
"""

from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.crud.vendors.work_operations.helpers import is_role_allowed
from app.models.model import VendorWorkApproval, VendorWorkAssignment, WorkSiteActivity
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_SOURCE_STATUS = VendorWorkStatus.L1_REVIEW
_TARGET_STATUS = VendorWorkStatus.L1_APPROVED


def l1_approve(
    *,
    vendor_work_assignment_ids: List[int],
    remarks: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to approve L1."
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

    actionable = [a for a in assignments if a.status == _SOURCE_STATUS]
    for a in assignments:
        if a.status != _SOURCE_STATUS:
            errors.append(
                {
                    "id": a.id,
                    "reason": (
                        f"Cannot L1-approve — current status is {VendorWorkStatus.name(a.status)}, "
                        "expected L1_REVIEW."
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

    actionable_ids = [a.id for a in actionable]
    pending_rows = (
        attendance_db.query(VendorWorkApproval)
        .filter(
            VendorWorkApproval.vendor_work_assignment_id.in_(actionable_ids),
            VendorWorkApproval.status == 0,
        )
        .order_by(VendorWorkApproval.id.desc())
        .all()
        if actionable_ids
        else []
    )
    pending_by_assignment: dict = {}
    for p in pending_rows:
        pending_by_assignment.setdefault(p.vendor_work_assignment_id, p)

    approver_role = str(current_user.get("role", "")).strip().upper() or "ADMIN"

    for a in actionable:
        a.status = _TARGET_STATUS

        pending_row = pending_by_assignment.get(a.id)
        if pending_row:
            pending_row.status = 1
            pending_row.step = approver_role
            pending_row.approver_id = current_user["employee_id"]
            pending_row.approved_at = now
            if remarks:
                pending_row.remarks = remarks
        else:
            wsa = wsa_map.get(a.work_site_activity_id)
            if wsa:
                attendance_db.add(
                    VendorWorkApproval(
                        id=generate_random_digit_id(employees_db),
                        vendor_work_assignment_id=a.id,
                        work_site_id=a.work_site_id,
                        type_id=wsa.type_id,
                        vendor_id=a.vendor_id,
                        step=approver_role,
                        approver_id=current_user["employee_id"],
                        status=1,
                        approved_at=now,
                        remarks=remarks,
                    )
                )
        succeeded_ids.append(a.id)

    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message=f"L1-approved {len(succeeded_ids)} of {len(requested_ids)} assignment(s).",
        data={
            "succeeded": len(succeeded_ids),
            "failed": len(errors),
            "succeeded_ids": succeeded_ids,
            "errors": errors,
        },
    )
