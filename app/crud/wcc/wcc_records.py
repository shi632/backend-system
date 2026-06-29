"""
WCC Records API - Fetch Work Completion Certificate records
"""
from collections import defaultdict
from typing import Dict, List

from sqlalchemy import and_, cast, Date
from sqlalchemy.orm import Session

from app.crud.wcc.builders import build_po_info, build_wcc_record
from app.crud.wcc.constants import WCCStatus
from app.crud.wcc.data_fetchers import fetch_po_data, fetch_sites_data
from app.crud.wcc.filter_utils import apply_all_numeric_filters, apply_view_type_filter
from app.crud.work_done.constants import WorkDoneStatus
from app.models.model import (
    Activity,
    AssignWork,
    Employee,
    POType,
    POTypeActivity,
    Type,
    WCCSubmission,
    WorkDoneSubmission,
    WorkSite,
    WorkSiteActivity,
)
from app.schemas.wcc import (
    ActivityDetail,
    AssignedByInfo,
    AssigneeDetail,
    ClaimsInfo,
    StatusLabel,
    TypeDetail,
    WCCFilters,
    WCCRecord,
    WCCRecordsData,
    WorkDoneStatusInfo,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, parse_date_string, get_date_range_from_filter


# Column definitions matching the expected response
AVAILABLE_COLUMNS = [
    "date",
    "site_id",
    "sign_completion_date",
    "work_done",
    "wcc_bundle_id",
    "wcc_submit_date",
    "wcc_recieve_date",
    "wcc_status",
    "wcc_no",
    "wcc_recieving_amt",
    "remarks",
    "invoice_no",
]
DEFAULT_COLUMNS = AVAILABLE_COLUMNS


def get_wcc_records(
    *,
    attendance_db: Session,
    projects_db: Session,
    employees_db: Session,
    po_id: int,
    filters: WCCFilters,
) -> SuccessResponse | ErrorResponse:
    """
    Fetch WCC records for a specific purchase order.
    
    Args:
        attendance_db: Attendance database session
        projects_db: Projects database session
        employees_db: Employees database session
        po_id: Purchase order ID
        filters: Filter parameters (pagination, dates, status, etc.)
        
    Returns:
        SuccessResponse with paginated WCC records
    """
    
    # Extract filter values
    page = filters.page
    page_size = filters.page_size
    is_all = filters.is_all or False
    from_date_str = filters.from_date
    to_date_str = filters.to_date
    date_filter_str = filters.date
    date_filter = filters.date_filter
    site_id = filters.site_id
    wcc_no = filters.wcc_no
    sign_completion_date_str = filters.sign_completion_date
    wcc_submit_date_str = filters.wcc_submit_date
    wcc_recieve_date_str = filters.wcc_recieve_date
    wcc_status_filter = filters.wcc_status
    columns_param = filters.columns
    
    # Extract view type filter
    view_type = filters.view_type or "all"
    
    # Extract numeric filter parameters
    work_done_filter = filters.work_done_filter
    wcc_recieving_amt_filter = filters.wcc_recieving_amt_filter
    
    # Parse and validate date filters
    from_date = None
    to_date = None
    
    # Use date_filter to calculate date range if from_date and to_date are not provided
    if not from_date_str and not to_date_str and date_filter:
        from_date, to_date = get_date_range_from_filter(date_filter)
        if from_date is None or to_date is None:
            return ErrorResponse(
                code=400,
                message=f"Invalid date_filter value: '{date_filter}'. Supported values: 'today', 'last_7_days', 'this_month', 'previous_month', 'previous_quarter', 'previous_year'",
                success=False,
            )
    
    if date_filter_str:
        parsed_date = parse_date_string(date_filter_str, "date")
        if isinstance(parsed_date, ErrorResponse):
            return parsed_date
        from_date = parsed_date
        to_date = parsed_date
    
    if from_date_str:
        parsed_date = parse_date_string(from_date_str, "from_date")
        if isinstance(parsed_date, ErrorResponse):
            return parsed_date
        from_date = parsed_date
    
    if to_date_str:
        parsed_date = parse_date_string(to_date_str, "to_date")
        if isinstance(parsed_date, ErrorResponse):
            return parsed_date
        to_date = parsed_date
    
    # Validate date range
    if from_date and to_date and from_date > to_date:
        return ErrorResponse(
            code=400,
            message="from_date cannot be after to_date",
            success=False,
        )
    
    # --- Fetch PO data ---
    po_data = fetch_po_data(projects_db=projects_db, po_id=po_id)
    po = po_data['po']
    project = po_data['project']
    circle = po_data['circle']
    client = po_data['client']
    
    if not po:
        return ErrorResponse(
            code=404,
            message=f"Purchase order with ID {po_id} not found",
            success=False,
        )
    
    # --- Base query: Work assignments ready for WCC submission ---
    # Query from AssignWork to find all assignments where WCC is ready for submission or beyond
    # Left join to WCCSubmission to get submission details if they exist
    # Only show records that are ready for WCC (not just work done)
    base_query = (
        attendance_db.query(AssignWork, WCCSubmission)
        .outerjoin(WCCSubmission, AssignWork.wcc_current_id == WCCSubmission.id)
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .filter(
            WorkSite.purchase_order_id == po_id,
            AssignWork.wcc_status >= WCCStatus.READY_FOR_SUBMISSION  # Only show ready/submitted/accepted etc.
        )
    )
    
    # --- Apply filters ---
    
    # WCC Status filter (if explicitly provided)
    if wcc_status_filter:
        if "," in str(wcc_status_filter):
            status_values = [v.strip() for v in str(wcc_status_filter).split(",") if v.strip()]
            status_codes = []
            for v in status_values:
                try:
                    status_codes.append(int(v))
                except ValueError:
                    pass
            if status_codes:
                base_query = base_query.filter(AssignWork.wcc_status.in_(status_codes))
        else:
            try:
                status_code = int(wcc_status_filter)
                base_query = base_query.filter(AssignWork.wcc_status == status_code)
            except ValueError:
                pass
    
    # Date filters on wcc_submit_date from WCCSubmission (submission date, not completion date)
    if from_date and to_date:
        base_query = base_query.filter(
            and_(
                cast(WCCSubmission.wcc_submit_date, Date) >= from_date,
                cast(WCCSubmission.wcc_submit_date, Date) <= to_date,
            )
        )
    elif from_date:
        base_query = base_query.filter(cast(WCCSubmission.wcc_submit_date, Date) >= from_date)
    elif to_date:
        base_query = base_query.filter(cast(WCCSubmission.wcc_submit_date, Date) <= to_date)
    
    # Site ID filter - filter by WorkSite.site_id (external site ID)
    if site_id:
        base_query = csv_filter(base_query, WorkSite.site_id, site_id, func_lower=False)
    
    # WCC Number filter
    if wcc_no:
        base_query = csv_filter(base_query, WCCSubmission.wcc_no, wcc_no, func_lower=False)
    
    # Sign completion date filter
    if sign_completion_date_str:
        parsed_date = parse_date_string(sign_completion_date_str, "sign_completion_date")
        if isinstance(parsed_date, ErrorResponse):
            return parsed_date
        base_query = base_query.filter(cast(WCCSubmission.wcc_sign_completion_dt, Date) == parsed_date)
    
    # WCC submit date filter (specific date)
    if wcc_submit_date_str:
        parsed_date = parse_date_string(wcc_submit_date_str, "wcc_submit_date")
        if isinstance(parsed_date, ErrorResponse):
            return parsed_date
        base_query = base_query.filter(cast(WCCSubmission.wcc_submit_date, Date) == parsed_date)
    
    # WCC receive date filter
    if wcc_recieve_date_str:
        parsed_date = parse_date_string(wcc_recieve_date_str, "wcc_recieve_date")
        if isinstance(parsed_date, ErrorResponse):
            return parsed_date
        base_query = base_query.filter(cast(WCCSubmission.wcc_recieve_date, Date) == parsed_date)
    
    # Order by: WCCSubmission submit date (when submitted to system) if exists, otherwise by AssignWork created_at
    base_query = base_query.order_by(
        WCCSubmission.wcc_submit_date.desc().nullslast(),
        AssignWork.created_at.desc()
    )
    
    # Get all matching records (AssignWork, WCCSubmission) tuples
    query_results = base_query.all()
    
    if not query_results:
        # Return empty response with PO info
        # Prepare available WCC statuses for frontend
        wcc_status_bucket = [
            StatusLabel(code=WCCStatus.NOT_READY, label="NOT_READY"),
            StatusLabel(code=WCCStatus.READY_FOR_SUBMISSION, label="READY_FOR_SUBMISSION"),
            StatusLabel(code=WCCStatus.SUBMITTED, label="SUBMITTED"),
            StatusLabel(code=WCCStatus.ACCEPTED, label="ACCEPTED"),
            StatusLabel(code=WCCStatus.REJECTED, label="REJECTED"),
            StatusLabel(code=WCCStatus.REJECTED_WITH_AMENDMENT, label="REJECTED_WITH_AMENDMENT"),
        ]
        
        response_data = WCCRecordsData(
            page=page,
            page_size=page_size,
            total_count=0,
            total_records=0,
            total_pages=0,
            columns=AVAILABLE_COLUMNS,
            total_columns=len(AVAILABLE_COLUMNS),
            default_columns=DEFAULT_COLUMNS,
            wcc_status_bucket=wcc_status_bucket,
            po=build_po_info(po, project, circle, client),
            records=[],
        )
        
        return SuccessResponse(
            code=200,
            message="WCC records fetched successfully",
            data=response_data.model_dump(),
            success=True,
        )
    
    # Extract work assignments and build maps
    work_assignments = []
    wcc_submissions_map = {}
    
    for assign_work, wcc_submission in query_results:
        work_assignments.append(assign_work)
        if wcc_submission:
            wcc_submissions_map[assign_work.id] = wcc_submission
    
    # --- Fetch related data ---
    
    # Get all work assignment IDs
    work_assignment_ids = [wa.id for wa in work_assignments]
    work_assignments_map = {wa.id: wa for wa in work_assignments}
    
    # Get all work site IDs from assignments
    work_site_ids = list(set(wa.work_site_id for wa in work_assignments))
    
    # Fetch work sites
    work_sites = (
        attendance_db.query(WorkSite)
        .filter(WorkSite.id.in_(work_site_ids))
        .all()
    )
    work_sites_map = {ws.id: ws for ws in work_sites}
    
    # Get all site IDs (external Site table)
    site_ids_set = set(ws.site_id for ws in work_sites if ws.site_id)
    
    # Fetch sites data
    sites_map = fetch_sites_data(projects_db=projects_db, site_ids=site_ids_set)
    
    # --- Fetch work done submissions and build detailed assignee structure ---
    # Get submitted work done submissions (no need to check status since base query already filters by wcc_status >= READY_FOR_SUBMISSION)
    work_done_submissions = (
        attendance_db.query(WorkDoneSubmission)
        .filter(
            WorkDoneSubmission.work_site_id.in_(work_site_ids),
            WorkDoneSubmission.status == WorkDoneStatus.SUBMITTED
        )
        .all()
    )
    
    # Fetch related data for building assignees
    assignment_ids = list(set(sub.work_assignment_id for sub in work_done_submissions))
    assignments = (
        attendance_db.query(AssignWork)
        .filter(AssignWork.id.in_(assignment_ids))
        .all()
    )
    assignments_map = {a.id: a for a in assignments}
    
    work_ids = list(set(a.work_id for a in assignments))
    work_site_activities = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )
    wsa_map = {wsa.id: wsa for wsa in work_site_activities}
    
    type_ids = list(set(wsa.type_id for wsa in work_site_activities))
    types = (
        projects_db.query(Type)
        .filter(Type.id.in_(type_ids))
        .all()
    )
    types_map = {t.id: t for t in types}
    
    activity_ids = list(set(wsa.activity_id for wsa in work_site_activities))
    activities = (
        projects_db.query(Activity)
        .filter(Activity.id.in_(activity_ids))
        .all()
    )
    activities_map = {a.id: a for a in activities}
    
    # Fetch POType and POTypeActivity for amounts
    po_ids = list(set(ws.purchase_order_id for ws in work_sites))
    po_types = (
        projects_db.query(POType)
        .filter(POType.purchase_order_id.in_(po_ids))
        .all()
    )
    po_type_map = {(pt.purchase_order_id, pt.type_id): pt for pt in po_types}
    
    po_type_ids = [pt.id for pt in po_types]
    if po_type_ids:
        po_type_activities = (
            projects_db.query(POTypeActivity)
            .filter(POTypeActivity.po_type_id.in_(po_type_ids))
            .all()
        )
        po_type_activity_map = {(pta.po_type_id, pta.activity_id): pta for pta in po_type_activities}
    else:
        po_type_activity_map = {}
    
    # Group submissions by work_site_id and employee
    work_site_employee_submissions_map: Dict[int, Dict[int, List[WorkDoneSubmission]]] = defaultdict(lambda: defaultdict(list))
    employee_ids_set = set()
    
    for sub in work_done_submissions:
        work_site_employee_submissions_map[sub.work_site_id][sub.submitted_by].append(sub)
        employee_ids_set.add(sub.submitted_by)
    
    # Fetch employee details
    employees = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(employee_ids_set))
        .all()
    )
    employees_map = {emp.employee_id: emp for emp in employees}
    
    # Build assignees map per work_site_id
    work_site_assignees_map = {}
    for work_site_id, employee_submissions in work_site_employee_submissions_map.items():
        work_site = work_sites_map.get(work_site_id)
        if not work_site:
            continue
        
        assignees = []
        for emp_id, submissions in employee_submissions.items():
            employee = employees_map.get(emp_id)
            if not employee:
                continue
            
            # Get earliest submission date
            start_dates = [sub.submitted_at for sub in submissions if sub.submitted_at]
            earliest_date = min(start_dates).date() if start_dates else None
            
            # Group submissions by type and activity
            type_activity_map: Dict[int, Dict[int, WorkDoneSubmission]] = defaultdict(dict)
            for sub in submissions:
                assignment = assignments_map.get(sub.work_assignment_id)
                if not assignment:
                    continue
                wsa = wsa_map.get(assignment.work_id)
                if not wsa:
                    continue
                type_activity_map[wsa.type_id][wsa.activity_id] = sub
            
            # Build types list
            types_list = []
            assignee_total = 0.0
            
            for type_id, activity_subs in type_activity_map.items():
                type_obj = types_map.get(type_id)
                if not type_obj:
                    continue
                
                activities_list = []
                for activity_id, sub in activity_subs.items():
                    activity = activities_map.get(activity_id)
                    if not activity:
                        continue
                    
                    assignment = assignments_map.get(sub.work_assignment_id)
                    
                    # Get amount
                    amount = None
                    po_type = po_type_map.get((work_site.purchase_order_id, type_id))
                    if po_type:
                        pta = po_type_activity_map.get((po_type.id, activity_id))
                        if pta:
                            amount = pta.amount
                            if amount:
                                assignee_total += amount
                    
                    # Build activity detail (all submissions here are SUBMITTED since we filter by that status)
                    activities_list.append(ActivityDetail(
                        id=activity.id,
                        work_assignment_id=assignment.id if assignment else None,
                        name=activity.name,
                        status=None,
                        work_done=WorkDoneStatusInfo(
                            amount=amount,
                            status=StatusLabel(code=WorkDoneStatus.SUBMITTED, label="SUBMITTED")
                        )
                    ))
                
                if activities_list:
                    types_list.append(TypeDetail(
                        id=type_obj.id,
                        name=type_obj.name,
                        activities=activities_list
                    ))
            
            # Get assigned_by from first assignment
            first_sub = submissions[0]
            first_assignment = assignments_map.get(first_sub.work_assignment_id)
            assigned_by_data = None
            if first_assignment and first_assignment.assigned_by:
                assigned_by_emp = employees_map.get(first_assignment.assigned_by)
                if assigned_by_emp:
                    assigned_by_data = AssignedByInfo(
                        id=assigned_by_emp.employee_id,
                        name=f"{assigned_by_emp.first_name} {assigned_by_emp.last_name or ''}".strip()
                    )
            
            assignees.append(AssigneeDetail(
                id=employee.employee_id,
                name=f"{employee.first_name} {employee.last_name or ''}".strip(),
                start_date=earliest_date.isoformat() if earliest_date else None,
                type=types_list,
                vendor=None,
                claims=ClaimsInfo(id=None, claimed_amount=None, disbursed_amount=None),
                total_salary_cost=0.0,
                transport=None,
                material=None,
                misc=0.0,
                total_cost=assignee_total,
                net_value=assignee_total,
                assigned_by=assigned_by_data,
            ))
        
        work_site_assignees_map[work_site_id] = assignees
    
    # --- Build records grouped by work_site ---
    
    records: List[WCCRecord] = []
    
    # Group work assignments by work_site_id
    work_site_assignments_map = defaultdict(list)
    for wa in work_assignments:
        work_site_assignments_map[wa.work_site_id].append(wa)
    
    # Create one WCCRecord per work_site
    for work_site_id, site_assignments in work_site_assignments_map.items():
        work_site = work_sites_map.get(work_site_id)
        if not work_site:
            continue
        
        site = sites_map.get(work_site.site_id)
        assignees = work_site_assignees_map.get(work_site_id, [])
        
        # Aggregate data across all assignments for this site
        # Use the most progressed WCC status and latest WCC submission
        max_wcc_status = 0
        latest_wcc_submission = None
        total_work_done_from_wcc = 0.0
        
        for assignment in site_assignments:
            if assignment.wcc_status is not None and assignment.wcc_status > max_wcc_status:
                max_wcc_status = assignment.wcc_status
            
            wcc_sub = wcc_submissions_map.get(assignment.id)
            if wcc_sub:
                # Use the most recent submission based on created_at
                if latest_wcc_submission is None:
                    latest_wcc_submission = wcc_sub
                elif wcc_sub.created_at and latest_wcc_submission.created_at:
                    if wcc_sub.created_at > latest_wcc_submission.created_at:
                        latest_wcc_submission = wcc_sub
                
                if wcc_sub.work_done:
                    total_work_done_from_wcc += wcc_sub.work_done
        
        # Calculate total work done from assignees' submitted work
        # This gives us the actual work done amount even if WCC not submitted yet
        total_work_done_from_assignees = sum(assignee.total_cost for assignee in assignees)
        
        # Prefer WCC submission work_done if available, otherwise use assignees' total
        total_work_done = total_work_done_from_wcc if total_work_done_from_wcc > 0 else total_work_done_from_assignees
        
        # Use the first assignment for creating the record (as representative)
        representative_assignment = site_assignments[0]
        
        record = build_wcc_record(
            work_assignment=representative_assignment,
            wcc_submission=latest_wcc_submission,
            site=site,
            work_site=work_site,
            assignees=assignees,
            wcc_status_override=max_wcc_status,
            work_done_total=total_work_done,
        )
        
        records.append(record)
    
    # --- Apply view type filter ---
    records = apply_view_type_filter(records, view_type)
    
    # --- Apply all numeric filters ---
    records = apply_all_numeric_filters(
        records=records,
        filters={
            "work_done_filter": work_done_filter,
            "wcc_recieving_amt_filter": wcc_recieving_amt_filter,
        }
    )
    
    # --- Pagination ---
    
    total_count = len(records)
    total_pages = (total_count + page_size - 1) // page_size if page_size else 1
    
    if is_all:
        paginated_records = records
        page = 1
        page_size = len(records)
        total_pages = 1
    else:
        start = (page - 1) * page_size
        end = start + page_size
        paginated_records = records[start:end]
    
    # Calculate actual records returned in current page
    total_records = len(paginated_records)
    
    # --- Build and return response using schema ---
    # Prepare available WCC statuses for frontend
    wcc_status_bucket = [
        StatusLabel(code=WCCStatus.NOT_READY, label="NOT_READY"),
        StatusLabel(code=WCCStatus.READY_FOR_SUBMISSION, label="READY_FOR_SUBMISSION"),
        StatusLabel(code=WCCStatus.SUBMITTED, label="SUBMITTED"),
        StatusLabel(code=WCCStatus.ACCEPTED, label="ACCEPTED"),
        StatusLabel(code=WCCStatus.REJECTED, label="REJECTED"),
        StatusLabel(code=WCCStatus.REJECTED_WITH_AMENDMENT, label="REJECTED_WITH_AMENDMENT"),
    ]
    
    response_data = WCCRecordsData(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_records,
        total_pages=total_pages,
        columns=AVAILABLE_COLUMNS,
        total_columns=len(AVAILABLE_COLUMNS),
        default_columns=DEFAULT_COLUMNS,
        wcc_status_bucket=wcc_status_bucket,
        po=build_po_info(po, project, circle, client),
        records=paginated_records,
    )
    
    return SuccessResponse(
        code=200,
        message="WCC records fetched successfully",
        data=response_data.model_dump(),
        success=True,
    )
