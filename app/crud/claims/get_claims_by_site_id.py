from sqlalchemy.orm import Session

from app.models.model import (
    ClaimApproval,
    ClaimExpense,
    ClaimFile,
    Claims,
    ClaimSite,
    Site,
)
from app.utils.response import ErrorResponse, SuccessResponse


def get_claims_by_site_id(
    *,
    site_id: int,
    projects_db: Session,
    reimbursement_db: Session,
):
    # Validate site_id
    site_obj = projects_db.query(Site).filter(Site.id == site_id).first()
    if not site_obj:
        return ErrorResponse(
            code=404, message="Invalid site_id. Site not found.", data=[], success=False
        )

    # Get all claim_ids for this site
    claim_sites = (
        reimbursement_db.query(ClaimSite).filter(ClaimSite.site_id == site_id).all()
    )
    claim_ids = [cs.claim_id for cs in claim_sites]
    if not claim_ids:
        return ErrorResponse(
            code=404, message="No claims found for this site.", data=[], success=False
        )
    # For each claim, build the response
    claims = reimbursement_db.query(Claims).filter(Claims.id.in_(claim_ids)).all()
    result = []
    for claim in claims:
        expenses = (
            reimbursement_db.query(ClaimExpense)
            .filter(ClaimExpense.claim_id == claim.id)
            .all()
        )
        expense_ids = [e.id for e in expenses]
        approvals = (
            reimbursement_db.query(ClaimApproval)
            .filter(ClaimApproval.expense_id.in_(expense_ids))
            .all()
        )
        # Map approvals by expense_id and step
        approval_map = {}
        for appr in approvals:
            approval_map.setdefault(appr.expense_id, {})[appr.step] = appr
        expense_objs = []
        travel_logs = []
        total_travel_amount = 0
        for exp in expenses:
            exp_approvals = approval_map.get(exp.id, {})

            # Get receipts for this expense
            receipts = (
                reimbursement_db.query(ClaimFile)
                .filter(ClaimFile.expense_id == exp.id)
                .all()
            )
            receipt_paths = [receipt.file_path for receipt in receipts]

            if exp.expense_type == "travel":
                log_item = {
                    "expense_id": exp.id,
                    "travelling_from": exp.travelling_from,
                    "travelling_to": exp.travelling_to,
                    "amount": exp.amount_of_expense,
                    "receipts": receipt_paths,
                }
                for step in ["PM", "OPS", "HR", "ADMIN", "FINANCE"]:
                    appr = exp_approvals.get(step)
                    if appr:
                        log_item[f"{step.lower()}_approved_amount"] = (
                            float(appr.amount) if appr.amount else None
                        )
                        log_item[f"{step.lower()}_remarks"] = appr.remarks
                        log_item[f"{step.lower()}_approved_at"] = (
                            appr.approved_at if appr.approved_at else None
                        )
                travel_logs.append(log_item)
                total_travel_amount += exp.amount_of_expense or 0
                continue

            expense_obj = {
                "expense_id": exp.id,
                "expense_type": exp.expense_type,
                "amount": exp.amount_of_expense,
                "remarks": claim.remarks,
                "receipts": receipt_paths,
            }
            # Add approval info for each step present
            for step in ["PM", "OPS", "HR", "ADMIN", "FINANCE"]:
                appr = exp_approvals.get(step)
                if appr:
                    expense_obj[f"{step.lower()}_approved_amount"] = (
                        float(appr.amount) if appr.amount else None
                    )
                    expense_obj[f"{step.lower()}_remarks"] = appr.remarks
                    expense_obj[f"{step.lower()}_approved_at"] = (
                        appr.approved_at if appr.approved_at else None
                    )
            expense_objs.append(expense_obj)

        if travel_logs:
            expense_objs.insert(
                0,
                {
                    "expense_type": "travel",
                    "total_travel_amount": total_travel_amount,
                    "remarks": claim.remarks,
                    "travel_logs": travel_logs,
                },
            )
        result.append({
            "claim_id": claim.id,
            "claim_type": claim.claim_type,
            "expenses": expense_objs
        })
    return SuccessResponse(
        code=200,
        message="Claims by site fetched successfully.",
        data=result,
        success=True,
    )
