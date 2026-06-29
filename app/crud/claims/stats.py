from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import ClaimApproval, ClaimExpense, Claims, Disbursement
from app.schemas.claims import (
    ClaimApprovalStatus,
    ClaimApprovalStep,
    ClaimStatsResponse,
    ExpenseStatsResponse,
)
from app.utils.response import SuccessResponse


def get_claims_stats(
    *,
    reimbursement_db: Session,
    current_user: dict,
) -> SuccessResponse:
    """
    Get claims disbursement statistics.

    Earlier this only read the `disbursements` table — so if no claim had
    been disbursed yet, every stat came back as 0 even when there were
    pending claims worth paying. Now we count claims independently and
    only use the disbursements table for the "actually paid out" amount.

    Returns:
        SuccessResponse with ClaimStatsResponse data:
        - total_records: Total number of claim records
        - total_amount: Sum of all claim expenses (the universe of money that
          can ever be disbursed)
        - disbursed_amount: Sum of amount_disbursed across all disbursements
        - pending_amount: total_amount - disbursed_amount (≥ 0)
    """

    # 1. Total claims (universe of disbursable items)
    total_records = (
        reimbursement_db.query(func.count(Claims.id)).scalar()
    ) or 0

    # 2. Total claim expense amount — the source-of-truth for "what was
    #    claimed". Pulling this from ClaimExpense (not Disbursement) means
    #    we report a number even before anything has been disbursed.
    total_amount = float(
        reimbursement_db.query(
            func.coalesce(func.sum(ClaimExpense.amount_of_expense), 0)
        ).scalar()
        or 0
    )

    # 3. Total actually paid out (Disbursement table). May be 0 if nothing
    #    has been disbursed yet — that's fine.
    disbursed_amount = float(
        reimbursement_db.query(
            func.coalesce(func.sum(Disbursement.amount_disbursed), 0)
        ).scalar()
        or 0
    )

    # 4. Pending = claimed − disbursed, never negative.
    pending_amount = max(total_amount - disbursed_amount, 0.0)

    stats_response = ClaimStatsResponse(
        total_records=total_records,
        total_amount=total_amount,
        disbursed_amount=disbursed_amount,
        pending_amount=pending_amount,
    )

    return SuccessResponse(
        code=200,
        message="Claims disbursement statistics retrieved successfully",
        data=stats_response.model_dump(),
    )


def get_expense_stats(
    *,
    reimbursement_db: Session,
    current_user: dict,
) -> SuccessResponse:
    """
    Get expense statistics with optimized queries.
    
    Returns:
        SuccessResponse with ExpenseStatsResponse data:
        - total_claims: Total number of claims
        - total_claimed_amount: Sum of all claim expenses
        - approved_by_pm: Number of claims approved by PM
        - pending_review: Number of claims pending PM review
    """
    
    # Query 1: Get total claims count and total claimed amount in one query
    claims_stats = reimbursement_db.query(
        func.count(Claims.id).label("total_claims"),
    ).first()
    
    total_claims = claims_stats.total_claims or 0
    
    # Query 2: Get total claimed amount from ClaimExpense table
    total_claimed_amount = (
        reimbursement_db.query(
            func.coalesce(func.sum(ClaimExpense.amount_of_expense), 0)
        )
        .scalar()
    )
    
    # Query 3: Get count of distinct claims approved by PM
    approved_by_pm = (
        reimbursement_db.query(func.count(func.distinct(ClaimApproval.claim_id)))
        .filter(
            ClaimApproval.step == ClaimApprovalStep.PM.value,
            ClaimApproval.status == ClaimApprovalStatus.APPROVED.value,
        )
        .scalar()
    ) or 0
    
    # Calculate pending review
    pending_review = total_claims - approved_by_pm
    
    # Create ExpenseStatsResponse object
    stats_response = ExpenseStatsResponse(
        total_claims=total_claims,
        total_claimed_amount=float(total_claimed_amount),
        approved_by_pm=approved_by_pm,
        pending_review=pending_review,
    )
    
    return SuccessResponse(
        code=200,
        message="Expense statistics retrieved successfully",
        data=stats_response.model_dump(),
    )
