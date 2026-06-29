"""
Salary API Router
"""
from fastapi import APIRouter, Depends

from app.crud.salary.salary_view import (
    get_salary_grant_status,
    request_salary_otp,
    revoke_current_salary_grant,
    verify_salary_otp,
)
from app.schemas.salary import SalaryOTPRequest, SalaryOTPVerify
from app.utils.authentication import get_current_user
from app.utils.response import SuccessResponse
from app.utils.permissions import require_permission

router = APIRouter()


@router.post("/view/request-otp", response_model=SuccessResponse)
async def request_salary_view_otp(
    payload: SalaryOTPRequest = SalaryOTPRequest(),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Salary", "view")),
):
    """Send a one-time code to the caller's email to unlock plaintext salary view."""
    if not current_user.data:
        return current_user
    return await request_salary_otp(current_user=current_user, scope=payload.scope)


@router.post("/view/verify-otp", response_model=SuccessResponse)
async def verify_salary_view_otp(
    payload: SalaryOTPVerify,
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Salary", "view")),
):
    """Verify the OTP. On success the caller gets a 10-min plaintext-view grant."""
    if not current_user.data:
        return current_user
    return await verify_salary_otp(current_user=current_user, otp=payload.otp)


@router.get("/view/grant-status", response_model=SuccessResponse)
async def salary_view_grant_status(
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Salary", "view")),
):
    """Tell the UI whether the caller can currently see plaintext salary."""
    if not current_user.data:
        return current_user
    return await get_salary_grant_status(current_user=current_user)


@router.post("/view/revoke", response_model=SuccessResponse)
async def revoke_salary_view(
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("Salary", "view")),
):
    """Force-end the active grant (e.g. user clicks 'hide salary')."""
    if not current_user.data:
        return current_user
    return await revoke_current_salary_grant(current_user=current_user)



