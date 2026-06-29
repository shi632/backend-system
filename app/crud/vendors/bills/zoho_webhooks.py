"""
Zoho Books → our backend webhooks for bills + vendor payments.

Configure 4 workflow rules in Zoho Books with `Webhook` action pointing to:
  - POST /webhooks/zoho/bill      (bill.updated, bill.deleted)
  - POST /webhooks/zoho/payment   (payment.created, payment.deleted)

Verification: shared secret token sent as the `?token=` query param OR the
`X-Zoho-Webhook-Token` header. Same value as ZOHO_WEBHOOK_SECRET env var.

Behavior:
  1. Verify token. Reject 401 if missing/wrong.
  2. Insert raw payload into vendor_bill_zoho_events (BEFORE mutating any
     other table — so failed handlers can be replayed).
  3. Resolve event_type + zoho_bill_id from the payload.
  4. Refetch the bill from Zoho (source of truth) and update local row.
  5. Always return 200 quickly so Zoho doesn't retry-storm us.
"""

import json
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.config import ZOHO_WEBHOOK_SECRET
from app.crud.vendors.bills.constants import VendorBillStatus
from app.crud.vendors.zoho.client import ZohoBooksClient
from app.models.model import VendorBill, VendorBillZohoEvent
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_PAID_STATUSES = {"paid"}
_PARTIALLY_PAID_STATUSES = {"partially_paid"}
_VOID_STATUSES = {"void", "voided", "cancelled"}


def verify_webhook_token(token_query: Optional[str], token_header: Optional[str]) -> bool:
    if not ZOHO_WEBHOOK_SECRET:
        return False
    return ZOHO_WEBHOOK_SECRET in {token_query, token_header}


def _log_event(
    *,
    reimbursement_db: Session,
    employees_db: Session,
    event_type: str,
    zoho_bill_id: Optional[str],
    payload: dict,
    vendor_bill_id: Optional[int] = None,
) -> VendorBillZohoEvent:
    row = VendorBillZohoEvent(
        id=generate_random_digit_id(employees_db),
        event_type=event_type,
        zoho_bill_id=zoho_bill_id,
        vendor_bill_id=vendor_bill_id,
        payload=json.dumps(payload, default=str),
        processed=0,
    )
    reimbursement_db.add(row)
    reimbursement_db.flush()
    return row


def _mark_processed(
    event_row: VendorBillZohoEvent, ok: bool, error: Optional[str] = None
):
    event_row.processed = 1 if ok else 2
    event_row.processed_at = datetime.utcnow()
    if error:
        event_row.error_message = error


def _refresh_bill_from_zoho(
    *, bill: VendorBill, employees_db: Session, reimbursement_db: Session
):
    client = ZohoBooksClient(employees_db=employees_db)
    resp = client.get_bill(bill.zoho_bill_id)
    zb = resp.get("bill") or {}

    sub_total = float(zb.get("sub_total") or 0)
    tax_total = float(zb.get("tax_total") or 0)
    grand_total = float(zb.get("total") or sub_total)
    balance = float(zb.get("balance") or 0)
    zoho_status = zb.get("status")

    bill.sub_total = round(sub_total, 2)
    bill.tax_amount = round(tax_total, 2)
    bill.billed_amount = round(grand_total, 2)
    bill.balance = round(balance, 2)
    bill.amount_difference = round((bill.actual_amount or 0) - grand_total, 2)
    bill.zoho_status = zoho_status
    bill.last_synced_at = datetime.utcnow()
    bill.last_webhook_at = datetime.utcnow()

    zs = (zoho_status or "").lower()
    if zs in _VOID_STATUSES:
        # Voided bills get soft-deleted — they shouldn't show up in any status filter.
        bill.is_active = 0
        bill.status = 0
    elif zs in _PAID_STATUSES:
        if bill.status != VendorBillStatus.PAID:
            bill.paid_at = datetime.utcnow()
        bill.status = VendorBillStatus.PAID
    elif zs in _PARTIALLY_PAID_STATUSES:
        bill.status = VendorBillStatus.PARTIALLY_PAID
        if bill.paid_at is None:
            bill.paid_at = datetime.utcnow()
    else:
        new_code = VendorBillStatus.code_from_zoho(zoho_status)
        if new_code is not None:
            bill.status = new_code


