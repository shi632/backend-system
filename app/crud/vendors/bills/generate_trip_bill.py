"""
Generate a vendor trip bill — POST L2_ACCEPTED transport trips to Zoho Books,
persist locally, mark trips as BILLED.

Mirrors generate_bill.py (which handles work assignments) but keyed off
vendor_transport_trips. Same vendor must own all the trips.

Flow:
  1. Pick L2_ACCEPTED vendor_transport_trips (one vendor only).
  2. Build line items from each trip: vehicle_no + trip_date as description,
     trip_amount as rate, quantity 1.
  3. POST to Zoho /bills (no tax — admin adds GST on Zoho).
  4. Insert vendor_bills row (bill_type='transport') + N vendor_bill_trips rows.
  5. Flip trips → status=7 (BILLED), set vendor_bill_id.
"""

from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.config import ZOHO_SUBCONTRACTOR_ACCOUNT_ID
from app.crud.vendors.bills.constants import VendorBillStatus
from app.crud.vendors.bills.helpers import is_role_allowed_for_bills
from app.crud.vendors.trips.constants import VendorTripStatus
from app.crud.vendors.zoho.client import ZohoBooksClient
from app.models.model import (
    Vendor,
    VendorBill,
    VendorBillTrip,
    VendorTransportTrip,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


_L2_ACCEPTED = VendorTripStatus.L2_ACCEPTED
_BILLED = VendorTripStatus.BILLED
_STATUS_UNPAID = VendorBillStatus.UNPAID


def generate_vendor_trip_bill(
    *,
    vendor_transport_trip_ids: List[int],
    bill_number: str,
    bill_date,
    due_date,
    notes: Optional[str],
    employees_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_bills(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to generate vendor bills."
        )

    if not ZOHO_SUBCONTRACTOR_ACCOUNT_ID:
        return ErrorResponse(
            code=500,
            message="ZOHO_SUBCONTRACTOR_ACCOUNT_ID is not configured. Set it in env.",
        )

    requested_ids = list(dict.fromkeys(vendor_transport_trip_ids))

    # ── 1. Validate trips ──
    trips = (
        attendance_db.query(VendorTransportTrip)
        .filter(VendorTransportTrip.id.in_(requested_ids))
        .all()
    )
    found_ids = {t.id for t in trips}
    missing = set(requested_ids) - found_ids
    if missing:
        return ErrorResponse(
            code=400, message=f"Trips not found: {sorted(missing)}"
        )

    not_l2 = [
        {"id": t.id, "current_status": VendorTripStatus.name(t.status)}
        for t in trips
        if t.status != _L2_ACCEPTED
    ]
    if not_l2:
        return ErrorResponse(
            code=400,
            message="All trips must be at status L2_ACCEPTED to be billed.",
            data={"invalid": not_l2},
        )

    # Trips can only be billed once — guard against re-billing.
    already_billed = [
        {"id": t.id, "vendor_bill_id": t.vendor_bill_id}
        for t in trips
        if t.vendor_bill_id is not None
    ]
    if already_billed:
        return ErrorResponse(
            code=400,
            message="Some trips are already linked to a bill.",
            data={"invalid": already_billed},
        )

    vendor_ids = {t.vendor_id for t in trips}
    if len(vendor_ids) != 1:
        return ErrorResponse(
            code=400,
            message="All trips must belong to a single vendor.",
            data={"vendor_ids": sorted(vendor_ids)},
        )
    vendor_id = next(iter(vendor_ids))

    # ── 2. Vendor lookup ──
    vendor = employees_db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        return ErrorResponse(code=404, message=f"Vendor {vendor_id} not found.")
    if not vendor.zoho_contact_id:
        return ErrorResponse(
            code=400,
            message=(
                f"Vendor '{vendor.display_name}' has no zoho_contact_id. "
                "Sync vendors from Zoho before generating a bill."
            ),
        )

    # ── 3. bill_number unique per vendor ──
    existing = (
        reimbursement_db.query(VendorBill)
        .filter(
            VendorBill.vendor_id == vendor_id,
            VendorBill.bill_number == bill_number,
            VendorBill.is_active == 1,
        )
        .first()
    )
    if existing:
        return ErrorResponse(
            code=400,
            message=(
                f"A bill with bill_number '{bill_number}' already exists for this vendor."
            ),
        )

    # ── 4. Build Zoho payload — one line item per trip ──
    line_items = []
    actual_amount = 0.0
    period_start = None
    period_end = None
    rate_by_trip: dict = {}

    for t in trips:
        rate = float(t.trip_amount or 0)
        rate_by_trip[t.id] = rate

        vehicle = t.vehicle_no or "Vehicle"
        date_str = t.trip_date.isoformat() if t.trip_date else ""
        desc_parts = [date_str, vehicle]
        if t.total_km:
            desc_parts.append(f"{t.total_km} km")
        if t.driver_name:
            desc_parts.append(f"Driver: {t.driver_name}")
        description = " – ".join([p for p in desc_parts if p])

        line_items.append(
            {
                "name": f"Trip {date_str or t.id}",
                "description": description,
                "account_id": ZOHO_SUBCONTRACTOR_ACCOUNT_ID,
                "rate": rate,
                "quantity": 1,
            }
        )
        actual_amount += rate

        if t.trip_date:
            if period_start is None or t.trip_date < period_start:
                period_start = t.trip_date
            if period_end is None or t.trip_date > period_end:
                period_end = t.trip_date

    zoho_payload: dict = {
        "vendor_id": vendor.zoho_contact_id,
        "bill_number": bill_number,
        "date": bill_date.isoformat() if bill_date else None,
        "line_items": line_items,
    }
    if due_date:
        zoho_payload["due_date"] = due_date.isoformat()
    if notes:
        zoho_payload["notes"] = notes

    # ── 5. POST to Zoho ──
    try:
        zoho_client = ZohoBooksClient(employees_db=employees_db)
    except RuntimeError as e:
        return ErrorResponse(code=4001, message=f"Zoho client init failed: {e}")
    try:
        zoho_resp = zoho_client.create_bill(zoho_payload)
    except RuntimeError as e:
        return ErrorResponse(code=502, message=f"Zoho create-bill failed: {e}")

    zoho_bill = zoho_resp.get("bill") or {}
    zoho_bill_id = zoho_bill.get("bill_id")
    if not zoho_bill_id:
        return ErrorResponse(
            code=502,
            message="Zoho did not return a bill_id.",
            data={"zoho_response": zoho_resp},
        )

    sub_total = float(zoho_bill.get("sub_total") or 0)
    tax_total = float(zoho_bill.get("tax_total") or 0)
    grand_total = float(zoho_bill.get("total") or sub_total)
    balance = float(zoho_bill.get("balance") or grand_total)
    zoho_status = zoho_bill.get("status")

    # ── 6. Persist locally ──
    now = datetime.utcnow()
    bill_row = VendorBill(
        id=generate_random_digit_id(employees_db),
        zoho_bill_id=str(zoho_bill_id),
        bill_number=bill_number,
        vendor_id=vendor_id,
        bill_type="transport",
        bill_date=bill_date,
        due_date=due_date,
        period_start=period_start,
        period_end=period_end,
        actual_amount=round(actual_amount, 2),
        sub_total=round(sub_total, 2),
        billed_amount=round(grand_total, 2),
        amount_difference=round(actual_amount - grand_total, 2),
        tax_amount=round(tax_total, 2),
        balance=round(balance, 2),
        status=_STATUS_UNPAID,
        zoho_status=zoho_status,
        notes=notes,
        generated_by=current_user["employee_id"],
        generated_at=now,
        last_synced_at=now,
    )
    reimbursement_db.add(bill_row)
    reimbursement_db.flush()

    for t in trips:
        link = VendorBillTrip(
            id=generate_random_digit_id(employees_db),
            vendor_bill_id=bill_row.id,
            vendor_transport_trip_id=t.id,
            expected_amount=round(rate_by_trip.get(t.id, 0.0), 2),
        )
        reimbursement_db.add(link)

    # ── 7. Flip trips to BILLED ──
    for t in trips:
        t.status = _BILLED
        t.vendor_bill_id = bill_row.id

    reimbursement_db.commit()
    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message="Trip bill generated successfully.",
        data={
            "id": bill_row.id,
            "zoho_bill_id": bill_row.zoho_bill_id,
            "bill_number": bill_row.bill_number,
            "bill_type": bill_row.bill_type,
            "grand_total": bill_row.billed_amount,
            "actual_amount": bill_row.actual_amount,
            "amount_difference": bill_row.amount_difference,
            "trip_count": len(trips),
        },
    )
