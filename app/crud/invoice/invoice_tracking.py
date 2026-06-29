"""
Invoice Tracking Operations
Get invoice details and tracking information for work sites
"""
from typing import Dict, List, Optional

from sqlalchemy import String, func, exists, or_
from sqlalchemy.orm import Session
from datetime import datetime
from collections import defaultdict

from app.models.model import (
    Activity,
    AssignWork,
    Circle,
    InvoiceSubmission,
    PurchaseOrder,
    Site,
    Type,
    WCCSubmission,
    WorkDoneSubmission,
    WorkSite,
    WorkSiteActivity,
    Client,
    Project,
    Employee,
    CreditNote
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, get_date_range_from_filter,search_filter
from app.utils.utils import search_filter, csv_filter

from app.crud.invoice.constants import InvoiceStatus

# Import builders and fetchers
from app.crud.invoice.response_builders import (
    INVOICE_STATUS_LABELS,
    WCC_STATUS_LABELS,
    build_invoice_list_record,
    build_invoice_summary_obj,
    build_project_obj,
    build_site_obj,
    build_circle_obj,
    build_pm_obj,
    build_po_obj,
    build_wcc_details_obj,
    build_assignment_obj,

)
from app.crud.invoice.data_fetchers import (
    fetch_sites_data,
    fetch_circles_data,
    fetch_projects_data,
    fetch_clients_data,
    fetch_employees_data,
    fetch_types_activities_data,
    fetch_pm_assignments,
    fetch_assignments_with_details,
    fetch_po_data,
)
from app.crud.invoice.filter_utils import parse_status_values


def get_all_invoices(
    attendance_db: Session,
    projects_db: Session,
    employees_db: Session,
    filters,
) -> SuccessResponse:
    """
    Get all invoices with pagination and filters.

    Supports filtering by project, circle, site ID, PM name, WCC status, and invoice status.

    Args:
        attendance_db: Attendance database session
        projects_db: Projects database session
        employees_db: Employees database session
        filters: InvoiceListFilters instance

    Returns:
        SuccessResponse with invoices list and pagination info
    """
    # Build base query first
    page = max(filters.page or 1, 1)
    per_page = max(filters.page_size or 10, 1)

    try:
        invoice_status_values = parse_status_values(filters.invoice_status, INVOICE_STATUS_LABELS)
        wcc_status_values = parse_status_values(filters.wcc_status, WCC_STATUS_LABELS)
    except ValueError as exc:
        return ErrorResponse(code=400, message=str(exc), success=False)

    site_filter = (filters.site_id or "").strip()
    pm_name_filter = (filters.pm_name or "").strip().lower()
    type_filter = (filters.type_id or "").strip()
    activity_filter = (filters.activity_id or "").strip()

    wcc_status_subquery = (
        attendance_db.query(
            WCCSubmission.work_site_id.label("ws_id"),
            func.max(WCCSubmission.wcc_status).label("max_wcc_status"),
        )
        .group_by(WCCSubmission.work_site_id)
        .subquery()
    )

    wcc_status_expr = func.coalesce(wcc_status_subquery.c.max_wcc_status, 0)

    invoices_query = (
        attendance_db.query(
            InvoiceSubmission,
            WorkSite,
            wcc_status_expr.label("wcc_status"),
        )
        .join(WorkSite, WorkSite.id == InvoiceSubmission.work_site_id)
        .outerjoin(wcc_status_subquery, wcc_status_subquery.c.ws_id == WorkSite.id)
        .order_by(InvoiceSubmission.created_at.desc())
    )

    # Search filter — applied AFTER the real query is built so it actually
    # makes it into the final SQL. Matches against site_id, invoice number,
    # project name, and circle code/name. `projects` and `circles` live in a
    # separate database from `invoice_submissions`/`work_sites`, so we
    # resolve name/code matches to id lists in projects_db first, then OR
    # them into the attendance query.
    if getattr(filters, "search", None):
        search_term = (filters.search or "").strip()
        if search_term:
            like_term = f"%{search_term}%"

            # Resolve project-name matches in projects_db → list of project ids
            matching_project_ids = [
                pid
                for (pid,) in (
                    projects_db.query(Project.id)
                    .filter(Project.name.ilike(like_term))
                    .all()
                )
            ]

            # Resolve circle code/name matches in projects_db → list of circle ids
            matching_circle_ids = [
                cid
                for (cid,) in (
                    projects_db.query(Circle.id)
                    .filter(
                        or_(
                            Circle.name.ilike(like_term),
                            Circle.code.ilike(like_term),
                        )
                    )
                    .all()
                )
            ]

            # `WorkSite.site_id` is a BigInteger/text-coded id depending on
            # schema — cast to TEXT so ILIKE works on Postgres regardless.
            search_clauses = [
                func.cast(WorkSite.site_id, String).ilike(like_term),
                InvoiceSubmission.invoice_no.ilike(like_term),
            ]
            if matching_project_ids:
                search_clauses.append(WorkSite.project_id.in_(matching_project_ids))
            if matching_circle_ids:
                search_clauses.append(WorkSite.circle_id.in_(matching_circle_ids))

            invoices_query = invoices_query.filter(or_(*search_clauses))

    if filters.project_id:
        invoices_query = invoices_query.filter(WorkSite.project_id == filters.project_id)

    if filters.circle_id:
        invoices_query = invoices_query.filter(WorkSite.circle_id == filters.circle_id)

    if site_filter:
        invoices_query = csv_filter(
            invoices_query,
            WorkSite.site_id,
            site_filter,
            func_lower=False,
        )

    if invoice_status_values:
        invoices_query = invoices_query.filter(InvoiceSubmission.invoice_status.in_(invoice_status_values))

    if wcc_status_values:
        invoices_query = invoices_query.filter(wcc_status_expr.in_(wcc_status_values))

    if pm_name_filter:
        pm_pattern = f"%{pm_name_filter}%"
        pm_name_expr = func.lower(
            func.concat(
                func.coalesce(Employee.first_name, ""),
                " ",
                func.coalesce(Employee.last_name, ""),
            )
        )
        pm_short_name_expr = func.lower(func.coalesce(Employee.short_name, ""))

        matching_pm_ids = [
            row.employee_id
            for row in (
                employees_db.query(Employee.employee_id)
                .filter(
                    or_(
                        pm_name_expr.like(pm_pattern),
                        pm_short_name_expr.like(pm_pattern),
                    )
                )
                .all()
            )
        ]
        if not matching_pm_ids:
            return SuccessResponse(
                code=200,
                message="Invoices fetched successfully",
                data={
                    "page": page,
                    "page_size": per_page,
                    "total_count": 0,
                    "total_records": 0,
                    "total_pages": 0,
                    "records": [],
                },
                success=True,
            )

        pm_exists_clause = exists().where(
            (AssignWork.work_site_id == WorkSite.id)
            & (AssignWork.assigned_by.in_(matching_pm_ids))
        )
        invoices_query = invoices_query.filter(pm_exists_clause)

    if type_filter or activity_filter:
        type_activity_subquery = (
            attendance_db.query(AssignWork.work_site_id.distinct())
            .join(WorkSiteActivity, WorkSiteActivity.id == AssignWork.work_id)
        )
        
        if type_filter:
            type_activity_subquery = csv_filter(
                type_activity_subquery,
                WorkSiteActivity.type_id,
                type_filter,
                func_lower=False,
            )
        
        if activity_filter:
            type_activity_subquery = csv_filter(
                type_activity_subquery,
                WorkSiteActivity.activity_id,
                activity_filter,
                func_lower=False,
            )
        
        matching_work_site_ids = [row[0] for row in type_activity_subquery.all()]
        
        if not matching_work_site_ids:
            return SuccessResponse(
                code=200,
                message="Invoices fetched successfully",
                data={
                    "page": page,
                    "page_size": per_page,
                    "total_count": 0,
                    "total_records": 0,
                    "total_pages": 0,
                    "records": [],
                },
                success=True,
            )
        
        invoices_query = invoices_query.filter(WorkSite.id.in_(matching_work_site_ids))

    filtered_total = invoices_query.count()

    # is_export: return all matching invoices in a single page (bypass pagination).
    is_export = bool(getattr(filters, "is_export", False))
    if is_export:
        page = 1
        per_page = filtered_total or 1
        invoices_with_sites = invoices_query.all()
    else:
        offset = (page - 1) * per_page
        invoices_with_sites = (
            invoices_query
            .offset(offset)
            .limit(per_page)
            .all()
        )

    if not invoices_with_sites:
        total_pages = (filtered_total + per_page - 1) // per_page if filtered_total else 0
        return SuccessResponse(
            code=200,
            message="Invoices fetched successfully",
            data={
                "page": page,
                "page_size": per_page,
                "total_count": filtered_total,
                "total_records": filtered_total,
                "total_pages": total_pages,
                "records": [],
            },
            success=True,
        )

    project_ids = list({work_site.project_id for _, work_site, _ in invoices_with_sites})
    site_ids = list({work_site.site_id for _, work_site, _ in invoices_with_sites})
    work_site_ids = list({work_site.id for _, work_site, _ in invoices_with_sites})

    # Use data fetchers
    projects_dict = fetch_projects_data(projects_db=projects_db, project_ids=set(project_ids))
    sites_dict = fetch_sites_data(projects_db=projects_db, site_ids=set(site_ids))
    
    circle_ids = list({work_site.circle_id for _, work_site, _ in invoices_with_sites if work_site.circle_id})
    circles_dict = fetch_circles_data(projects_db=projects_db, circle_ids=set(circle_ids))

    pm_map = fetch_pm_assignments(attendance_db=attendance_db, work_site_ids=work_site_ids)
    
    pm_ids = [pid for pid in pm_map.values() if pid]
    pms_dict = fetch_employees_data(employees_db=employees_db, employee_ids=set(pm_ids))

    # Get type and activity info for work sites
    work_site_activities = (
        attendance_db.query(
            WorkSiteActivity.work_site_id,
            WorkSiteActivity.type_id,
            WorkSiteActivity.activity_id
        )
        .filter(WorkSiteActivity.work_site_id.in_(work_site_ids))
        .all()
    )

    # Get unique type and activity IDs
    all_type_ids = list(set(wsa.type_id for wsa in work_site_activities))
    all_activity_ids = list(set(wsa.activity_id for wsa in work_site_activities))

    # Fetch Type and Activity details using fetcher
    types_dict, activities_dict = fetch_types_activities_data(
        projects_db=projects_db,
        type_ids=set(all_type_ids),
        activity_ids=set(all_activity_ids)
    )

    # Group activities under types for each work site, ensuring no duplicates
    worksite_type_activity_map = defaultdict(lambda: defaultdict(set))
    for wsa in work_site_activities:
        worksite_type_activity_map[wsa.work_site_id][wsa.type_id].add(wsa.activity_id)

    # Fetch PO details for all POs (from projects_db)
    po_ids = list({work_site.purchase_order_id for _, work_site, _ in invoices_with_sites})
    po_objs = projects_db.query(PurchaseOrder).filter(PurchaseOrder.id.in_(po_ids)).all()
    po_dict = {po.id: po for po in po_objs}

    # Fetch Credit Notes for all invoices
    invoice_ids = [invoice.id for invoice, _, _ in invoices_with_sites]
    credit_notes = attendance_db.query(CreditNote).filter(CreditNote.invoice_id.in_(invoice_ids), CreditNote.is_active == 1).all()
    credit_note_map = defaultdict(list)
    for cn in credit_notes:
        credit_note_map[cn.invoice_id].append({
            "id": cn.id,
            "credit_note": cn.credit_note,
            "credit_number": cn.credit_number,
            "credit_date": cn.credit_date,
            "credit_amount": cn.credit_amount,
            "created_at": cn.created_at,
            "updated_at": cn.updated_at
        })

    # Fetch WCC and Work Done amounts for all work sites
    wcc_amounts = defaultdict(float)
    wccs = attendance_db.query(WCCSubmission).filter(WCCSubmission.work_site_id.in_(work_site_ids)).all()
    for wcc in wccs:
        wcc_amounts[wcc.work_site_id] += wcc.work_done or 0
    work_done_amounts = defaultdict(float)
    wds = attendance_db.query(WorkDoneSubmission).filter(WorkDoneSubmission.work_site_id.in_(work_site_ids)).all()
    for wd in wds:
        work_done_amounts[wd.work_site_id] += wd.amount or 0

    # Group by site
    site_map = {}
    for invoice, work_site, wcc_status in invoices_with_sites:
        site_id = work_site.site_id
        if site_id not in site_map:
            project = projects_dict.get(work_site.project_id)
            site = sites_dict.get(work_site.site_id)
            pm_id = pm_map.get(work_site.id)
            pm = pms_dict.get(pm_id) if pm_id else None
            circle = circles_dict.get(site.circle_id) if site else None
            po = po_dict.get(work_site.purchase_order_id)
            po_details = None
            if po:
                po_details = {
                    "id": po.id,
                    "po_number": po.po_number,
                    "po_amount": po.quantity
                }
            wcc_amount = wcc_amounts[work_site.id]
            work_amount = work_done_amounts[work_site.id]
            diff = work_amount - wcc_amount
            extra_amount = diff if diff > 0 else 0
            write_off_amount = -diff if diff < 0 else 0
            # Group activities under types for this site
            type_activities = []
            total_activities = 0
            for type_id, activity_ids in worksite_type_activity_map[work_site.id].items():
                type_obj = types_dict.get(type_id)
                # Remove duplicates by converting to set, then sort for consistency
                unique_activity_ids = sorted(activity_ids)
                activities = [
                    {"activity_id": aid, "activity_name": activities_dict[aid].name if aid in activities_dict else None}
                    for aid in unique_activity_ids
                ]
                total_activities += len(activities)
                type_activities.append({
                    "type_id": type_id,
                    "type_name": type_obj.name if type_obj else None,
                    "activities": activities
                })
            site_map[site_id] = {
                "site_id": site.site_id if site else None,
                "site_name": site.name if site else None,
                "project_id": project.id if project else None,
                "project_name": project.name if project else None,
                "pm_id": pm.employee_id if pm else None,
                "pm_name": f"{pm.first_name} {pm.last_name or ''}".strip() if pm else None,
                "circle_id": circle.id if circle else None,
                "circle_code": circle.code if circle else None,
                "circle_name": circle.name if circle else None,
                "po_details": po_details,
                "wcc_amount": wcc_amount,
                "work_amount": work_amount,
                "extra_amount": extra_amount,
                "write_off_amount": write_off_amount,
                "types": type_activities,
                "no_of_types": len(type_activities),
                "no_of_activities": total_activities,
                "invoices": [],
                "wcc_status": {
                    "code": int(wcc_status or 0),
                    "label": WCC_STATUS_LABELS.get(int(wcc_status or 0), "UNKNOWN")
                },
                "invoice_status": {
                    "code": invoice.invoice_status,
                    "label": INVOICE_STATUS_LABELS.get(invoice.invoice_status, "UNKNOWN")
                },
                "credit_notes": credit_note_map.get(invoice.id, [])
            }
        # Add invoice to site's invoice array
        site_map[site_id]["invoices"].append({
            "invoice_id": invoice.id,
            "invoice_no": invoice.invoice_no,
            "invoice_date": str(invoice.invoice_date) if invoice.invoice_date else None,
            "invoice_amount": invoice.invoice_amount,
            "invoice_status": {
                "code": invoice.invoice_status,
                "label": INVOICE_STATUS_LABELS.get(invoice.invoice_status, "UNKNOWN")
            }
        })
    invoices_list = list(site_map.values())

    total_pages = (filtered_total + per_page - 1) // per_page if filtered_total else 0

    total_invoice_amount = sum(
        invoice["invoice_amount"] or 0
        for site in invoices_list
        for invoice in site.get("invoices", [])
    )
    total_invoices = sum(len(site.get("invoices", [])) for site in invoices_list)

    # Calculate total PO value (sum of all unique po_details["po_amount"])
    unique_po_amounts = set()
    for site in invoices_list:
        po_details = site.get("po_details")
        if po_details and po_details.get("po_amount") is not None:
            unique_po_amounts.add(po_details["po_amount"])
    total_po_value = sum(unique_po_amounts)


    # Completion %: invoices that have reached the terminal PAID state
    # (lifecycle: SUBMITTED → ACCEPTED → PAID; REJECTED is a dead-end, not
    # "completed"). Earlier this used code 3 (= REJECTED), so the figure was
    # almost always 0 even after invoices had been fully paid.
    completed_status_code = InvoiceStatus.PAID
    completed_invoices = 0
    for site in invoices_list:
        completed_invoices += sum(
            1
            for invoice in site.get("invoices", [])
            if invoice["invoice_status"]["code"] == completed_status_code
        )
    if total_invoices > 0:
        completion_percentage_of_invoices = round(
            (completed_invoices / total_invoices) * 100, 2
        )
    else:
        completion_percentage_of_invoices = 0.0

    return SuccessResponse(
        code=200,
        message="Invoices fetched successfully",
        data={
            "page": page,
            "page_size": per_page,
            "total_count": filtered_total,
            "total_records": filtered_total,
            "total_pages": total_pages,
            "records": invoices_list,
            "total_invoices": total_invoices,
            "total_invoice_amount": total_invoice_amount,
            "total_po_value": total_po_value,
            "completion_percentage_of_invoices": completion_percentage_of_invoices
        },
        success=True,
    )


def summarize_invoice_records(
    attendance_db: Session,
    projects_db: Session,
    employees_db: Session,
    filters,
) -> SuccessResponse:
    """
    Summarize invoice records month-wise with project breakdown.
    
    For each month, provides:
    - Total projects with invoices
    - Project-wise breakdown:
      - Number of sites
      - Total work done amount
      - Total WCC amount
      - Total invoice amount
      - Invoice status breakdown
    - Overall monthly totals
    
    Args:
        attendance_db: Attendance database session
        projects_db: Projects database session
        employees_db: Employees database session
        filters: Filters for date range, project, etc.
        
    Returns:
        SuccessResponse with monthly invoice summary
    """
    
    # ========================================
    # 1. Get date range from filters
    # ========================================
    from_date = getattr(filters, 'from_date', None)
    to_date = getattr(filters, 'to_date', None)
    
    # Try to get date range from date_filter if provided
    if not from_date and not to_date and hasattr(filters, 'date_filter') and filters.date_filter:
        from_date, to_date = get_date_range_from_filter(filters.date_filter)
    
    # If still no dates, don't filter by date (get all records)
    # This is different from other endpoints - we want to see all invoices if no date specified
    
    # ========================================
    # 2. Get all invoices with WorkSite (with optional date filter)
    # ========================================
    invoices_query = (
        attendance_db.query(InvoiceSubmission, WorkSite)
        .join(WorkSite, WorkSite.id == InvoiceSubmission.work_site_id)
    )
    
    # Apply date filter only if dates are provided
    if from_date and to_date:
        invoices_query = invoices_query.filter(
            InvoiceSubmission.invoice_date >= from_date,
            InvoiceSubmission.invoice_date <= to_date
        )
    
    invoices_with_worksites = invoices_query.all()
    
    if not invoices_with_worksites:
        return SuccessResponse(
            code=200,
            message="No invoices found for the given date range",
            data={"records": []},
            success=True
        )
    
    # ========================================
    # 3. Get unique project IDs and fetch project details using fetcher
    # ========================================
    project_ids = list(set(ws.project_id for _, ws in invoices_with_worksites))
    
    projects_dict = fetch_projects_data(projects_db=projects_db, project_ids=set(project_ids))
    
    # Get client details using fetcher
    client_ids = list(set(p.client_id for p in projects_dict.values()))
    clients_dict = fetch_clients_data(projects_db=projects_db, client_ids=set(client_ids))
    
    # ========================================
    # 4. Get unique work_site_ids and fetch WCC submissions
    # ========================================
    work_site_ids = list(set(inv.work_site_id for inv, _ in invoices_with_worksites))
    
    # Get all WCC submissions for these work sites
    wcc_submissions = (
        attendance_db.query(WCCSubmission)
        .filter(WCCSubmission.work_site_id.in_(work_site_ids))
        .all()
    )
    
    # Group WCC by work_site_id
    wcc_by_worksite = {}
    for wcc in wcc_submissions:
        if wcc.work_site_id not in wcc_by_worksite:
            wcc_by_worksite[wcc.work_site_id] = []
        wcc_by_worksite[wcc.work_site_id].append(wcc)
    
    # ========================================
    # 5. Get work done submissions for these work sites
    # ========================================
    work_done_submissions = (
        attendance_db.query(WorkDoneSubmission)
        .filter(WorkDoneSubmission.work_site_id.in_(work_site_ids))
        .all()
    )
    
    # Group work done by work_site_id
    work_done_by_worksite = {}
    for wd in work_done_submissions:
        if wd.work_site_id not in work_done_by_worksite:
            work_done_by_worksite[wd.work_site_id] = []
        work_done_by_worksite[wd.work_site_id].append(wd)
    
    # ========================================
    # 6. Group by month and project
    # ========================================
    
    
    monthly_data = defaultdict(lambda: defaultdict(lambda: {
        'sites': [],
        'work_done_amount': 0,
        'wcc_amount': 0,
        'invoice_amount': 0,
        'invoice_statuses': defaultdict(int)
    }))
    
    for invoice, work_site in invoices_with_worksites:
        # Get month-year key
        month_key = invoice.invoice_date.strftime('%Y-%m')  # e.g., "2024-07"
        month_name = invoice.invoice_date.strftime('%B %Y')  # e.g., "July 2024"
        
        project_id = work_site.project_id
        
        # Add site
        monthly_data[month_key][project_id]['sites'].append({
            'work_site_id': work_site.id,
            'site_id': work_site.site_id,
            'invoice_id': invoice.id,
            'invoice_no': invoice.invoice_no
        })
        
        # Add work done amount
        work_dones = work_done_by_worksite.get(work_site.id, [])
        work_done_total = sum(wd.amount or 0 for wd in work_dones)
        monthly_data[month_key][project_id]['work_done_amount'] += work_done_total
        
        # Add WCC amount
        wccs = wcc_by_worksite.get(work_site.id, [])
        wcc_total = sum(wcc.work_done or 0 for wcc in wccs)
        monthly_data[month_key][project_id]['wcc_amount'] += wcc_total
        
        # Add invoice amount
        monthly_data[month_key][project_id]['invoice_amount'] += invoice.invoice_amount or 0
        
        # Count invoice status
        status_label = INVOICE_STATUS_LABELS.get(invoice.invoice_status, "UNKNOWN")
        monthly_data[month_key][project_id]['invoice_statuses'][status_label] += 1
        
        # Store month name
        monthly_data[month_key][project_id]['month_name'] = month_name
    
    # ========================================
    # 7. Build response
    # ========================================
    summary = []
    
    for month_key in sorted(monthly_data.keys()):
        projects_data = monthly_data[month_key]
        
        # Overall monthly totals
        total_sites = 0
        total_work_done = 0
        total_wcc_amount = 0
        total_invoice_amount = 0
        
        projects_list = []
        
        for project_id, data in projects_data.items():
            project = projects_dict.get(project_id)
            client = clients_dict.get(project.client_id) if project else None
            
            site_count = len(data['sites'])
            total_sites += site_count
            total_work_done += data['work_done_amount']
            total_wcc_amount += data['wcc_amount']
            total_invoice_amount += data['invoice_amount']
            
            projects_list.append({
                'project_id': project_id,
                'project_name': project.name if project else None,
                'client_name': client.company_name if client else None,
                'no_of_sites': site_count,
                'work_done_amount': round(data['work_done_amount'], 2),
                'wcc_amount': round(data['wcc_amount'], 2),
                'invoice_amount': round(data['invoice_amount'], 2),
                'invoice_status_breakdown': dict(data['invoice_statuses']),
                'ar_status': None,
                'ageing': None,
                'pending_amount': None,
                'remarks': None
            })
        
        summary.append({
            'month': data['month_name'],
            'month_key': month_key,
            'total_projects': len(projects_data),
            'total_sites': total_sites,
            'total_work_done_amount': round(total_work_done, 2),
            'total_wcc_amount': round(total_wcc_amount, 2),
            'total_invoice_amount': round(total_invoice_amount, 2),
            'projects': projects_list
        })
    
    # ========================================
    # 8. Pagination
    # ========================================
    page = filters.page
    page_size = filters.page_size
    is_all = getattr(filters, 'is_all', False)
    
    total_count = len(summary)
    
    if is_all:
        paginated_summary = summary
        total_pages = 1
        page = 1
        page_size = len(summary)
    else:
        total_pages = (total_count + page_size - 1) // page_size
        start_index = (page - 1) * page_size
        end_index = start_index + page_size
        paginated_summary = summary[start_index:end_index]
    
    # Completion %: invoices that have reached the terminal PAID state
    # (lifecycle: SUBMITTED → ACCEPTED → PAID; REJECTED is a dead-end, not
    # "completed"). Earlier this used code 3 (= REJECTED), so the figure was
    # almost always 0 even after invoices had been fully paid.
    completed_status_code = InvoiceStatus.PAID
    paid_label = INVOICE_STATUS_LABELS.get(completed_status_code, "PAID")
    completed_invoices = 0
    total_invoices = 0
    for month in summary:
        for project in month['projects']:
            # If you want to count each site as an invoice, use site_count
            total_invoices += project['no_of_sites']
            if 'invoice_status_breakdown' in project:
                completed_invoices += project['invoice_status_breakdown'].get(
                    paid_label, 0
                )
    # If you want to sum invoice_amounts:
    total_invoice_amount = sum(
        project['invoice_amount'] for month in summary for project in month['projects']
    )
    # total_po_value is not available in this summary, so set to 0
    total_po_value = 0
    if total_invoices > 0:
        completion_percentage_of_invoices = round(
            (completed_invoices / total_invoices) * 100, 2
        )
    else:
        completion_percentage_of_invoices = 0.0
    return SuccessResponse(
        code=200,
        message="Invoice records summarized successfully",
        data={
            'page': page,
            'page_size': page_size,
            'total_count': total_count,
            'total_records': len(paginated_summary),
            'total_pages': total_pages,
            'records': paginated_summary,
            'total_invoices': total_invoices,
            'total_invoice_amount': total_invoice_amount,
            'total_po_value': total_po_value,
            'completion_percentage_of_invoices': completion_percentage_of_invoices
        },
        success=True
    )


def get_invoice_activity_wise_details(
    attendance_db: Session,
    projects_db: Session,
    employees_db: Session,
    filters=None,
) -> SuccessResponse | ErrorResponse:
    """
    Get detailed invoice tracking information for a specific work site.
    
    This endpoint provides comprehensive invoice details including:
    - Invoice summary (date, amount, status)
    - Project, circle, and site information
    - PM details
    - PO details
    - WCC summary
    - Activity-wise breakdown with assignments
    
    Args:
        attendance_db: Attendance database session
        projects_db: Projects database session
        employees_db: Employees database session
        work_site_id: Work site ID
        
    Returns:
        SuccessResponse with invoice details or ErrorResponse if not found
    """
    
    # ========================================

    # ...existing code...
    # Fetch all invoices with their work sites
    invoices_with_sites = (
        attendance_db.query(InvoiceSubmission, WorkSite)
        .join(WorkSite, WorkSite.id == InvoiceSubmission.work_site_id)
        .all()
    )

    if not invoices_with_sites:
        return SuccessResponse(
            code=200,
            message="No invoices found",
            data={"records": []},
            success=True
        )

    # Gather all work_site_ids and invoice_ids
    work_site_ids = list({ws.id for _, ws in invoices_with_sites})
    invoice_ids = [inv.id for inv, _ in invoices_with_sites]

    # Fetch all required data
    work_sites_dict = {ws.id: ws for _, ws in invoices_with_sites}
    projects_dict = fetch_projects_data(projects_db=projects_db, project_ids={ws.project_id for ws in work_sites_dict.values()})
    sites_dict = fetch_sites_data(projects_db=projects_db, site_ids={ws.site_id for ws in work_sites_dict.values()})
    circles_dict = fetch_circles_data(projects_db=projects_db, circle_ids={ws.circle_id for ws in work_sites_dict.values() if ws.circle_id})
    po_objs = projects_db.query(PurchaseOrder).filter(PurchaseOrder.id.in_([ws.purchase_order_id for ws in work_sites_dict.values()])).all()
    po_dict = {po.id: po for po in po_objs}
    credit_notes = attendance_db.query(CreditNote).filter(CreditNote.invoice_id.in_(invoice_ids), CreditNote.is_active == 1).all()
    credit_note_map = defaultdict(list)
    for cn in credit_notes:
        credit_note_map[cn.invoice_id].append({
            "id": cn.id,
            "credit_note": cn.credit_note,
            "credit_number": cn.credit_number,
            "credit_date": cn.credit_date,
            "credit_amount": cn.credit_amount,
            "created_at": cn.created_at,
            "updated_at": cn.updated_at
        })
    wcc_amounts = defaultdict(float)
    wccs = attendance_db.query(WCCSubmission).filter(WCCSubmission.work_site_id.in_(work_site_ids)).all()
    for wcc in wccs:
        wcc_amounts[wcc.work_site_id] += wcc.work_done or 0
    work_done_amounts = defaultdict(float)
    wds = attendance_db.query(WorkDoneSubmission).filter(WorkDoneSubmission.work_site_id.in_(work_site_ids)).all()
    for wd in wds:
        work_done_amounts[wd.work_site_id] += wd.amount or 0

    # Fetch all assignments with details for all work sites
    all_assignments = []
    for ws_id in work_site_ids:
        all_assignments.extend(fetch_assignments_with_details(attendance_db=attendance_db, work_site_id=ws_id))

    # Get all employees
    employee_ids = list(set(
        [a.employee_id for a, _, _, _ in all_assignments] +
        ([a[0].assigned_by for a in all_assignments] if all_assignments else [])
    ))
    employees_dict = fetch_employees_data(employees_db=employees_db, employee_ids=set(employee_ids))

    # Get all types and activities
    type_ids = list(set(wsa.type_id for _, wsa, _, _ in all_assignments))
    activity_ids = list(set(wsa.activity_id for _, wsa, _, _ in all_assignments))
    types_dict, activities_dict = fetch_types_activities_data(
        projects_db=projects_db,
        type_ids=set(type_ids),
        activity_ids=set(activity_ids)
    )

    # For each invoice, find its specific activity/type and build the record
    from app.crud.invoice.response_builders import build_type_obj, build_activity_obj, build_invoice_status_obj
    records = []
    for invoice, work_site in invoices_with_sites:
        ws_id = work_site.id
        project = projects_dict.get(work_site.project_id)
        site = sites_dict.get(work_site.site_id)
        circle = circles_dict.get(work_site.circle_id) if work_site.circle_id else None
        po = po_dict.get(work_site.purchase_order_id)
        pm_map = fetch_pm_assignments(attendance_db=attendance_db, work_site_ids=[ws_id])
        pm_id = pm_map.get(ws_id)
        pms_dict = fetch_employees_data(employees_db=employees_db, employee_ids={pm_id} if pm_id else set())
        pm = pms_dict.get(pm_id) if pm_id else None
        wcc_amount = wcc_amounts[ws_id]
        work_amount = work_done_amounts[ws_id]
        diff = work_amount - wcc_amount
        extra_amount = diff if diff > 0 else 0
        write_off_amount = -diff if diff < 0 else 0
        # Find the activity/type for this invoice (assuming one per invoice)
        wsa = attendance_db.query(WorkSiteActivity).filter(WorkSiteActivity.work_site_id == ws_id).first()
        type_obj = types_dict.get(wsa.type_id) if wsa else None
        activity_obj = activities_dict.get(wsa.activity_id) if wsa else None
        # Fetch work done and status for this invoice/activity
        work_done_obj = attendance_db.query(WorkDoneSubmission).filter(WorkDoneSubmission.work_site_id == ws_id).first()
        work_done_status_code = work_done_obj.status if work_done_obj else None
        work_done_amount = work_done_obj.amount if work_done_obj else None
        # Build label for work_done_status if possible
        work_done_status_label = None
        if work_done_status_code is not None:
            work_done_status_label = INVOICE_STATUS_LABELS.get(work_done_status_code, str(work_done_status_code))
        # Defensive: Only pass circle if it has circle_code attribute, else None
        circle_for_builder = circle
        if circle and not hasattr(circle, "code"):
            circle_for_builder = None
        records.append({
            "invoice_id": invoice.id,
            "invoice_no": invoice.invoice_no,
            "invoice_date": str(invoice.invoice_date) if invoice.invoice_date else None,
            "invoice_amount": invoice.invoice_amount,
            "invoice_status": build_invoice_status_obj(invoice.invoice_status),
            "site": build_site_obj(site, work_site=work_site),
            "project": build_project_obj(project),
            "circle": build_circle_obj(circle_for_builder),
            "pm": build_pm_obj(pm),
            "po_details": build_po_obj(po),
            "type": build_type_obj(type_obj),
            "activity": build_activity_obj(activity_obj),
            "wcc_amount": wcc_amount,
            "work_amount": work_amount,
            "extra_amount": extra_amount,
            "write_off_amount": write_off_amount,
            "work_done": work_done_amount,
            "work_done_status": {
                "code": work_done_status_code,
                "label": work_done_status_label
            },
            "wcc_grn_number": None,
            "credit_notes": credit_note_map.get(invoice.id, []),
        })

    # Apply filters from InvoiceActivityWiseFilters
    filtered_records = records
    if filters:
        if getattr(filters, "project_id", None):
            filtered_records = [r for r in filtered_records if r["project"] and r["project"]["project_id"] == filters.project_id]
        if getattr(filters, "circle_id", None):
            filtered_records = [r for r in filtered_records if r["circle"] and r["circle"]["circle_id"] == filters.circle_id]
        if getattr(filters, "site_id", None):
            filtered_records = [r for r in filtered_records if r["site"] and r["site"]["site_id"] == filters.site_id]
        if getattr(filters, "pm_name", None):
            pm_name = filters.pm_name.strip().lower()
            filtered_records = [r for r in filtered_records if r["pm"] and pm_name in (r["pm"]["pm_name"] or "").lower()]
        if getattr(filters, "type_id", None):
            filtered_records = [r for r in filtered_records if r["type"] and r["type"]["type_id"] == filters.type_id]
        if getattr(filters, "activity_id", None):
            filtered_records = [r for r in filtered_records if r["activity"] and r["activity"]["activity_id"] == filters.activity_id]
        if getattr(filters, "status", None):
            filtered_records = [r for r in filtered_records if r["invoice_status"] and r["invoice_status"]["code"] == filters.status]
        if getattr(filters, "search", None):
            search_term = filters.search.strip().lower()
            filtered_records = [
                r for r in filtered_records
                if (
                    (r["project"] and search_term in (r["project"].get("project_name", "") or "").lower())
                    or (r["site"] and search_term in (r["site"].get("site_id", "") or "").lower())
                )
            ]
        page = filters.page or 1
        page_size = filters.page_size or 10
    else:
        page = 1
        page_size = 10
    total_invoices = len(filtered_records)
    total_invoice_amount = sum(r["invoice_amount"] or 0 for r in filtered_records)
    # total_po_value: sum of unique po_details["po_amount"] in filtered_records
    unique_po_amounts = set()
    for r in filtered_records:
        po_details = r.get("po_details")
        if po_details and po_details.get("po_amount") is not None:
            unique_po_amounts.add(po_details["po_amount"])
    total_po_value = sum(unique_po_amounts)
    # Completion %: invoices that have reached the terminal PAID state
    # (lifecycle: SUBMITTED → ACCEPTED → PAID; REJECTED is a dead-end, not
    # "completed"). Earlier this used code 3 (= REJECTED), so the figure was
    # almost always 0 even after invoices had been fully paid.
    completed_status_code = InvoiceStatus.PAID
    completed_invoices = sum(
        1
        for r in filtered_records
        if r["invoice_status"]["code"] == completed_status_code
    )
    if total_invoices > 0:
        completion_percentage_of_invoices = round(
            (completed_invoices / total_invoices) * 100, 2
        )
    else:
        completion_percentage_of_invoices = 0.0

    # is_export: bypass pagination and return every filtered record in a single
    # page. Mirrors the contract used by other "/details" endpoints so the
    # frontend can re-use the same export flow.
    is_export = bool(getattr(filters, "is_export", False)) if filters else False
    if is_export:
        paginated_records = filtered_records
        page = 1
        page_size = total_invoices
        total_pages = 1
    else:
        total_pages = (total_invoices + page_size - 1) // page_size if page_size else 1
        paginated_records = filtered_records[(page-1)*page_size: page*page_size]
    return SuccessResponse(
        code=200,
        message="Invoice activity-wise details fetched successfully",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_invoices,
            "total_pages": total_pages,
            "records": paginated_records,
            "total_invoices": total_invoices,
            "total_invoice_amount": total_invoice_amount,
            "total_po_value": total_po_value,
            "completion_percentage_of_invoices": completion_percentage_of_invoices
        },
        success=True
    )