def handle_bill_webhook(
    *,
    payload: dict,
    token_query: Optional[str],
    token_header: Optional[str],
    employees_db: Session,
    reimbursement_db: Session,
):
    """Handles bill.updated / bill.deleted from Zoho."""
    if not verify_webhook_token(token_query, token_header):
        return ErrorResponse(code=401, message="Invalid or missing webhook token.")

    event_type = payload.get("event_type") or "bill.updated"
    zoho_bill_id = (
        payload.get("bill_id")
        or (payload.get("bill") or {}).get("bill_id")
        or (payload.get("data") or {}).get("bill_id")
    )

    bill = (
        reimbursement_db.query(VendorBill)
        .filter(VendorBill.zoho_bill_id == str(zoho_bill_id))
        .first()
        if zoho_bill_id
        else None
    )

    event_row = _log_event(
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        event_type=event_type,
        zoho_bill_id=str(zoho_bill_id) if zoho_bill_id else None,
        payload=payload,
        vendor_bill_id=bill.id if bill else None,
    )

    if not bill:
        _mark_processed(event_row, ok=False, error="Bill not found locally")
        reimbursement_db.commit()
        return SuccessResponse(
            code=200,
            message="Event logged but bill not present locally.",
            data={"event_id": event_row.id},
        )

    try:
        if event_type.endswith("deleted"):
            # Bill was deleted on Zoho — soft-delete locally too.
            bill.is_active = 0
            bill.status = 0
            bill.last_webhook_at = datetime.utcnow()
        else:
            _refresh_bill_from_zoho(
                bill=bill,
                employees_db=employees_db,
                reimbursement_db=reimbursement_db,
            )
        _mark_processed(event_row, ok=True)
        reimbursement_db.commit()
        return SuccessResponse(
            code=200,
            message="Bill updated from webhook.",
            data={"bill_id": bill.id, "event_id": event_row.id},
        )
    except Exception as e:
        _mark_processed(event_row, ok=False, error=str(e))
        reimbursement_db.commit()
        return SuccessResponse(  # still 200 so Zoho doesn't retry-storm
            code=200,
            message=f"Webhook logged with error: {e}",
            data={"event_id": event_row.id},
        )


def handle_payment_webhook(
    *,
    payload: dict,
    token_query: Optional[str],
    token_header: Optional[str],
    employees_db: Session,
    reimbursement_db: Session,
):
    """Handles payment.created / payment.deleted from Zoho."""
    if not verify_webhook_token(token_query, token_header):
        return ErrorResponse(code=401, message="Invalid or missing webhook token.")

    event_type = payload.get("event_type") or "payment.created"
    zoho_bill_id = (
        payload.get("bill_id")
        or (payload.get("vendorpayment") or {}).get("bills", [{}])[0].get("bill_id")
        if (payload.get("vendorpayment") or {}).get("bills")
        else payload.get("bill_id")
    )

    bill = (
        reimbursement_db.query(VendorBill)
        .filter(VendorBill.zoho_bill_id == str(zoho_bill_id))
        .first()
        if zoho_bill_id
        else None
    )

    event_row = _log_event(
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        event_type=event_type,
        zoho_bill_id=str(zoho_bill_id) if zoho_bill_id else None,
        payload=payload,
        vendor_bill_id=bill.id if bill else None,
    )

    if not bill:
        _mark_processed(event_row, ok=False, error="Bill not found locally")
        reimbursement_db.commit()
        return SuccessResponse(
            code=200,
            message="Event logged but bill not present locally.",
            data={"event_id": event_row.id},
        )

    try:
        # Always refresh from Zoho — payment created OR deleted. Zoho's bill
        # status reflects the new state; refresh just mirrors it locally.
        _refresh_bill_from_zoho(
            bill=bill, employees_db=employees_db, reimbursement_db=reimbursement_db
        )
        # If payment was deleted and we mistakenly stayed on PAID, the
        # refresh above would have flipped us back to UNPAID via zoho_status.
        if event_type.endswith("deleted") and bill.status != VendorBillStatus.PAID:
            bill.paid_at = None

        _mark_processed(event_row, ok=True)
        reimbursement_db.commit()
        return SuccessResponse(
            code=200,
            message="Payment event applied.",
            data={"bill_id": bill.id, "event_id": event_row.id},
        )
    except Exception as e:
        _mark_processed(event_row, ok=False, error=str(e))
        reimbursement_db.commit()
        return SuccessResponse(
            code=200,
            message=f"Webhook logged with error: {e}",
            data={"event_id": event_row.id},
        )
