"""Vendor read endpoints + assign-type (single string from frontend)."""

import re
from collections import defaultdict

from sqlalchemy import func as sa_func
from sqlalchemy.orm import Session

from app.crud.vendors.constants import VendorType
from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.models.model import (
    Activity,
    POType,
    POTypeActivity,
    Site,
    Vendor,
    VendorAddress,
    VendorBankAccount,
    VendorContactPerson,
    VendorWorkAssignment,
    WorkSite,
    WorkSiteActivity,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, generate_random_digit_id, search_filter


_COMPLETED_STATUSES = {VendorWorkStatus.L2_ACCEPTED, VendorWorkStatus.BILLED}


def _fetch_work_data_for_vendors(
    attendance_db: Session,
    projects_db: Session,
    vendor_ids: list[int],
    reimbursement_db: Session = None,
) -> dict[int, dict]:
    """
    Batch-fetch work-related summary for a page of vendors:
      sites_assigned: list of {id, site_id, name}
      task_progress: {total, completed, pending}
      pending_bill: outstanding amount across the vendor's active bills
                    (sum of vendor_bills.balance). null if reimbursement_db
                    is not provided.

    Returns a map keyed by vendor_id. Vendors with zero assignments get an
    empty default. Single round-trip per related table — no N+1.
    """
    if not vendor_ids:
        return {}

    assignments = (
        attendance_db.query(VendorWorkAssignment)
        .filter(VendorWorkAssignment.vendor_id.in_(vendor_ids))
        .all()
    )

    by_vendor = defaultdict(list)
    for a in assignments:
        by_vendor[a.vendor_id].append(a)

    work_site_ids = {a.work_site_id for a in assignments}
    work_sites = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(work_site_ids)).all()
        if work_site_ids
        else []
    )
    work_sites_map = {ws.id: ws for ws in work_sites}

    site_ids = {ws.site_id for ws in work_sites}
    sites = (
        projects_db.query(Site).filter(Site.id.in_(site_ids), Site.is_active == 1).all()
        if site_ids
        else []
    )
    sites_map = {s.id: s for s in sites}

    # Outstanding bill balances per vendor (one query for the whole batch)
    pending_bill_by_vendor: dict[int, float] = {}
    if reimbursement_db is not None:
        from app.models.model import VendorBill

        bill_rows = (
            reimbursement_db.query(VendorBill)
            .filter(
                VendorBill.vendor_id.in_(vendor_ids),
                VendorBill.is_active == 1,
            )
            .all()
        )
        for b in bill_rows:
            balance = float(b.balance or 0)
            if balance > 0:
                pending_bill_by_vendor[b.vendor_id] = (
                    pending_bill_by_vendor.get(b.vendor_id, 0.0) + balance
                )

    result: dict[int, dict] = {}
    for vendor_id in vendor_ids:
        vendor_assignments = by_vendor.get(vendor_id, [])

        seen = set()
        sites_assigned = []
        for a in vendor_assignments:
            ws = work_sites_map.get(a.work_site_id)
            if not ws:
                continue
            site = sites_map.get(ws.site_id)
            if not site or site.id in seen:
                continue
            seen.add(site.id)
            sites_assigned.append(
                {"id": site.id, "site_id": site.site_id, "name": site.name}
            )

        total = len(vendor_assignments)
        completed = sum(1 for a in vendor_assignments if a.status in _COMPLETED_STATUSES)
        if reimbursement_db is not None:
            pending = round(pending_bill_by_vendor.get(vendor_id, 0.0), 2)
        else:
            pending = None
        result[vendor_id] = {
            "sites_assigned": sites_assigned,
            "task_progress": {
                "total": total,
                "completed": completed,
                "pending": total - completed,
            },
            "pending_bill": pending,
        }
    return result


