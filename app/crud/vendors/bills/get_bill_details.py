"""
Vendor bill read endpoints — list + detail.

list_vendor_bills      → GET /vendor/bills      (paginated list + status counts + stats)
get_bills_by_id        → GET /vendor/bills/{id} (header + line items pulled live from Zoho)

Set is_export=true on the list to return all rows flat for CSV/Excel export
(no pagination, no nested objects, status as label only).
"""

from datetime import date as _date
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from sqlalchemy import func as sa_func

from app.crud.vendors.bills.constants import VendorBillStatus
from app.crud.vendors.bills.helpers import (
    format_period_label,
    is_role_allowed_for_bills,
    parse_csv_ints,
    parse_csv_strs,
    resolve_period_preset,
)
from app.crud.vendors.constants import VendorType
from app.crud.vendors.zoho.client import ZohoBooksClient
from app.models.model import (
    Employee,
    Vendor,
    VendorBill,
    VendorBillAssignment,
)
from app.utils.response import ErrorResponse, SuccessResponse


# ─────────────────────────────────────────────────────────────────────
# List — GET /vendor/bills
# ─────────────────────────────────────────────────────────────────────


def list_vendor_bills(
    *,
    filters: dict,
    employees_db: Session,
    reimbursement_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_bills(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to view vendor bills."
        )

    page = max(1, int(filters.get("page") or 1))
    page_size = max(1, int(filters.get("page_size") or 10))
    is_export = bool(filters.get("is_export"))

    # ── Base query (always active) ──
    q = reimbursement_db.query(VendorBill).filter(VendorBill.is_active == 1)

    # Status filter — CSV of int codes (1=Unpaid, 2=Paid, 3=Partially Paid)
    status_codes = VendorBillStatus.resolve_csv(filters.get("status"))
    if status_codes:
        zs_filter = []
        for code in status_codes:
            zs_filter.extend(VendorBillStatus.CODE_TO_ZOHO_STATUSES.get(code, []))
        if zs_filter:
            q = q.filter(sa_func.lower(VendorBill.zoho_status).in_(zs_filter))

    # Vendor filters
    vendor_ids = parse_csv_ints(filters.get("vendor_id"))
    if vendor_ids:
        q = q.filter(VendorBill.vendor_id.in_(vendor_ids))

    # Date filters
    start_date, end_date = resolve_period_preset(
        filters.get("period"), filters.get("from_date"), filters.get("to_date")
    )
    if start_date:
        q = q.filter(VendorBill.bill_date >= start_date)
    if end_date:
        q = q.filter(VendorBill.bill_date <= end_date)

    # Vendor-type filter — accepts CSV of int codes or label strings
    type_codes = VendorType.resolve_csv(filters.get("vendor_type"))
    vendor_filter_ids: Optional[set] = None
    if type_codes:
        v_rows = (
            employees_db.query(Vendor.id)
            .filter(Vendor.vendor_type_id.in_(type_codes))
            .all()
        )
        vendor_filter_ids = {r.id for r in v_rows}
        if vendor_filter_ids is not None:
            if not vendor_filter_ids:
                q = q.filter(VendorBill.id == -1)
            else:
                q = q.filter(VendorBill.vendor_id.in_(vendor_filter_ids))

    # Search — bill_number locally + vendor name via cross-DB lookup
    search = (filters.get("search") or "").strip()
    if search:
        like = f"%{search}%"
        v_rows = (
            employees_db.query(Vendor.id)
            .filter(
                or_(
                    Vendor.display_name.ilike(like),
                    Vendor.company_name.ilike(like),
                )
            )
            .all()
        )
        matching_vendor_ids = [r.id for r in v_rows]
        if matching_vendor_ids:
            q = q.filter(
                or_(
                    VendorBill.bill_number.ilike(like),
                    VendorBill.vendor_id.in_(matching_vendor_ids),
                )
            )
        else:
            q = q.filter(VendorBill.bill_number.ilike(like))

    # ── Filtered set (used for the records list + total) ──
    all_filtered = q.order_by(VendorBill.bill_date.desc(), VendorBill.id.desc()).all()
    total = len(all_filtered)

    needed_vendor_ids = {b.vendor_id for b in all_filtered}
    vendors_q = (
        employees_db.query(Vendor)
        .filter(Vendor.id.in_(needed_vendor_ids))
        .all()
        if needed_vendor_ids
        else []
    )
    vendor_info = {
        v.id: (v, VendorType.label(v.vendor_type_id)) for v in vendors_q
    }

    if is_export:
        rows_source = all_filtered
    else:
        start = (page - 1) * page_size
        rows_source = all_filtered[start : start + page_size]

    rows = []
    for b in rows_source:
        vinfo = vendor_info.get(b.vendor_id)
        if vinfo:
            vendor_obj, vt_name = vinfo
            vendor_display_name = vendor_obj.display_name
        else:
            vendor_display_name = f"vendor-{b.vendor_id}"
            vt_name = None

        status_blk = VendorBillStatus.block(b.zoho_status)

        if is_export:
            rows.append(
                {
                    "bill_number": b.bill_number,
                    "vendor": vendor_display_name,
                    "type": vt_name,
                    "period": format_period_label(b.period_start, b.period_end),
                    "sub_total": b.sub_total,
                    "gst": b.tax_amount,
                    "grand_total": b.billed_amount,
                    "actual_amount": b.actual_amount,
                    "amount_difference": b.amount_difference,
                    "status": status_blk["label"] if status_blk else None,
                    "status_code": status_blk["code"] if status_blk else None,
                    "bill_date": b.bill_date,
                    "due_date": b.due_date,
                    "generated_at": b.generated_at,
                    "paid_at": b.paid_at,
                }
            )
        else:
            rows.append(
                {
                    "id": b.id,
                    "bill_number": b.bill_number,
                    "vendor": {"id": b.vendor_id, "name": vendor_display_name},
                    "type": vt_name,
                    "period": format_period_label(b.period_start, b.period_end),
                    "sub_total": b.sub_total,
                    "gst": b.tax_amount,
                    "grand_total": b.billed_amount,
                    "status": status_blk,
                }
            )

    if is_export and filters.get("columns"):
        wanted = parse_csv_strs(filters.get("columns"))
        if wanted:
            rows = [{k: r.get(k) for k in wanted} for r in rows]

    # ── Status counts + stats are GLOBAL — they ignore status/vendor/date/search filters
    # AND ignore pagination. Only is_active=1 applies. The cards + status badges at the
    # top of the page reflect overview numbers, not the current filter selection.
    global_rows = (
        reimbursement_db.query(VendorBill)
        .filter(VendorBill.is_active == 1)
        .all()
    )

    status_counts = {
        "all": len(global_rows),
        "1": sum(1 for r in global_rows if VendorBillStatus.code_from_zoho(r.zoho_status) == 1),
        "2": sum(1 for r in global_rows if VendorBillStatus.code_from_zoho(r.zoho_status) == 2),
        "3": sum(1 for r in global_rows if VendorBillStatus.code_from_zoho(r.zoho_status) == 3),
    }

    # ── Stats cards ──
    today = _date.today()
    first_of_month = today.replace(day=1)

    total_bills = status_counts["all"]
    bills_this_month = sum(
        1 for r in global_rows if r.bill_date and r.bill_date >= first_of_month
    )
    synced_amount = sum(
        float(r.balance or 0)
        for r in global_rows
        if VendorBillStatus.code_from_zoho(r.zoho_status) == 1
    )
    partially_paid_amount = sum(
        float(r.balance or 0)
        for r in global_rows
        if VendorBillStatus.code_from_zoho(r.zoho_status) == 3
    )
    paid_this_month = sum(
        max(0.0, float(r.billed_amount or 0) - float(r.balance or 0))
        for r in global_rows
        if r.paid_at and r.paid_at.date() >= first_of_month
    )
    paid_vendors_this_month = len(
        {
            r.vendor_id
            for r in global_rows
            if r.paid_at and r.paid_at.date() >= first_of_month
        }
    )
    overdue_amount = sum(
        float(r.balance or 0)
        for r in global_rows
        if VendorBillStatus.code_from_zoho(r.zoho_status) == 1
        and r.due_date
        and r.due_date < today
    )
    overdue_count = sum(
        1
        for r in global_rows
        if VendorBillStatus.code_from_zoho(r.zoho_status) == 1
        and r.due_date
        and r.due_date < today
    )

    stats = {
        "total_bills": {"count": total_bills, "subtitle": f"{bills_this_month} this month"},
        "synced_amount": {"amount": round(synced_amount, 2), "subtitle": "Awaiting payment"},
        "partially_paid_amount": {
            "amount": round(partially_paid_amount, 2),
            "subtitle": f"{status_counts['3']} bill(s)",
        },
        "paid_this_month": {
            "amount": round(paid_this_month, 2),
            "subtitle": f"{paid_vendors_this_month} vendor(s)",
        },
        "overdue_amount": {
            "amount": round(overdue_amount, 2),
            "subtitle": f"{overdue_count} bill(s) past due",
        },
    }

    total_pages = max(1, (total + page_size - 1) // page_size) if total else 0
    return SuccessResponse(
        code=200,
        message="Bills fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total,
            "total_records": len(rows),
            "total_pages": total_pages,
            "status_counts": status_counts,
            "stats": stats,
            "records": rows,
        },
    )


# ─────────────────────────────────────────────────────────────────────
# Detail — GET /vendor/bills/{id}
# ─────────────────────────────────────────────────────────────────────


def get_bills_by_id(
    *,
    bill_id: int,
    employees_db: Session,
    reimbursement_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_bills(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to view vendor bills."
        )

    bill = (
        reimbursement_db.query(VendorBill)
        .filter(VendorBill.id == bill_id, VendorBill.is_active == 1)
        .first()
    )
    if not bill:
        return ErrorResponse(code=404, message=f"Bill {bill_id} not found.")

    # Vendor + type
    vendor_obj = (
        employees_db.query(Vendor).filter(Vendor.id == bill.vendor_id).first()
    )
    vendor_name = vendor_obj.display_name if vendor_obj else f"vendor-{bill.vendor_id}"
    vendor_type_name = (
        VendorType.label(vendor_obj.vendor_type_id) if vendor_obj else None
    )

    # Generated-by employee name
    gen_emp = (
        employees_db.query(Employee)
        .filter(Employee.employee_id == bill.generated_by)
        .first()
    )
    generated_by = (
        {
            "id": bill.generated_by,
            "name": f"{gen_emp.first_name} {gen_emp.last_name or ''}".strip(),
        }
        if gen_emp
        else {"id": bill.generated_by, "name": None}
    )

    # Pull line items from Zoho
    items = []
    zoho_status = bill.zoho_status
    try:
        zoho_client = ZohoBooksClient(employees_db=employees_db)
        zoho_resp = zoho_client.get_bill(bill.zoho_bill_id)
        zoho_bill = zoho_resp.get("bill") or {}
        zoho_status = zoho_bill.get("status") or zoho_status
        for li in zoho_bill.get("line_items") or []:
            items.append(
                {
                    "description": li.get("description") or li.get("name"),
                    "quantity": li.get("quantity"),
                    "rate": li.get("rate"),
                    "amount": li.get("item_total") or li.get("amount"),
                }
            )
    except RuntimeError as e:
        items = [{"error": f"Zoho fetch failed: {e}"}]

    # Annotate items with assignment ids from our link table (positional best-effort)
    bill_assignments = (
        reimbursement_db.query(VendorBillAssignment)
        .filter(VendorBillAssignment.vendor_bill_id == bill.id)
        .all()
    )
    for idx, ba in enumerate(bill_assignments):
        if idx < len(items) and isinstance(items[idx], dict) and "error" not in items[idx]:
            items[idx]["vendor_work_assignment_id"] = ba.vendor_work_assignment_id
            items[idx]["expected_amount"] = ba.expected_amount

    return SuccessResponse(
        code=200,
        message="Bill detail fetched successfully.",
        data={
            "id": bill.id,
            "bill_number": bill.bill_number,
            "zoho_bill_id": bill.zoho_bill_id,
            "vendor": {
                "id": bill.vendor_id,
                "name": vendor_name,
                "type": vendor_type_name,
            },
            "bill_type": bill.bill_type,
            "bill_date": bill.bill_date,
            "due_date": bill.due_date,
            "period": format_period_label(bill.period_start, bill.period_end),
            "sub_total": bill.sub_total,
            "tax_amount": bill.tax_amount,
            "grand_total": bill.billed_amount,
            "balance": bill.balance,
            "actual_amount": bill.actual_amount,
            "amount_difference": bill.amount_difference,
            "status": VendorBillStatus.block(zoho_status),
            "zoho_status": zoho_status,
            "notes": bill.notes,
            "items": items,
            "generated_by": generated_by,
            "generated_at": bill.generated_at,
            "last_synced_at": bill.last_synced_at,
            "paid_at": bill.paid_at,
        },
    )
