"""External webhooks — Zoho Books pushes bill / payment events here."""

from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.orm import Session

from app.crud.vendors.bills.zoho_webhooks import (
    handle_bill_webhook,
    handle_payment_webhook,
)
from app.database.sqlalchemy_models import (
    get_employees_db,
    get_reimbursement_db,
)
from app.utils.response import SuccessResponse

router = APIRouter()


@router.post("/zoho/bill", response_model=SuccessResponse)
async def zoho_bill_webhook(
    request: Request,
    token: Optional[str] = Query(default=None, description="Shared webhook secret"),
    x_zoho_webhook_token: Optional[str] = Header(default=None, alias="X-Zoho-Webhook-Token"),
    employees_db: Session = Depends(get_employees_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
):
    """Zoho bill.updated / bill.deleted events."""
    payload = {}
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    return handle_bill_webhook(
        payload=payload or {},
        token_query=token,
        token_header=x_zoho_webhook_token,
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
    )


@router.post("/zoho/payment", response_model=SuccessResponse)
async def zoho_payment_webhook(
    request: Request,
    token: Optional[str] = Query(default=None, description="Shared webhook secret"),
    x_zoho_webhook_token: Optional[str] = Header(default=None, alias="X-Zoho-Webhook-Token"),
    employees_db: Session = Depends(get_employees_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
):
    """Zoho vendor payment.created / payment.deleted events."""
    payload = {}
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    return handle_payment_webhook(
        payload=payload or {},
        token_query=token,
        token_header=x_zoho_webhook_token,
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
    )
