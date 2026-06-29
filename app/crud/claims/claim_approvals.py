from collections import OrderedDict
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.model import ClaimApproval, Claims, EmployeeJobDetail
from app.schemas.claims import (
    ClaimApprovalResponse,
    ClaimApprovalStatus,
    ClaimApprovalStep,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def approve_claim(
    *, payload, reimbursement_db: Session, employees_db: Session, current_user
):
    def approve_single(claim_payload):
        # Extract claim_id and expenses from payload
        claim_id = claim_payload.claim_id
        expenses = claim_payload.expenses
        # Fetch claim
        claim = reimbursement_db.query(Claims).filter(Claims.id == claim_id).first()
        if not claim:
            return ErrorResponse(code=404, message="Claim not found.", success=False)
        user_role = str(current_user.get("role", "")).lower()
        employee_id = claim.employee_id
        # PM can only approve claims of employees reporting to them
        if user_role == "pm":
            reporting_manager = (
                employees_db.query(EmployeeJobDetail.reporting_manager)
                .filter(EmployeeJobDetail.employee_id == employee_id)
                .scalar()
            )
            if reporting_manager != current_user["employee_id"]:
                return ErrorResponse(
                    code=403,
                    message="You are not authorized to approve this claim. Only the reporting manager (PM) can approve.",
                    success=False,
                )
        # Determine approval step for this claim
        from app.models.model import ClaimExpense

        last_approval = (
            reimbursement_db.query(ClaimApproval)
            .filter(
                ClaimApproval.claim_id == claim_id,
                ClaimApproval.step.in_(
                    [
                        ClaimApprovalStep.PM.value,
                        ClaimApprovalStep.OPS.value,
                        ClaimApprovalStep.FINANCE.value,
                    ]
                ),
            )
            .order_by(ClaimApproval.approved_at.desc())
            .first()
        )
        # Approval step logic
        if not last_approval:
            current_step = ClaimApprovalStep.PM
        elif (
            last_approval.step == ClaimApprovalStep.PM
            and last_approval.status == ClaimApprovalStatus.APPROVED
        ):
            current_step = ClaimApprovalStep.OPS
        elif (
            last_approval.step == ClaimApprovalStep.OPS
            and last_approval.status == ClaimApprovalStatus.APPROVED
        ):
            current_step = ClaimApprovalStep.FINANCE
        elif last_approval.status == ClaimApprovalStatus.REJECTED:
            current_step = last_approval.step
        else:
            current_step = last_approval.step
        # Permission checks for role and step
        if user_role not in ("admin", "pm", "ops", "finance"):
            return ErrorResponse(
                code=403,
                message="You are not authorized to approve/reject a claim.",
                success=False,
            )
        if user_role == "admin":
            step_value = ClaimApprovalStep.ADMIN.value
        elif user_role == "pm":
            if current_step != ClaimApprovalStep.PM:
                return ErrorResponse(
                    code=403,
                    message="You have already approved this claim.",
                    success=False,
                )
            step_value = ClaimApprovalStep.PM.value
        elif user_role == "ops":
            finance_approval = (
                reimbursement_db.query(ClaimApproval)
                .filter(
                    ClaimApproval.claim_id == claim_id,
                    ClaimApproval.step == ClaimApprovalStep.FINANCE.value,
                )
                .first()
            )
            if finance_approval:
                return ErrorResponse(
                    code=403,
                    message="OPS cannot approve after FINANCE approval.",
                    success=False,
                )
            pm_approval = (
                reimbursement_db.query(ClaimApproval)
                .filter(
                    ClaimApproval.claim_id == claim_id,
                    ClaimApproval.step == ClaimApprovalStep.PM.value,
                    ClaimApproval.status == 1,
                )
                .first()
            )
            if not pm_approval:
                return ErrorResponse(
                    code=403,
                    message="OPS can only approve after PM approval.",
                    success=False,
                )
            step_value = ClaimApprovalStep.OPS.value
        elif user_role == "finance":
            if current_step != ClaimApprovalStep.FINANCE:
                return ErrorResponse(
                    code=403,
                    message="Finance can only approve after OPS approval.",
                    success=False,
                )
            step_value = ClaimApprovalStep.FINANCE.value
        else:
            step_value = str(current_step)
        # Validate all expenses before proceeding
        invalid_expenses = []
        for exp in expenses:
            expense = (
                reimbursement_db.query(ClaimExpense)
                .filter(ClaimExpense.id == exp.expense_id)
                .first()
            )
            if not expense or expense.claim_id != claim_id:
                invalid_expenses.append(exp.expense_id)
        if invalid_expenses:
            return ErrorResponse(
                code=400,
                message=f"Invalid expense_id(s): {invalid_expenses}. Each expense must exist and belong to the claim.",
                success=False,
            )
        # Approve all expenses in the list
        created_approvals = []
        for exp in expenses:
            expense = (
                reimbursement_db.query(ClaimExpense)
                .filter(ClaimExpense.id == exp.expense_id)
                .first()
            )
            # Approval rules by role
            if user_role == "pm":
                # PM can approve only once per expense per claim
                duplicate = (
                    reimbursement_db.query(ClaimApproval)
                    .filter(
                        ClaimApproval.claim_id == claim_id,
                        ClaimApproval.expense_id == exp.expense_id,
                        ClaimApproval.step == step_value,
                        ClaimApproval.status == 1,
                    )
                    .first()
                )
                if duplicate:
                    continue  # Skip duplicate for PM
            elif user_role == "ops":
                # OPS can approve multiple times until finance has approved this expense
                finance_approved = (
                    reimbursement_db.query(ClaimApproval)
                    .filter(
                        ClaimApproval.claim_id == claim_id,
                        ClaimApproval.expense_id == exp.expense_id,
                        ClaimApproval.step == ClaimApprovalStep.FINANCE.value,
                        ClaimApproval.status == 1,
                    )
                    .first()
                )
                if finance_approved:
                    continue  # Skip if finance has already approved this expense
            elif user_role == "finance":
                # Finance: update existing approval if exists, else create new
                duplicate = (
                    reimbursement_db.query(ClaimApproval)
                    .filter(
                        ClaimApproval.claim_id == claim_id,
                        ClaimApproval.expense_id == exp.expense_id,
                        ClaimApproval.step == step_value,
                        ClaimApproval.status == 1,
                    )
                    .first()
                )
                if duplicate:
                    duplicate.amount = str(exp.amount)
                    duplicate.remarks = exp.remarks
                    duplicate.approved_at = datetime.utcnow()
                    duplicate.approver_id = current_user["employee_id"]
                    reimbursement_db.add(duplicate)
                    created_approvals.append(duplicate)
                    continue  # Update and skip creating new
            # Admin: no restriction, can approve multiple times
            # Validate amount
            if exp.amount is None or exp.amount < 0:
                continue  # Skip invalid amount
            # Create approval record for this expense
            approval = ClaimApproval(
                id=generate_random_digit_id(employees_db),
                employee_id=claim.employee_id,
                claim_id=claim_id,
                expense_id=exp.expense_id,
                step=step_value,
                approver_id=current_user["employee_id"],
                status=1,
                approved_at=datetime.utcnow(),
                remarks=exp.remarks,
                amount=str(exp.amount),
            )
            reimbursement_db.add(approval)
            created_approvals.append(approval)
        reimbursement_db.commit()
        # Check if all expenses for this claim have been approved by this role
        all_expenses = (
            reimbursement_db.query(ClaimExpense)
            .filter(ClaimExpense.claim_id == claim_id)
            .all()
        )
        all_expense_ids = {e.id for e in all_expenses}
        approved_expense_ids = set(
            row.expense_id
            for row in reimbursement_db.query(ClaimApproval)
            .filter(
                ClaimApproval.claim_id == claim_id,
                ClaimApproval.step == step_value,
                ClaimApproval.status == 1,
            )
            .all()
        )
        if all_expense_ids and all_expense_ids.issubset(approved_expense_ids):
            # Update claim status if all expenses are approved by this role
            claim.status = f"Approved by {step_value}"
            reimbursement_db.commit()
        # Prepare response
        message = f"Claim approved by {step_value} successfully."
        return SuccessResponse(
            code=200,
            message=message,
            data=[
                ClaimApprovalResponse(
                    id=approval.id,
                    claim_id=approval.claim_id,
                    step=approval.step,
                    approver_id=approval.approver_id,
                    status=approval.status,
                    approved_at=approval.approved_at,
                    remarks=approval.remarks,
                )
                for approval in created_approvals
            ],
            success=True,
        )

    if isinstance(payload, list):
        approvals = []
        for item in payload:
            res = approve_single(item)
            if res.code == 200 and res.data:
                approvals.extend(res.data)
        return SuccessResponse(
            code=200,
            message="Claims approved successfully.",
            data=approvals,
            success=True,
        )

    if hasattr(payload, "claims"):
        approvals = []
        for item in payload.claims:
            res = approve_single(item)
            if res.code == 200 and res.data:
                approvals.extend(res.data)
        return SuccessResponse(
            code=200,
            message="Claims approved successfully.",
            data=approvals,
            success=True,
        )

    return approve_single(payload)


def get_claim_approvals(
    *,
    claim_id: int,
    reimbursement_db: Session,
    employees_db: Session = None,
    current_user=None,
):
    claim = reimbursement_db.query(Claims).filter(Claims.id == claim_id).first()
    if not claim:
        return ErrorResponse(
            code=404,
            message="Claim not found.",
            success=False,
        )
    # If PM, ensure the claim is associated to him
    if current_user and str(current_user.get("role", "")).lower() == "pm":
        reporting_manager = None
        if employees_db:
            reporting_manager = (
                employees_db.query(EmployeeJobDetail.reporting_manager)
                .filter(EmployeeJobDetail.employee_id == claim.employee_id)
                .scalar()
            )
        if reporting_manager != current_user["employee_id"]:
            return ErrorResponse(
                code=403,
                message="You are not authorized to view this claim.",
                success=False,
            )
    # Fetch all approvals for this claim (across all expenses)
    all_approvals = (
        reimbursement_db.query(ClaimApproval)
        .filter(ClaimApproval.claim_id == claim_id)
        .order_by(ClaimApproval.step, ClaimApproval.approved_at.desc())
        .all()
    )
    # Get latest approval for each step

    step_latest_approval = OrderedDict()
    for appr in all_approvals:
        if appr.step not in step_latest_approval:
            step_latest_approval[appr.step] = appr
    # Build claim-level logs
    logs = [
        {
            "step": "SUBMITTED",
            "status": "Submitted",
            "remarks": claim.remarks,
            "approver_id": claim.employee_id,
        }
    ]
    for step in [
        ClaimApprovalStep.PM.value,
        ClaimApprovalStep.OPS.value,
        ClaimApprovalStep.FINANCE.value,
        ClaimApprovalStep.ADMIN.value,
    ]:
        appr = step_latest_approval.get(step)
        if appr:
            logs.append(
                {
                    "step": appr.step,
                    "status": f"Approved by {appr.step}",
                    "remarks": appr.remarks,
                    "approver_id": appr.approver_id,
                }
            )
    return SuccessResponse(
        code=200,
        message="Claim approval logs fetched successfully.",
        data={"claim_id": claim_id, "logs": logs},
        success=True,
    )