def _build_work_status_list(
    attendance_db: Session, projects_db: Session, vendor_id: int
) -> list[dict]:
    """
    Build the per-assignment work_status list for vendor detail view.
    Each entry contains site, activity, date (assignment created_at),
    vendor_rate (null for now), po_rate (from po_type_activities.amount),
    and status object {code, label}.
    """
    assignments = (
        attendance_db.query(VendorWorkAssignment)
        .filter(VendorWorkAssignment.vendor_id == vendor_id)
        .order_by(VendorWorkAssignment.created_at.desc())
        .all()
    )
    if not assignments:
        return []

    work_site_ids = {a.work_site_id for a in assignments}
    work_id_set = {a.work_site_activity_id for a in assignments}

    work_sites = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(work_site_ids)).all()
    )
    ws_map = {ws.id: ws for ws in work_sites}

    wsas = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_id_set))
        .all()
    )
    wsa_map = {wsa.id: wsa for wsa in wsas}

    site_ids = {ws.site_id for ws in work_sites}
    sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    sites_map = {s.id: s for s in sites}

    activity_ids = {wsa.activity_id for wsa in wsas}
    activities = (
        projects_db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
    )
    activities_map = {a.id: a for a in activities}

    # PO rate lookup chain:
    #   work_site.purchase_order_id + work_site_activity.type_id  →  po_types.id
    #   po_types.id + work_site_activity.activity_id              →  po_type_activities.amount
    po_ids = {ws.purchase_order_id for ws in work_sites if ws.purchase_order_id}
    po_types = (
        projects_db.query(POType)
        .filter(POType.purchase_order_id.in_(po_ids), POType.is_active == 1)
        .all()
        if po_ids
        else []
    )
    po_type_map = {(pt.purchase_order_id, pt.type_id): pt.id for pt in po_types}

    pt_ids = {pt.id for pt in po_types}
    pt_activities = (
        projects_db.query(POTypeActivity)
        .filter(
            POTypeActivity.po_type_id.in_(pt_ids), POTypeActivity.is_active == 1
        )
        .all()
        if pt_ids
        else []
    )
    pt_activity_map = {
        (pta.po_type_id, pta.activity_id): pta.amount for pta in pt_activities
    }

    result = []
    for a in assignments:
        ws = ws_map.get(a.work_site_id)
        wsa = wsa_map.get(a.work_site_activity_id)
        site = sites_map.get(ws.site_id) if ws else None
        activity = activities_map.get(wsa.activity_id) if wsa else None

        po_rate = None
        if ws and wsa and ws.purchase_order_id:
            pt_id = po_type_map.get((ws.purchase_order_id, wsa.type_id))
            if pt_id:
                po_rate = pt_activity_map.get((pt_id, wsa.activity_id))

        result.append(
            {
                "site": {
                    "id": site.id if site else None,
                    "site_id": site.site_id if site else None,
                    "name": site.name if site else None,
                },
                "activity": {
                    "id": activity.id if activity else None,
                    "name": activity.name if activity else None,
                },
                "date": a.created_at,
                "vendor_rate": None,
                "po_rate": po_rate,
                "status": {
                    "code": a.status,
                    "label": VendorWorkStatus.name(a.status),
                },
            }
        )
    return result


def _slugify(name: str) -> str:
    """Cheap slug used in legacy paths. Kept for fallback callers only."""
    s = re.sub(r"\s+", "_", name.strip().lower())
    return re.sub(r"[^a-z0-9_]+", "", s) or "type"


