"""
Get vendor work assignments — mirror of app/crud/work/get_work_assignments.py.
Same shape: filters, search, role-based access, status counts, grouping by
(vendor_id, work_site_id), pagination, column selection.

Adapted for vendors:
- VendorWorkAssignment instead of AssignWork
- Vendor instead of Employee (display_name, vendor_code)
- VendorWorkProgress instead of WorkProgress
- No Attendance lookup (vendors don't have check-in/check-out)
- Role access: ops/admin/hr see all; others see only their own assigned_by rows
  (vendors don't have reporting_manager)
"""

from collections import defaultdict
from datetime import datetime

from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session, aliased

from app.crud.vendors.constants import VendorType
from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.crud.vendors.work_operations.helpers import (
    calculate_site_status_from_assignments,
    calculate_type_status_from_assignments,
)
from app.models.model import (
    Activity,
    Circle,
    Employee,
    POType,
    POTypeActivity,
    Project,
    PurchaseOrder,
    Site,
    Type,
    Vendor,
    VendorWorkAssignment,
    VendorWorkProgress,
    WorkSite,
    WorkSiteActivity,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, search_filter


def get_vendor_work_assignments(
    *,
    filters: dict,
    attendance_db: Session,
    employees_db: Session,
    projects_db: Session,
    current_user,
):
    """
    Fetch vendor work assignments with filtering, pagination, and role-based access.
    Supported filters mirror the employee `WorkAssignmentFilters` (vendor_id replaces employee_id).
    """
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)
    columns = filters.get("columns")

    if page is None or not isinstance(page, int) or page < 1:
        page = 1
    if page_size is None or not isinstance(page_size, int) or page_size < 1:
        page_size = 10

    query = attendance_db.query(VendorWorkAssignment)

    user_id = current_user["employee_id"]
    user_role = str(current_user.get("role", "")).lower()

    # ── Date range / exact date ──
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            data={},
        )
    if from_date is not None and to_date is not None:
        query = query.filter(cast(VendorWorkAssignment.created_at, Date) >= from_date)
        query = query.filter(cast(VendorWorkAssignment.created_at, Date) <= to_date)
    date = filters.get("date")
    if date is not None:
        query = query.filter(cast(VendorWorkAssignment.created_at, Date) == date)

    # ── ID filters (CSV) ──
    query = csv_filter(
        query, VendorWorkAssignment.vendor_id, filters.get("vendor_id"), func_lower=False
    )
    query = csv_filter(
        query, VendorWorkAssignment.assigned_by, filters.get("assigned_by"), func_lower=False
    )

    # ── Search across vendor + project + site + circle + type + activity names ──
    search = filters.get("search")
    if search:
        # Vendor (employees DB)
        vendor_search_query = employees_db.query(Vendor.id)
        vendor_search_query = search_filter(
            vendor_search_query,
            search,
            Vendor.display_name,
            Vendor.vendor_code,
            Vendor.gst_number,
        )
        matching_vendor_ids = [row.id for row in vendor_search_query.all()]

        project_search_query = projects_db.query(Project.id)
        project_search_query = search_filter(project_search_query, search, Project.name)
        matching_project_ids = [row.id for row in project_search_query.all()]

        site_search_query = projects_db.query(Site.id)
        site_search_query = search_filter(site_search_query, search, Site.name)
        matching_site_ids = [row.id for row in site_search_query.all()]

        circle_search_query = projects_db.query(Circle.id)
        circle_search_query = search_filter(circle_search_query, search, Circle.name)
        matching_circle_ids = [row.id for row in circle_search_query.all()]

        # Type + Activity → resolve to matching work_site_activity_ids (attendance DB)
        type_search_query = projects_db.query(Type.id)
        type_search_query = search_filter(type_search_query, search, Type.name)
        matching_type_ids = [row.id for row in type_search_query.all()]

        activity_search_query = projects_db.query(Activity.id)
        activity_search_query = search_filter(activity_search_query, search, Activity.name)
        matching_activity_ids = [row.id for row in activity_search_query.all()]

        matching_wsa_ids = []
        if matching_type_ids or matching_activity_ids:
            wsa_search_query = attendance_db.query(WorkSiteActivity.id)
            from sqlalchemy import or_ as _or
            wsa_conditions = []
            if matching_type_ids:
                wsa_conditions.append(WorkSiteActivity.type_id.in_(matching_type_ids))
            if matching_activity_ids:
                wsa_conditions.append(
                    WorkSiteActivity.activity_id.in_(matching_activity_ids)
                )
            wsa_search_query = wsa_search_query.filter(_or(*wsa_conditions))
            matching_wsa_ids = [row.id for row in wsa_search_query.all()]

        if any(
            [
                matching_vendor_ids,
                matching_project_ids,
                matching_site_ids,
                matching_circle_ids,
                matching_wsa_ids,
            ]
        ):
            WorkSiteAlias = aliased(WorkSite)
            query = query.join(
                WorkSiteAlias, VendorWorkAssignment.work_site_id == WorkSiteAlias.id
            )
            query = query.filter(
                (
                    VendorWorkAssignment.vendor_id.in_(matching_vendor_ids)
                    | WorkSiteAlias.project_id.in_(matching_project_ids)
                    | WorkSiteAlias.site_id.in_(matching_site_ids)
                    | WorkSiteAlias.circle_id.in_(matching_circle_ids)
                    | VendorWorkAssignment.work_site_activity_id.in_(matching_wsa_ids)
                )
            )
        else:
            return SuccessResponse(
                code=200,
                message="No records found for the given search.",
                data={
                    "records": [],
                    "total_count": 0,
                    "status_counts": {
                        "pending_acceptance": 0,
                        "in_progress": 0,
                        "ready_to_submit": 0,
                        "l1_review": 0,
                        "l1_approved": 0,
                        "l2_accepted": 0,
                    },
                },
                success=True,
            )

    # ── Join WorkSite for project/site/po/circle filters ──
    WorkSiteAlias = aliased(WorkSite)
    project_id = filters.get("project_id")
    site_id = filters.get("site_id")
    po_id = filters.get("po_id")
    circle_code = filters.get("circle_code")
    visit_no_filter = filters.get("visit_no")

    if (
        project_id is not None
        or site_id is not None
        or po_id is not None
        or circle_code is not None
    ):
        query = query.join(
            WorkSiteAlias, VendorWorkAssignment.work_site_id == WorkSiteAlias.id
        )
        query = csv_filter(
            query, WorkSiteAlias.project_id, project_id, func_lower=False
        )
        query = csv_filter(query, WorkSiteAlias.site_id, site_id, func_lower=False)
        query = csv_filter(
            query, WorkSiteAlias.purchase_order_id, po_id, func_lower=False
        )
        if circle_code is not None:
            circle_ids = [
                row.id
                for row in projects_db.query(Circle.id)
                .filter(Circle.code.ilike(f"%{circle_code}%"))
                .all()
            ]
            if circle_ids:
                query = query.filter(WorkSiteAlias.circle_id.in_(circle_ids))
            else:
                return SuccessResponse(
                    code=200,
                    message="No records found for the given circle_code.",
                    data={
                        "records": [],
                        "total_count": 0,
                        "pending_count": 0,
                        "in_progress_count": 0,
                        "completed_count": 0,
                    },
                    success=True,
                )

    # ── type_id / activity_id via WorkSiteActivity subquery ──
    type_id = filters.get("type_id")
    activity_id = filters.get("activity_id")
    if type_id is not None or activity_id is not None:
        wsa_query = attendance_db.query(WorkSiteActivity.id)
        if type_id is not None:
            wsa_query = csv_filter(
                wsa_query, WorkSiteActivity.type_id, type_id, func_lower=False
            )
        if activity_id is not None:
            wsa_query = csv_filter(
                wsa_query, WorkSiteActivity.activity_id, activity_id, func_lower=False
            )
        work_site_activity_ids = [row[0] for row in wsa_query.all()]
        if work_site_activity_ids:
            query = query.filter(VendorWorkAssignment.work_site_activity_id.in_(work_site_activity_ids))
        else:
            all_records = []

    # ── All other filters except status (dynamic getattr) ──
    for field, value in filters.items():
        if value is not None and field not in (
            "from_date",
            "to_date",
            "date",
            "status",
            "project_id",
            "site_id",
            "type_id",
            "activity_id",
            "vendor_id",
            "assigned_by",
            "po_id",
            "circle_code",
        ):
            col = getattr(VendorWorkAssignment, field, None)
            if col is not None:
                if field in ("started_at", "completed_at", "created_at") and value:
                    query = query.filter(cast(col, Date) == value)
                else:
                    query = query.filter(col == value)

    # ── Status filter (CSV; accepts numeric or label) ──
    status_filter = filters.get("status")
    if status_filter is not None:
        if isinstance(status_filter, str) and "," in status_filter:
            values = [v.strip().upper() for v in status_filter.split(",") if v.strip()]
            status_codes = []
            for v in values:
                try:
                    status_codes.append(int(v))
                except Exception:
                    code = VendorWorkStatus.code_from_name(v)
                    if code is not None:
                        status_codes.append(code)
            if status_codes:
                query = query.filter(VendorWorkAssignment.status.in_(status_codes))
        else:
            try:
                status_code = int(status_filter)
                if status_code in VendorWorkStatus.LABELS:
                    query = query.filter(VendorWorkAssignment.status == status_code)
            except Exception:
                status_code = VendorWorkStatus.code_from_name(status_filter)
                if status_code is not None:
                    query = query.filter(VendorWorkAssignment.status == status_code)

    # ── Role-based access ──
    if user_role in ("ops", "admin", "hr"):
        pass
    else:
        # Non-admin roles: see only assignments they themselves made
        query = query.filter(VendorWorkAssignment.assigned_by == user_id)

    query = query.order_by(VendorWorkAssignment.created_at.desc())

    # Filtered total
    filtered_query = query.with_entities(VendorWorkAssignment.id)
    total_count = filtered_query.count()

    # ── Re-apply for status counts (without status filter) ──
    base_status_query = attendance_db.query(VendorWorkAssignment)
    if from_date is not None and to_date is not None:
        base_status_query = base_status_query.filter(
            cast(VendorWorkAssignment.created_at, Date) >= from_date
        )
        base_status_query = base_status_query.filter(
            cast(VendorWorkAssignment.created_at, Date) <= to_date
        )
    if date is not None:
        base_status_query = base_status_query.filter(
            cast(VendorWorkAssignment.created_at, Date) == date
        )
    base_status_query = csv_filter(
        base_status_query,
        VendorWorkAssignment.vendor_id,
        filters.get("vendor_id"),
        func_lower=False,
    )
    base_status_query = csv_filter(
        base_status_query,
        VendorWorkAssignment.assigned_by,
        filters.get("assigned_by"),
        func_lower=False,
    )
    if project_id is not None or site_id is not None or po_id is not None:
        base_status_query = base_status_query.join(
            WorkSiteAlias, VendorWorkAssignment.work_site_id == WorkSiteAlias.id
        )
        base_status_query = csv_filter(
            base_status_query, WorkSiteAlias.project_id, project_id, func_lower=False
        )
        base_status_query = csv_filter(
            base_status_query, WorkSiteAlias.site_id, site_id, func_lower=False
        )
        base_status_query = csv_filter(
            base_status_query, WorkSiteAlias.purchase_order_id, po_id, func_lower=False
        )
    if type_id is not None or activity_id is not None:
        wsa_query = attendance_db.query(WorkSiteActivity.id)
        if type_id is not None:
            wsa_query = csv_filter(
                wsa_query, WorkSiteActivity.type_id, type_id, func_lower=False
            )
        if activity_id is not None:
            wsa_query = csv_filter(
                wsa_query, WorkSiteActivity.activity_id, activity_id, func_lower=False
            )
        ids_for_count = [row[0] for row in wsa_query.all()]
        if ids_for_count:
            base_status_query = base_status_query.filter(
                VendorWorkAssignment.work_site_activity_id.in_(ids_for_count)
            )
    for field, value in filters.items():
        if value is not None and field not in (
            "from_date",
            "to_date",
            "date",
            "status",
            "project_id",
            "site_id",
            "type_id",
            "activity_id",
            "vendor_id",
            "assigned_by",
            "po_id",
        ):
            col = getattr(VendorWorkAssignment, field, None)
            if col is not None:
                if field in ("started_at", "completed_at", "created_at") and value:
                    base_status_query = base_status_query.filter(
                        cast(col, Date) == value
                    )
                else:
                    base_status_query = base_status_query.filter(col == value)
    if user_role not in ("ops", "admin", "hr"):
        base_status_query = base_status_query.filter(
            VendorWorkAssignment.assigned_by == user_id
        )

    pending_count = base_status_query.filter(
        VendorWorkAssignment.status == VendorWorkStatus.PENDING_ACCEPTANCE
    ).count()
    in_progress_count = base_status_query.filter(
        VendorWorkAssignment.status == VendorWorkStatus.IN_PROGRESS
    ).count()
    completed_count = base_status_query.filter(
        VendorWorkAssignment.status == VendorWorkStatus.L2_ACCEPTED
    ).count()

    # ── Fetch all filtered records ──
    if "all_records" not in locals():
        all_records = query.order_by(VendorWorkAssignment.created_at.desc()).all()

    # ── Batch prefetch related objects ──
    work_site_activity_ids = set(rec.work_site_activity_id for rec in all_records)
    work_site_ids = set(rec.work_site_id for rec in all_records)
    assigned_by_ids = set(rec.assigned_by for rec in all_records)
    vendor_ids = set(rec.vendor_id for rec in all_records)

    work_site_activities = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_site_activity_ids))
        .all()
    )
    work_site_activities_map = {wsa.id: wsa for wsa in work_site_activities}

    work_sites = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(work_site_ids)).all()
    )
    work_sites_map = {ws.id: ws for ws in work_sites}

    type_ids_set = set(wsa.type_id for wsa in work_site_activities)
    activity_ids_set = set(wsa.activity_id for wsa in work_site_activities)
    types = projects_db.query(Type).filter(Type.id.in_(type_ids_set)).all()
    activities = (
        projects_db.query(Activity).filter(Activity.id.in_(activity_ids_set)).all()
    )
    types_map = {t.id: t for t in types}
    activities_map = {a.id: a for a in activities}

    project_ids = set(ws.project_id for ws in work_sites)
    site_ids_set = set(ws.site_id for ws in work_sites)
    circle_ids = set(ws.circle_id for ws in work_sites)
    projects = projects_db.query(Project).filter(Project.id.in_(project_ids)).all()
    sites = projects_db.query(Site).filter(Site.id.in_(site_ids_set)).all()
    circles = projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    projects_map = {p.id: p for p in projects}
    sites_map = {s.id: s for s in sites}
    circles_map = {c.id: c for c in circles}

    # Vendors live in employees DB. vendor_type_id is now a fixed enum code.
    vendors = (
        employees_db.query(Vendor)
        .filter(Vendor.id.in_(vendor_ids))
        .all()
    )
    vendor_map = {v.id: (v, VendorType.label(v.vendor_type_id)) for v in vendors}

    # Assigned-by employees
    assigned_by_emps = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(assigned_by_ids))
        .all()
    )
    assigned_by_map = {e.employee_id: e for e in assigned_by_emps}

    po_ids = set(
        ws.purchase_order_id for ws in work_sites if ws and ws.purchase_order_id
    )
    po_objs = (
        projects_db.query(PurchaseOrder).filter(PurchaseOrder.id.in_(po_ids)).all()
    )
    po_map = {po.id: po for po in po_objs}

    # ── PO rate lookup: (po_id, type_id) → po_type_id, then (po_type_id, activity_id) → amount ──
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
            POTypeActivity.po_type_id.in_(pt_ids),
            POTypeActivity.is_active == 1,
        )
        .all()
        if pt_ids
        else []
    )
    pt_activity_amount = {
        (pta.po_type_id, pta.activity_id): pta.amount for pta in pt_activities
    }

    # ── Visit count from VendorWorkProgress (vendor_id, work_site_id, date) ──
    workprogress_keys = set(
        (rec.vendor_id, rec.work_site_id, rec.created_at.date())
        for rec in all_records
        if rec.created_at
    )
    workprogress_counts = defaultdict(int)
    if workprogress_keys:
        wp_query = (
            attendance_db.query(
                VendorWorkProgress.vendor_id,
                VendorWorkProgress.work_site_id,
                func.date(VendorWorkProgress.started_at).label("date"),
                func.count().label("cnt"),
            )
            .filter(
                VendorWorkProgress.vendor_id.in_(set(k[0] for k in workprogress_keys)),
                VendorWorkProgress.work_site_id.in_(
                    set(k[1] for k in workprogress_keys)
                ),
                func.date(VendorWorkProgress.started_at).in_(
                    set(k[2] for k in workprogress_keys)
                ),
            )
            .group_by(
                VendorWorkProgress.vendor_id,
                VendorWorkProgress.work_site_id,
                func.date(VendorWorkProgress.started_at),
            )
        )
        for row in wp_query:
            workprogress_counts[(row.vendor_id, row.work_site_id, row.date)] = row.cnt

    # ── Column metadata ──
    allowed_columns = {
        "id": "id",
        "vendor": "vendor",
        "project": "project",
        "site": "site",
        "type": "type",
        "circle": "circle",
        "status": "status",
        "assigned_by": "assigned_by",
        "progress": "progress",
        "created_at": "created_at",
        "updated_at": "updated_at",
    }
    columns_list = [
        "vendor",
        "project",
        "site",
        "type",
        "status",
        "assigned_by",
        "progress",
        "created_at",
        "updated_at",
        "circle",
        "id",
    ]
    total_columns = len(columns_list)
    default_columns = ["vendor", "project", "site", "type", "status"]

    columns_param = (
        filters.get("columns") if filters and "columns" in filters else columns
    )
    requested_columns = (
        [col.strip() for col in columns_param.split(",") if col.strip()]
        if columns_param
        else []
    )
    if requested_columns and "id" not in requested_columns:
        requested_columns.insert(0, "id")
    if requested_columns:
        user_requested = [col for col in requested_columns if col != "id"]
        invalid_columns = [col for col in user_requested if col not in allowed_columns]
        if invalid_columns:
            return ErrorResponse(
                code=400,
                message=f"Invalid columns requested: {', '.join(invalid_columns)}",
                success=False,
            )

    status_map = {str(code): name for code, name in VendorWorkStatus.LABELS.items()}

    # ── Per-assignment progress count (visit_no = number of progress rows) ──
    all_record_ids = [rec.id for rec in all_records]
    progress_counts_by_assignment = {}
    if all_record_ids:
        for vwa_id, cnt in (
            attendance_db.query(
                VendorWorkProgress.vendor_work_assignment_id,
                func.count().label("cnt"),
            )
            .filter(VendorWorkProgress.vendor_work_assignment_id.in_(all_record_ids))
            .group_by(VendorWorkProgress.vendor_work_assignment_id)
            .all()
        ):
            progress_counts_by_assignment[vwa_id] = cnt

    # ── Group records by (vendor_id, work_site_id) — mirror of /work/all ──
    grouped = defaultdict(
        lambda: {
            "ids": [],
            "types": defaultdict(list),  # type_id -> [assignments]
            "vendor": None,
            "po": None,
            "project": None,
            "site": None,
            "circle": None,
            "status": None,
            "assigned_by": None,
            "visit_no": 0,
            "created_at": "",
            "updated_at": "",
            "assignments": [],
        }
    )

    for rec in all_records:
        wsa = work_site_activities_map.get(rec.work_site_activity_id)
        ws = work_sites_map.get(rec.work_site_id)
        type_obj = types_map.get(wsa.type_id) if wsa else None
        site_obj = sites_map.get(ws.site_id) if ws else None
        project_obj = projects_map.get(ws.project_id) if ws else None
        circle_obj = circles_map.get(ws.circle_id) if ws else None
        assigned_by_emp = assigned_by_map.get(rec.assigned_by)
        vendor_pair = vendor_map.get(rec.vendor_id)
        vendor_obj, vendor_type_name = vendor_pair if vendor_pair else (None, None)
        po_obj = (
            po_map.get(ws.purchase_order_id) if ws and ws.purchase_order_id else None
        )

        # Visit no per (vendor, site, date) — same flavor as /work/all
        visit_no = 0
        if ws and vendor_obj and rec.created_at:
            visit_no = workprogress_counts.get(
                (vendor_obj.id, ws.id, rec.created_at.date()), 0
            )

        group_key = (rec.vendor_id, rec.work_site_id)
        group = grouped[group_key]
        group["ids"].append(rec.id)
        group["assignments"].append(rec)

        if wsa and type_obj:
            group["types"][wsa.type_id].append(rec)

        if not group["vendor"]:
            group["vendor"] = {
                "id": vendor_obj.id if vendor_obj else None,
                "vendor_code": vendor_obj.vendor_code if vendor_obj else None,
                "name": vendor_obj.display_name if vendor_obj else None,
                "vendor_type": vendor_type_name,
                "check_in": "",
                "check_out": "",
            }
        if not group["po"]:
            group["po"] = {
                "id": po_obj.id if po_obj else None,
                "po_number": po_obj.po_number if po_obj else "",
            }
        if not group["project"]:
            group["project"] = {
                "id": project_obj.id if project_obj else None,
                "client": project_obj.client_id if project_obj else "",
                "name": project_obj.name if project_obj else "",
            }
        if not group["site"]:
            group["site"] = {
                "id": site_obj.id if site_obj else None,
                "site_id": site_obj.site_id if site_obj else "",
                "name": site_obj.name if site_obj else "",
                "work_site_id": ws.id if ws else None,
            }
        if not group["circle"]:
            group["circle"] = {
                "id": circle_obj.id if circle_obj else None,
                "code": circle_obj.code if circle_obj else "",
                "name": circle_obj.name if circle_obj else "",
            }
        # Latest assignment drives status/assigned_by/visit_no/timestamps
        # `group["created_at"]` is either None (first time) or a datetime
        # carried over from a previous iteration — compare directly, no
        # string parsing.
        existing_created_at = group.get("created_at")
        if not group["status"] or (
            rec.created_at
            and (existing_created_at is None or rec.created_at > existing_created_at)
        ):
            group["status"] = {
                "code": rec.status,
                "label": VendorWorkStatus.name(rec.status),
            }
            group["assigned_by"] = {
                "id": assigned_by_emp.employee_id if assigned_by_emp else None,
                "name": assigned_by_emp.short_name if assigned_by_emp else "",
            }
            group["visit_no"] = visit_no
            group["created_at"] = rec.created_at
            group["updated_at"] = rec.updated_at

    # ── Build full result with types list (status per type) + activities sublist ──
    full_result = []
    for group_key, group in grouped.items():
        # Assignment-level start/end across all activity rows in this (vendor, site) group
        starts = [a.started_at for a in group["assignments"] if a.started_at]
        ends = [a.completed_at for a in group["assignments"] if a.completed_at]
        group_start = min(starts) if starts else None
        group_end = max(ends) if ends else None

        # Build work_id_to_type_id map for the rollup helpers
        work_id_to_type_id = {}
        for a in group["assignments"]:
            wsa = work_site_activities_map.get(a.work_site_activity_id)
            if wsa:
                work_id_to_type_id[a.work_site_activity_id] = wsa.type_id

        # Site-level rollup status = slowest (min) status across all activities
        site_status_code = calculate_site_status_from_assignments(
            group["assignments"], work_id_to_type_id
        )
        site_status = {
            "code": site_status_code,
            "label": VendorWorkStatus.name(site_status_code),
        }

        types_list = []
        type_id_to_assignments = group.get("types", {})
        work_id_to_type_id = {}
        for tid, assign_list in type_id_to_assignments.items():
            for a in assign_list:
                wsa = work_site_activities_map.get(a.work_site_activity_id)
                if wsa:
                    work_id_to_type_id[a.work_site_activity_id] = wsa.type_id
            type_status_code = calculate_type_status_from_assignments(
                assign_list, tid, work_id_to_type_id
            )
            type_obj = types_map.get(tid)

            # Activities under this type (with per-activity amount + status)
            activities_list = []
            for a in assign_list:
                wsa = work_site_activities_map.get(a.work_site_activity_id)
                if not wsa:
                    continue
                activity_obj = activities_map.get(wsa.activity_id)
                ws = work_sites_map.get(a.work_site_id)
                amount = None
                if ws and ws.purchase_order_id:
                    pt_id = po_type_map.get((ws.purchase_order_id, wsa.type_id))
                    if pt_id is not None:
                        amount = pt_activity_amount.get((pt_id, wsa.activity_id))
                activities_list.append(
                    {
                        "id": activity_obj.id if activity_obj else None,
                        "name": activity_obj.name if activity_obj else None,
                        "amount": amount,
                        "vendor_work_assignment_id": a.id,
                        "work_site_activity_id": a.work_site_activity_id,
                        "status": {
                            "code": a.status,
                            "label": VendorWorkStatus.name(a.status),
                        },
                    }
                )

            types_list.append(
                {
                    "id": tid,
                    "name": type_obj.name if type_obj else "",
                    "status": {
                        "code": type_status_code,
                        "label": VendorWorkStatus.name(type_status_code),
                    },
                    "activities": activities_list,
                }
            )

        record_data = {
            "id": group["ids"][0],
            "vendor": group["vendor"],
            "po": group["po"],
            "project": group["project"],
            "site": group["site"],
            "type": types_list,
            "circle": group["circle"],
            "status": site_status,
            "start": group_start,
            "end": group_end,
            "assigned_by": group["assigned_by"],
            "visit_no": group["visit_no"],
            "created_at": group["created_at"],
            "updated_at": group["updated_at"],
        }
        full_result.append(record_data)

    # ── visit_no numeric filter (post-build) ──
    if visit_no_filter:
        from app.crud.work_done.filter_utils import parse_filter_json
        from app.utils.utils import apply_numeric_filters_to_records

        filter_params = parse_filter_json(visit_no_filter)
        if filter_params:
            full_result = apply_numeric_filters_to_records(
                full_result, "visit_no", filter_params
            )

    # ── Status counts ──
    # Lifecycle buckets (pending → l2_accepted) are SITE-WISE: one count per
    # record (a record = one (vendor, work_site) group), using the rolled-up
    # site_status the UI shows. Earlier these were counted at the raw
    # assignment-row level, which inflated numbers because a single site has
    # multiple type/activity rows.
    #
    # `billed` stays ACTIVITY-WISE — it's a per-bill-line concern, not a site
    # rollup, so we keep the original assignment-level count.
    status_counts = {
        "pending_acceptance": 0,
        "in_progress": 0,
        "ready_to_submit": 0,
        "l1_review": 0,
        "l1_approved": 0,
        "l2_accepted": 0,
        "billed": 0,
    }
    _status_code_to_key = {
        VendorWorkStatus.PENDING_ACCEPTANCE: "pending_acceptance",
        VendorWorkStatus.IN_PROGRESS: "in_progress",
        VendorWorkStatus.READY_TO_SUBMIT: "ready_to_submit",
        VendorWorkStatus.L1_REVIEW: "l1_review",
        VendorWorkStatus.L1_APPROVED: "l1_approved",
        VendorWorkStatus.L2_ACCEPTED: "l2_accepted",
    }
    for (vid, ws_id), group in grouped.items():
        site_code = calculate_site_status_from_assignments(
            group["assignments"],
            {
                a.work_site_activity_id: work_site_activities_map[
                    a.work_site_activity_id
                ].type_id
                for a in group["assignments"]
                if a.work_site_activity_id in work_site_activities_map
            },
        )
        key = _status_code_to_key.get(site_code)
        if key:
            status_counts[key] += 1

    # Billed = activity-wise: count each assignment row that's linked to a
    # vendor bill (cross-DB ref).
    status_counts["billed"] = base_status_query.filter(
        VendorWorkAssignment.vendor_bill_id.isnot(None)
    ).count()

    # Legacy aliases for older callers — now sourced from the site-level
    # status_counts so they agree with the values the UI shows.
    open_count = status_counts["pending_acceptance"]
    in_progress_count = status_counts["in_progress"]
    completed_count = status_counts["l2_accepted"]

    # Distinct (vendor_id, work_site_id) groups — mirrors /work/all total_tasks
    distinct_count = len(grouped)
    total_tasks = distinct_count
    total_count = distinct_count

    total_records = len(full_result)
    total_pages = (total_records + page_size - 1) // page_size if page_size else 1

    if is_all:
        paginated_result = full_result
        page = 1
        page_size = len(full_result)
        total_pages = 1
    else:
        page_start = (page - 1) * page_size
        page_end = page_start + page_size
        paginated_result = full_result[page_start:page_end]

    return SuccessResponse(
        code=200,
        message="Vendor work assignments fetched successfully",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": total_records,
            "total_pages": total_pages,
            "total_tasks": total_tasks,
            "open": open_count,
            "in_progress": in_progress_count,
            "completed": completed_count,
            "status_counts": status_counts,
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "records": paginated_result,
            "status_map": status_map,
        },
        success=True,
    )
