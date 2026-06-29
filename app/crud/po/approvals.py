from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.crud.po.helpers import check_po_is_associated
from app.models.model import POApproval, PurchaseOrder
from app.schemas.purchase_order import POApprovalRequest, POApprovalStatus
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def approve_po(
    *,
    payload: POApprovalRequest,
    db: Session,
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    """
    Approve or reject a Purchase Order.
    Only finance users can approve or reject POs.
    
    This function handles both approval and rejection of POs.
    Users can change their decision (approve after reject, or reject after approve).
    All actions are logged, and the latest record is considered the current status.
    
    Validation:
    - Cannot reject a PO if it is already associated with a work site
    
    Args:
        payload: POApprovalRequest containing po_id, status (0=PENDING, 1=APPROVED, 2=REJECTED), and remarks
        db: Database session for projects DB
        employees_db: Database session for employees DB (for ID generation)
        attendance_db: Database session for attendance DB (to check work site association)
        current_user: Current authenticated user
        
    Returns:
        SuccessResponse or ErrorResponse
    """
    po_id = payload.po_id
    status = payload.status
    remarks = payload.remarks

    # Check if user is finance or admin
    user_role = str(current_user.get("role", "")).lower()
    if user_role not in ("admin", "finance"):
        return ErrorResponse(
            code=403,
            message="Only finance users can approve or reject POs.",
            success=False,
        )

    # Fetch the purchase order (skip soft-deleted)
    po = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == po_id, PurchaseOrder.is_active == 1)
        .first()
    )
    if not po:
        return ErrorResponse(
            code=404,
            message="Purchase Order not found.",
            success=False,
        )

    # Validate: Cannot reject a PO if it is associated with a WorkSite
    if status == POApprovalStatus.REJECTED:
        is_associated = check_po_is_associated(po_id, attendance_db)
        if is_associated:
            return ErrorResponse(
                code=400,
                message="Cannot reject this PO as it is already associated with a work site.",
                success=False,
            )

    # Get the latest approval/rejection record for this PO by this user
    # This allows users to change their decision (approve→reject or reject→approve)
    # but prevents duplicate consecutive actions with the same status
    latest_approval = (
        db.query(POApproval)
        .filter(
            POApproval.po_id == po_id,
            POApproval.approver_id == current_user["employee_id"],
        )
        .order_by(POApproval.approved_at.desc())
        .first()
    )

    # Prevent duplicate action with the same status
    # Allow status changes: approved→rejected, rejected→approved
    if latest_approval and latest_approval.status == status.value:
        action = "approved" if status == POApprovalStatus.APPROVED else "rejected"
        return ErrorResponse(
            code=400,
            message=f"You have already {action} this PO. Use a different status to change your decision.",
            success=False,
        )

    # Create a new approval log entry
    # This allows tracking the complete approval history
    # The latest record (by approved_at) is considered the current status
    approval_log = POApproval(
        id=generate_random_digit_id(employees_db),
        po_id=po_id,
        step="FINANCE",
        approver_id=current_user["employee_id"],
        status=status.value,
        remarks=remarks,
        approved_at=datetime.now(timezone.utc),
    )

    try:
        db.add(approval_log)
        db.commit()
        db.refresh(approval_log)

        action = "approved" if status == POApprovalStatus.APPROVED else "rejected"
        return SuccessResponse(
            code=200,
            message=f"PO {action} successfully.",
            data=None,
            success=True,
        )

    except Exception as e:
        db.rollback()
        return ErrorResponse(
            code=500,
            message=f"Failed to process PO approval: {str(e)}",
            success=False,
        )