def _vendor_to_dict(vendor: Vendor) -> dict:
    return {
        "id": vendor.id,
        "vendor_code": vendor.vendor_code,
        "zoho_contact_id": vendor.zoho_contact_id,
        "is_zoho": bool(vendor.zoho_contact_id),
        "display_name": vendor.display_name,
        "company_name": vendor.company_name,
        "salutation": vendor.salutation,
        "first_name": vendor.first_name,
        "last_name": vendor.last_name,
        "email": vendor.email,
        "work_phone": vendor.work_phone,
        "work_phone_code": vendor.work_phone_code,
        "mobile": vendor.mobile,
        "mobile_code": vendor.mobile_code,
        "vendor_language": vendor.vendor_language,
        "pan_number": vendor.pan_number,
        "gst_number": vendor.gst_number,
        "gst_treatment": vendor.gst_treatment,
        "place_of_contact": vendor.place_of_contact,
        "is_msme_registered": vendor.is_msme_registered,
        "msme_number": vendor.msme_number,
        "tds_tax_name": vendor.tds_tax_name,
        "tds_percentage": vendor.tds_percentage,
        "currency": vendor.currency,
        "payment_terms": vendor.payment_terms,
        "payment_terms_days": vendor.payment_terms_days,
        "opening_balance": vendor.opening_balance,
        "outstanding_payable_amount": vendor.outstanding_payable_amount,
        "vendor_type": VendorType.block(vendor.vendor_type_id),
        "status": vendor.status,
        "is_active": vendor.is_active,
        "is_enabled": bool(vendor.is_enabled),
        "enabled_at": vendor.enabled_at,
        "remarks": vendor.remarks,
        "zoho_synced_at": vendor.zoho_synced_at,
        "created_at": vendor.created_at,
        "updated_at": vendor.updated_at,
    }


