"""
Vendor detail enrichment — bill stats + unified transaction list.

Stats come from local vendor_bills (already cached from Zoho via sync/webhooks).
Transactions are stitched from:
  - bills          → local DB (vendor_bills)
  - payments       → fetched live from Zoho
  - expenses       → fetched live from Zoho
  - vendor_credits → fetched live from Zoho

Sorted by date desc. Used inside get_vendor_by_id.
"""

from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.vendors.bills.constants import VendorBillStatus
from app.crud.vendors.bills.helpers import format_period_label
from app.crud.vendors.zoho.client import ZohoBooksClient
from app.models.model import VendorBill


def compute_bill_stats(
    *,
    reimbursement_db: Session,
    vendor_id: int,
) -> dict:
    """
    4 stat cards shown on the vendor detail page.
      open_bills        — sum of OUTSTANDING balances (anything still owing)
      overdue           — sum of outstanding balances on past-due bills
      paid_last_30_days — sum of (billed - balance) for bills with payment activity in last 30 days
                          (counts both fully paid and partially paid)
      work_done is computed elsewhere (task_progress) and merged in by caller.
    """
    bills = (
        reimbursement_db.query(VendorBill)
        .filter(
            VendorBill.vendor_id == vendor_id,
            VendorBill.is_active == 1,
        )
        .all()
    )

    today = date.today()
    thirty_days_ago = today - timedelta(days=30)

    open_amount = 0.0
    overdue_amount = 0.0
    overdue_count = 0
    paid_amount = 0.0

    for b in bills:
        billed = float(b.billed_amount or 0)
        balance = float(b.balance or 0)
        paid_so_far = max(0.0, billed - balance)  # how much has been paid on this bill

        # Outstanding balance counts as "open" (anything > 0)
        if balance > 0:
            open_amount += balance
            if b.due_date and b.due_date < today:
                overdue_amount += balance
                overdue_count += 1

        # Paid amount in last 30 days — includes partial payments
        # (we use paid_at as a proxy for "when payment activity started")
        if paid_so_far > 0 and b.paid_at and b.paid_at.date() >= thirty_days_ago:
            paid_amount += paid_so_far

    return {
        "open_bills": {
            "amount": round(open_amount, 2),
            "subtitle": "Unpaid",
        },
        "overdue": {
            "amount": round(overdue_amount, 2),
            "subtitle": (
                "Past due date" if overdue_count == 0 else f"{overdue_count} bill(s) past due"
            ),
        },
        "paid_last_30_days": {
            "amount": round(paid_amount, 2),
            "subtitle": "Last 30 days",
        },
    }


def build_transaction_list(
    *,
    employees_db: Session,
    reimbursement_db: Session,
    vendor_id: int,
    zoho_contact_id: Optional[str],
    txn_type: Optional[str] = None,
) -> tuple:
    """
    Returns (transactions_list, errors_dict).

    Bills come from local DB. Payments/expenses/credits come from Zoho live.
    txn_type is a CSV filter ('bill,payment') — None means everything.

    Errors per Zoho call are returned (non-fatal) so the UI can still show
    bills + whichever sections succeeded.
    """
    wanted_types = (
        {t.strip().lower() for t in txn_type.split(",") if t.strip()}
        if txn_type
        else None
    )

    def included(t: str) -> bool:
        return wanted_types is None or t in wanted_types

    transactions: list = []
    errors: dict = {}

    # ── Bills (local) ──
    if included("bill"):
        bills = (
            reimbursement_db.query(VendorBill)
            .filter(
                VendorBill.vendor_id == vendor_id,
                VendorBill.is_active == 1,
            )
            .all()
        )
        for b in bills:
            transactions.append(
                {
                    "type": "bill",
                    "id": b.id,
                    "label": "Bill",
                    "reference": b.bill_number,
                    "subtitle": format_period_label(b.period_start, b.period_end)
                    or (b.bill_date),
                    "amount": b.billed_amount,
                    "balance": b.balance,
                    "status": VendorBillStatus.block(b.zoho_status),
                    "zoho_synced": True,
                    "date": b.bill_date,
                }
            )

    # ── Zoho-live entities ──
    needs_zoho = bool(zoho_contact_id) and (
        included("payment") or included("expense") or included("vendor_credit")
    )
    if needs_zoho:
        try:
            client = ZohoBooksClient(employees_db=employees_db)
        except RuntimeError as e:
            errors["zoho_client"] = str(e)
            client = None
    else:
        client = None

    # Payments
    if included("payment") and client and zoho_contact_id:
        try:
            resp = client.list_vendor_payments(zoho_contact_id)
            for p in resp.get("vendorpayments") or []:
                mode = p.get("payment_mode")
                transactions.append(
                    {
                        "type": "payment",
                        "id": p.get("payment_id"),
                        "label": f"Payment ({mode})" if mode else "Payment",
                        "reference": p.get("payment_number") or p.get("reference_number"),
                        "subtitle": p.get("date"),
                        "amount": -float(p.get("amount") or 0),
                        "status": p.get("status") or "Cleared",
                        "zoho_synced": True,
                        "date": p.get("date"),
                    }
                )
        except RuntimeError as e:
            errors["payments"] = str(e)

    # Expenses
    if included("expense") and client and zoho_contact_id:
        try:
            resp = client.list_expenses(zoho_contact_id)
            for ex in resp.get("expenses") or []:
                transactions.append(
                    {
                        "type": "expense",
                        "id": ex.get("expense_id"),
                        "label": ex.get("description") or "Expense",
                        "reference": ex.get("expense_id"),
                        "subtitle": ex.get("date"),
                        "amount": -float(ex.get("total") or ex.get("amount") or 0),
                        "status": ex.get("status") or "Cleared",
                        "zoho_synced": True,
                        "date": ex.get("date"),
                    }
                )
        except RuntimeError as e:
            errors["expenses"] = str(e)

    # Vendor Credits
    if included("vendor_credit") and client and zoho_contact_id:
        try:
            resp = client.list_vendor_credits(zoho_contact_id)
            for c in resp.get("vendorcredits") or []:
                transactions.append(
                    {
                        "type": "vendor_credit",
                        "id": c.get("vendor_credit_id"),
                        "label": "Vendor Credit",
                        "reference": c.get("vendor_credit_number"),
                        "subtitle": c.get("vendor_credit_date") or c.get("date"),
                        "amount": -float(c.get("total") or 0),
                        "status": c.get("status") or "Applied",
                        "zoho_synced": True,
                        "date": c.get("vendor_credit_date") or c.get("date"),
                    }
                )
        except RuntimeError as e:
            errors["vendor_credits"] = str(e)

    # Sort by date desc (None dates last)
    def _date_key(t):
        d = t.get("date")
        if not d:
            return datetime.min
        try:
            return datetime.strptime(d, "%Y-%m-%d")
        except (TypeError, ValueError):
            return datetime.min

    transactions.sort(key=_date_key, reverse=True)
    return transactions, errors