def get_all_vendors(
    *,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    current_user: dict,
    filters: dict,
    reimbursement_db: Session = None,
):
    """
    List vendors with pagination + filters.
    `vendor_type` filter accepts either int codes or label strings (CSV).
    Each row includes `sites_assigned`, `task_progress`, and `pending_bill`
    derived from vendor_work_assignments + work_sites + sites.
    """
    page = filters.get("page") or 1
    page_size = filters.get("page_size") or 10

    query = employees_db.query(Vendor)

    is_active = filters.get("is_active")
    if is_active is not None:
        query = query.filter(Vendor.is_active == is_active)

    # Filter by vendor_type (CSV of int codes or label strings)
    type_codes = VendorType.resolve_csv(filters.get("vendor_type"))
    if type_codes:
        query = query.filter(Vendor.vendor_type_id.in_(type_codes))

    query = csv_filter(query, Vendor.status, filters.get("status"), func_lower=False)
    query = csv_filter(query, Vendor.gst_number, filters.get("gst_number"), func_lower=False)
    query = csv_filter(query, Vendor.pan_number, filters.get("pan_number"), func_lower=False)

    search = filters.get("search")
    if search:
        query = search_filter(
            query,
            search,
            Vendor.display_name,
            Vendor.company_name,
            Vendor.vendor_code,
            Vendor.gst_number,
            Vendor.email,
            Vendor.mobile,
        )

    total = query.count()
    rows = (
        query.order_by(Vendor.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    vendor_ids = [v.id for v in rows]
    work_data = _fetch_work_data_for_vendors(
        attendance_db, projects_db, vendor_ids, reimbursement_db=reimbursement_db
    )
    empty_work = {
        "sites_assigned": [],
        "task_progress": {"total": 0, "completed": 0, "pending": 0},
        "pending_bill": None,
    }

    data_list = []
    for v in rows:
        item = _vendor_to_dict(v)
        item.update(work_data.get(v.id, empty_work))
        data_list.append(item)

    # ── Stats cards (5) — computed across ALL vendors regardless of pagination ──
    stats = _compute_vendor_page_stats(
        employees_db=employees_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )

    return SuccessResponse(
        code=200,
        message="Vendors fetched.",
        data={
            "page": page,
            "page_size": page_size,
            "total_records": total,
            "total_count": total,
            "total_pages": (total + page_size - 1) // page_size if total else 0,
            "stats": stats,
            "data": data_list,
        },
    )


def _compute_vendor_page_stats(
    *,
    employees_db: Session,
    attendance_db: Session,
    reimbursement_db: Session = None,
) -> dict:
    """
    5 cards on the Vendors page header:
      total_vendors      — count of active vendors
      active_this_month  — vendors with at least one assignment created this month
      zoho_synced        — vendors whose zoho_contact_id is set
      pending_approvals  — vendor work assignments at status 4 (L1_REVIEW)
      bills_this_month   — total ₹ billed this calendar month (sum of billed_amount)
    """
    from datetime import date as _d

    today = _d.today()
    first_of_month = today.replace(day=1)

    # Total + Zoho-synced
    total_vendors = (
        employees_db.query(sa_func.count(Vendor.id))
        .filter(Vendor.is_active == 1)
        .scalar()
        or 0
    )
    zoho_synced = (
        employees_db.query(sa_func.count(Vendor.id))
        .filter(Vendor.is_active == 1, Vendor.zoho_contact_id.isnot(None))
        .scalar()
        or 0
    )

    # Active this month — distinct vendor_ids on assignments created this month
    active_rows = (
        attendance_db.query(VendorWorkAssignment.vendor_id)
        .filter(VendorWorkAssignment.created_at >= first_of_month)
        .distinct()
        .all()
    )
    active_this_month = len(active_rows)

    # Pending approvals — assignments at L1_REVIEW (status 4)
    pending_approvals = (
        attendance_db.query(sa_func.count(VendorWorkAssignment.id))
        .filter(VendorWorkAssignment.status == VendorWorkStatus.L1_REVIEW)
        .scalar()
        or 0
    )

    # Bills this month — total billed amount on bills with bill_date this month
    bills_this_month_amount = 0.0
    if reimbursement_db is not None:
        from app.models.model import VendorBill

        bills_this_month_amount = (
            reimbursement_db.query(sa_func.coalesce(sa_func.sum(VendorBill.billed_amount), 0))
            .filter(
                VendorBill.is_active == 1,
                VendorBill.bill_date >= first_of_month,
            )
            .scalar()
            or 0.0
        )

    return {
        "total_vendors": {"count": total_vendors, "subtitle": "All types combined"},
        "active_this_month": {
            "count": active_this_month,
            "subtitle": "With task assigned",
        },
        "zoho_synced": {"count": zoho_synced, "subtitle": "Zoho-connected"},
        "pending_approvals": {
            "count": pending_approvals,
            "subtitle": "Bills awaiting review",
        },
        "bills_this_month": {
            "amount": round(float(bills_this_month_amount), 2),
            "subtitle": "Vendor payables",
        },
    }


def get_vendor_by_id(
    *,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    current_user: dict,
    vendor_id: int,
    reimbursement_db: Session = None,
    txn_type: str = None,
    debug: bool = False,
):
    vendor = (
        employees_db.query(Vendor).filter(Vendor.id == vendor_id).first()
    )
    if not vendor:
        return ErrorResponse(code=404, message="Vendor not found.")

    contacts = (
        employees_db.query(VendorContactPerson)
        .filter(
            VendorContactPerson.vendor_id == vendor_id,
            VendorContactPerson.is_active == 1,
        )
        .all()
    )
    addresses = (
        employees_db.query(VendorAddress)
        .filter(
            VendorAddress.vendor_id == vendor_id, VendorAddress.is_active == 1
        )
        .all()
    )
    banks = (
        employees_db.query(VendorBankAccount)
        .filter(
            VendorBankAccount.vendor_id == vendor_id,
            VendorBankAccount.is_active == 1,
        )
        .all()
    )

    payload = _vendor_to_dict(vendor)
    payload["contact_persons"] = [
        {
            "id": c.id,
            "salutation": c.salutation,
            "first_name": c.first_name,
            "last_name": c.last_name,
            "email": c.email,
            "work_phone": c.work_phone,
            "mobile": c.mobile,
            "designation": c.designation,
            "is_primary": c.is_primary,
        }
        for c in contacts
    ]
    payload["addresses"] = [
        {
            "id": a.id,
            "address_type": a.address_type,
            "attention": a.attention,
            "address_line_1": a.address_line_1,
            "address_line_2": a.address_line_2,
            "city": a.city,
            "state": a.state,
            "country": a.country,
            "zip_code": a.zip_code,
            "phone": a.phone,
        }
        for a in addresses
    ]
    payload["bank_accounts"] = [
        {
            "id": b.id,
            "beneficiary_name": b.beneficiary_name,
            "account_number": b.account_number,
            "ifsc_code": b.ifsc_code,
            "bank_name": b.bank_name,
            "branch": b.branch,
            "is_primary": b.is_primary,
        }
        for b in banks
    ]

    # Work-related fields (sites_assigned, task_progress, pending_bill)
    work_summary = _fetch_work_data_for_vendors(
        attendance_db, projects_db, [vendor_id], reimbursement_db=reimbursement_db
    ).get(
        vendor_id,
        {
            "sites_assigned": [],
            "task_progress": {"total": 0, "completed": 0, "pending": 0},
            "pending_bill": None,
        },
    )
    payload.update(work_summary)

    # Per-assignment work_status list (only on detail view)
    payload["work_status"] = _build_work_status_list(
        attendance_db, projects_db, vendor_id
    )

    # ── Bill stats + transaction list (bills local, payments/expenses/credits live) ──
    if reimbursement_db is not None:
        from app.crud.vendors.bills.vendor_transactions import (
            build_transaction_list,
            compute_bill_stats,
        )

        bill_stats = compute_bill_stats(
            reimbursement_db=reimbursement_db, vendor_id=vendor_id
        )
        task_progress = (work_summary or {}).get(
            "task_progress", {"total": 0, "completed": 0, "pending": 0}
        )
        bill_stats["work_done"] = {
            "completed": task_progress.get("completed", 0),
            "total": task_progress.get("total", 0),
            "subtitle": "Completed tasks",
        }
        payload["stats"] = bill_stats

        transactions, txn_errors = build_transaction_list(
            employees_db=employees_db,
            reimbursement_db=reimbursement_db,
            vendor_id=vendor_id,
            zoho_contact_id=getattr(vendor, "zoho_contact_id", None),
            txn_type=txn_type,
        )
        payload["transactions"] = transactions
        # Only include errors when debug=true — otherwise hide them so the
        # response stays clean. Bills come from local DB; Zoho-fetched parts
        # silently drop if Zoho has issues.
        if debug and txn_errors:
            payload["transactions_errors"] = txn_errors

    return SuccessResponse(code=200, message="Vendor fetched.", data=payload)


def assign_vendor_type(
    *,
    vendor_id: int,
    vendor_type_code: int | None,
    employees_db: Session,
    current_user: dict,
):
    """
    Assign or unassign a vendor's type using a fixed enum code.
    Pass vendor_type_code=None to unassign.

    Valid codes: see app.crud.vendors.constants.VendorType.
    """
    vendor = (
        employees_db.query(Vendor)
        .filter(Vendor.id == vendor_id, Vendor.is_active == 1)
        .first()
    )
    if not vendor:
        return ErrorResponse(code=404, message="Vendor not found.")

    if vendor_type_code is None:
        vendor.vendor_type_id = None
        employees_db.commit()
        return SuccessResponse(
            code=200,
            message="Vendor type unassigned.",
            data={
                "vendor_id": vendor.id,
                "vendor_name": vendor.display_name,
                "vendor_type": None,
            },
        )

    if not VendorType.is_valid(vendor_type_code):
        return ErrorResponse(
            code=400,
            message=(
                f"Invalid vendor_type_code: {vendor_type_code}. "
                f"Valid codes: {sorted(VendorType.LABELS.keys())}"
            ),
        )

    vendor.vendor_type_id = int(vendor_type_code)
    employees_db.commit()

    block = VendorType.block(vendor.vendor_type_id)
    return SuccessResponse(
        code=200,
        message=f"Vendor type set to '{block['label']}'.",
        data={
            "vendor_id": vendor.id,
            "vendor_name": vendor.display_name,
            "vendor_type": block,
        },
    )
