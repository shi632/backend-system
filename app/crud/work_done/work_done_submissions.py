"""
Work Done Submissions - Fetch submitted work done records for OPS approval
"""

from collections import defaultdict
from datetime import date, datetime
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import and_, cast, Date, func, or_
from sqlalchemy.orm import Session

from app.crud.work_done.constants import WorkDoneStatus
from app.crud.work_done.data_fetchers import (
    fetch_reference_data,
    fetch_employees_data,
    fetch_work_site_activities,
    fetch_assignments,
    fetch_claims_disbursement_data,
)
from app.crud.work_done.builders import (
    build_assignee_list_for_site,
    build_empty_work_done_response,
    build_unassigned_list_for_site,
    build_work_done_record_from_site,
    calculate_site_date_ranges,
    calculate_visit_numbers,
    fetch_assignee_start_dates_bulk,
    get_po_type_activity_amount,
)
from app.crud.work_done.filter_utils import (
    apply_view_type_filter,
    apply_all_numeric_filters,
    apply_role_based_access,
    apply_work_site_date_range_filter,
)
from app.crud.work_done.calculations import (
    calculate_total_work_done_this_month,
    calculate_work_done_today,
    fetch_submitted_work_done_for_month,
    fetch_submitted_work_done_for_today,
    fetch_completed_assignments_work_done_for_month,
    fetch_completed_assignments_work_done_for_today,
)
from app.crud.work_done.cost_fetchers import (
    aggregate_salary_cost_per_site,
    fetch_inventory_cost_per_site,
    fetch_salary_cost_per_employee_site,
    fetch_vendor_service_cost_per_site,
    fetch_vendor_transport_cost_per_site,
)
from app.crud.work.helpers import (
    calculate_site_status_from_assignments,
    get_status_name,
    STATUSES as WORK_STATUSES,
)
from app.models.model import (
    AssignWork,
    WorkSite,
    WorkSiteActivity,
    WorkDoneSubmission,
)
from app.schemas.work_done import (
    WorkDoneSubmissionRecordsFilters,
    WorkDoneSubmissionRecordsData,
    WorkDoneSubmissionRecord,
    StatusLabel,
    WorkDoneBreakdown,
    TotalCostBreakdown,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, parse_date_string, get_date_range_from_filter


# Column definitions matching the expected response
AVAILABLE_COLUMNS = [
    "start_date",
    "end_date",
    "site_id",
    "circle",
    "pm",
    "project",
    "visit_number",
    "po_number",
    "status",
    "work_done",
    "vendor",
    "claims",
    "salary",
    "transport",
    "material",
    "misc",
    "total_cost",
    "delta",
]
DEFAULT_COLUMNS = AVAILABLE_COLUMNS


def calculate_submission_status(activity_statuses: List[int]) -> int:
    """
    Calculate the work done submission status based on activity statuses.
    
    Rules:
    - If all activities are IN_DRAFT → status is IN_DRAFT
    - If all activities are SUBMITTED → status is SUBMITTED
    - If some activities are in draft and some are completed/submitted → status is IN_DRAFT
    
    Args:
        activity_statuses: List of wd_status values from activities
        
    Returns:
        int: The calculated submission status (WorkDoneStatus constant)
    """
    if not activity_statuses:
        return WorkDoneStatus.NOT_ADDED
    
    unique_statuses = set(activity_statuses)
    
    # If all activities have the same status, return that status
    if len(unique_statuses) == 1:
        return activity_statuses[0]
    
    # If there are mixed statuses, check if IN_DRAFT is among them
    # If IN_DRAFT exists in the mix, the overall status should be IN_DRAFT
    if WorkDoneStatus.IN_DRAFT in unique_statuses:
        return WorkDoneStatus.IN_DRAFT
    
    # If no IN_DRAFT but mixed statuses (e.g., SUBMITTED and REVERTED),
    # default to IN_DRAFT as it needs attention
    return WorkDoneStatus.IN_DRAFT


def get_work_done_submissions(
    *,
    attendance_db: Session,
    employees_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
    filters: WorkDoneSubmissionRecordsFilters,
    user_id: int,
    user_role: str,
) -> SuccessResponse | ErrorResponse:
    """
    Fetch work done submissions ready for OPS approval.
    Shows sites with submitted work done (wd_status = SUBMITTED or IN_DRAFT).
    
    Args:
        attendance_db: Attendance database session
        employees_db: Employees database session  
        projects_db: Projects database session
        reimbursement_db: Reimbursement database session
        salary_db: Salary database session (encrypted EmployeeSalary lives here)
        filters: Filter parameters (same as work_done_records)
        user_id: Current user's employee ID
        user_role: Current user's role (for access control)
        
    Returns:
        SuccessResponse with paginated work done submission records
    """
    
    # Extract filter values
    page = filters.page
    page_size = filters.page_size
    is_all = filters.is_all or False
    is_export = filters.is_export or False
    from_date_str = filters.from_date
    to_date_str = filters.to_date
    date_filter_str = filters.date
    date_filter = filters.date_filter
    start_date_str = filters.start_date
    end_date_str = filters.end_date
    employee_id = filters.employee_id
    assigned_by = filters.assigned_by
    project_id = filters.project_id
    site_id = filters.site_id
    circle_id = filters.circle_id
    po_id = filters.po_id
    visit_no_filter = filters.visit_no  # Now uses numeric filter (JSON format)
    status_filter = filters.status
    columns_param = filters.columns
    
    # Extract view type filter
    view_type = filters.view_type or "all"
    
    # Extract numeric filter parameters
    work_done_filter = filters.work_done_filter
    salary_filter = filters.salary_filter
    total_cost_filter = filters.total_cost_filter
    transport_filter = filters.transport_filter
    material_filter = filters.material_filter
    misc_filter = filters.misc_filter
    claims_filter = filters.claims_filter
    net_value_filter = filters.net_value_filter
    
    # Parse and validate date filters
    from_date = None
    to_date = None
    start_date = None
    end_date = None
    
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
    
    if start_date_str:
        parsed_date = parse_date_string(start_date_str, "start_date")
        if isinstance(parsed_date, ErrorResponse):
            return parsed_date
        start_date = parsed_date
    
    if end_date_str:
        parsed_date = parse_date_string(end_date_str, "end_date")
        if isinstance(parsed_date, ErrorResponse):
            return parsed_date
        end_date = parsed_date
    
    # Validate date range
    if from_date and to_date and from_date > to_date:
        return ErrorResponse(
            code=400,
            message="from_date cannot be after to_date",
            success=False,
        )
    
    if start_date and end_date and start_date > end_date:
        return ErrorResponse(
            code=400,
            message="start_date cannot be after end_date",
            success=False,
        )
    
    # --- Base query: WorkSite with submitted work done ---
    # Filter for sites where work done has been submitted (wd_status = IN_DRAFT or SUBMITTED)
    
    # Sites with submitted work done
    sites_with_submissions = (
        attendance_db.query(AssignWork.work_site_id)
        .filter(AssignWork.wd_status.in_([WorkDoneStatus.IN_DRAFT, WorkDoneStatus.SUBMITTED]))
        .distinct()
    )
    
    base_query = (
        attendance_db.query(WorkSite)
        .join(AssignWork, AssignWork.work_site_id == WorkSite.id)
        .join(WorkSiteActivity, WorkSiteActivity.id == AssignWork.work_id)
        .join(WorkDoneSubmission, WorkDoneSubmission.work_assignment_id == AssignWork.id)
        .filter(WorkSite.id.in_(sites_with_submissions))
        .distinct(WorkSite.id)
    )
    
    # --- Apply filters ---
    
    # Date filters on WorkDoneSubmission.submitted_at (for submission records)
    if from_date and to_date:
        base_query = base_query.filter(
            and_(
                cast(WorkDoneSubmission.submitted_at, Date) >= from_date,
                cast(WorkDoneSubmission.submitted_at, Date) <= to_date,
            )
        )
    
    # Work site start and end date filters based on work progress date ranges
    base_query = apply_work_site_date_range_filter(
        query=base_query,
        attendance_db=attendance_db,
        start_date=start_date,
        end_date=end_date
    )
    
    # Employee filter
    base_query = csv_filter(base_query, AssignWork.employee_id, employee_id, func_lower=False)
    
    # Assigned by filter
    base_query = csv_filter(base_query, AssignWork.assigned_by, assigned_by, func_lower=False)
    
    # Project/Site ID filters (from WorkSite)
    base_query = csv_filter(base_query, WorkSite.project_id, project_id, func_lower=False)
    base_query = csv_filter(base_query, WorkSite.site_id, site_id, func_lower=False)
    
    # Circle ID filter (from WorkSite)
    base_query = csv_filter(base_query, WorkSite.circle_id, circle_id, func_lower=False)
    
    # Purchase Order ID filter (from WorkSite)
    base_query = csv_filter(base_query, WorkSite.purchase_order_id, po_id, func_lower=False)
    
    # Visit number filter - moved to numeric filters (applied after records are built)
    # This allows for gt, lt, gte, lte, eq, between operators
    
    # Status filter (wd_status)
    if status_filter:
        if "," in str(status_filter):
            status_values = [v.strip() for v in str(status_filter).split(",") if v.strip()]
            status_codes = []
            for v in status_values:
                try:
                    status_codes.append(int(v))
                except ValueError:
                    pass
            if status_codes:
                base_query = base_query.filter(AssignWork.wd_status.in_(status_codes))
        else:
            try:
                status_code = int(status_filter)
                base_query = base_query.filter(AssignWork.wd_status == status_code)
            except ValueError:
                pass
    
    # --- Role-based access control ---
    result = apply_role_based_access(
        query=base_query,
        user_role=user_role,
        user_id=user_id,
        employees_db=employees_db,
        page=page,
        page_size=page_size
    )
    
    if isinstance(result, ErrorResponse) or isinstance(result, SuccessResponse):
        return result
    
    base_query = result
    
    # Order by WorkSite.id first (required for DISTINCT ON), then by submitted_at
    base_query = base_query.order_by(WorkSite.id, WorkDoneSubmission.submitted_at.desc())
    
    # Get all matching work sites
    work_sites_list = base_query.all()
    
    # Sort by submitted_at desc after fetching to get desired order (most recent submissions first)
    # Note: Since we joined WorkDoneSubmission, we'll need to extract submitted_at differently
    # For now, keeping the WorkSite.created_at as fallback, but ideally should sort by submission date
    work_sites_list.sort(key=lambda ws: ws.created_at if ws.created_at else datetime.min, reverse=True)
    work_site_ids = [ws.id for ws in work_sites_list]
    
    if not work_site_ids:
        return build_empty_work_done_response(page, page_size)
    
    # --- Batch fetch all related data ---
    
    # Fetch work site activities and create mappings
    wsa_data = fetch_work_site_activities(
        attendance_db=attendance_db,
        work_site_ids=work_site_ids
    )
    work_site_activities = wsa_data['work_site_activities']
    wsa_map = wsa_data['wsa_map']
    site_to_wsas = wsa_data['site_to_wsas']
    work_id_to_type_id = wsa_data['work_id_to_type_id']
    work_site_activity_ids = [wsa.id for wsa in work_site_activities]
    
    # Fetch assignments (only those with submitted work done)
    assignments_data = fetch_assignments(
        attendance_db=attendance_db,
        work_site_ids=work_site_ids,
        work_site_activity_ids=work_site_activity_ids,
        from_date=from_date,
        to_date=to_date
    )
    assignments = assignments_data['assignments']
    site_employee_assignments = assignments_data['site_employee_assignments']
    assigned_wsa_ids = assignments_data['assigned_wsa_ids']
    employee_ids = assignments_data['employee_ids']
    assigned_by_ids = assignments_data['assigned_by_ids']
    
    # Restrict to assignments that are actually submitted to work-done
    # (IN_DRAFT or SUBMITTED). Sites are already filtered to those that have
    # at least one such assignment, but per-site fetch returns ALL assignments
    # at the site — including NOT_ADDED ones — which leaks unrelated work.
    submission_wd_statuses = {WorkDoneStatus.IN_DRAFT, WorkDoneStatus.SUBMITTED}
    assignments = [a for a in assignments if a.wd_status in submission_wd_statuses]
    
    # Rebuild groupings from the filtered list
    from collections import defaultdict as _defaultdict
    site_employee_assignments = _defaultdict(list)
    assigned_wsa_ids = set()
    employee_ids = set()
    assigned_by_ids = set()
    for assignment in assignments:
        site_employee_assignments[(assignment.work_site_id, assignment.employee_id)].append(assignment)
        assigned_wsa_ids.add(assignment.work_id)
        employee_ids.add(assignment.employee_id)
        if assignment.assigned_by:
            assigned_by_ids.add(assignment.assigned_by)
    
    # Don't filter assignments further - the per-activity wd_status label in
    # the response indicates whether each assignment is IN_DRAFT or SUBMITTED.
    
    # --- Fetch reference data ---
    
    # Fetch Types and Activities
    type_ids = set(wsa.type_id for wsa in work_site_activities)
    activity_ids = set(wsa.activity_id for wsa in work_site_activities)
    
    # Extract IDs from work_sites_list for reference data fetching
    project_ids = set(ws.project_id for ws in work_sites_list)
    site_ids_set = set(ws.site_id for ws in work_sites_list)
    circle_ids = set(ws.circle_id for ws in work_sites_list)
    po_ids = set(ws.purchase_order_id for ws in work_sites_list if ws.purchase_order_id)
    
    # Fetch all reference data using reusable function
    reference_data = fetch_reference_data(
        projects_db=projects_db,
        type_ids=type_ids,
        activity_ids=activity_ids,
        project_ids=project_ids,
        site_ids=site_ids_set,
        circle_ids=circle_ids,
        po_ids=po_ids,
    )
    
    # Unpack reference data
    types_map = reference_data['types_map']
    activities_map = reference_data['activities_map']
    projects_map = reference_data['projects_map']
    sites_map = reference_data['sites_map']
    circles_map = reference_data['circles_map']
    pos_map = reference_data['pos_map']
    po_type_map = reference_data['po_type_map']
    po_type_activity_map = reference_data['po_type_activity_map']
    
    # Fetch all employee data using reusable function
    all_employee_ids = employee_ids | assigned_by_ids
    
    employee_data = fetch_employees_data(
        employees_db=employees_db,
        employee_ids=all_employee_ids,
        fetch_managers=True
    )
    
    # Unpack employee data
    employee_map = employee_data['employee_map']
    employee_to_manager = employee_data['employee_to_manager']
    manager_map = employee_data['manager_map']
    
    # --- Fetch claims disbursement data ---
    claims_data = fetch_claims_disbursement_data(
        reimbursement_db=reimbursement_db,
        attendance_db=attendance_db,
        work_site_ids=work_site_ids
    )
    work_site_claims_map = claims_data['work_site_claims_map']
    employee_site_claims_map = claims_data['employee_site_claims_map']
    
    # --- Calculate visit numbers for all work sites ---
    visit_numbers = calculate_visit_numbers(
        attendance_db=attendance_db,
        work_site_ids=work_site_ids
    )
    
    # --- Calculate date ranges for all work sites in bulk ---
    site_date_ranges = calculate_site_date_ranges(
        attendance_db=attendance_db,
        work_site_ids=work_site_ids
    )

    # --- Bulk-fetch assignee start dates (eliminates per-(site, employee)
    #     N+1 against WorkProgress inside the records loop). ---
    assignee_start_date_map = fetch_assignee_start_dates_bulk(
        attendance_db=attendance_db,
        work_site_ids=work_site_ids,
    )

    # --- Fetch per-bucket cost data (salary / material / vendor / transport) ---
    # Same single-responsibility fetchers used by the records endpoint, so a
    # submission's totals match what the field engineer saw before submitting.
    employee_site_salary_map = fetch_salary_cost_per_employee_site(
        attendance_db=attendance_db,
        salary_db=salary_db,
        work_site_ids=work_site_ids,
        employee_ids=employee_ids,
    )
    site_salary_map = aggregate_salary_cost_per_site(employee_site_salary_map)

    site_material_map, employee_site_material_map = fetch_inventory_cost_per_site(
        projects_db=projects_db,
        attendance_db=attendance_db,
        work_site_ids=work_site_ids,
    )

    site_vendor_map = fetch_vendor_service_cost_per_site(
        reimbursement_db=reimbursement_db,
        attendance_db=attendance_db,
        work_site_ids=work_site_ids,
    )

    site_transport_map = fetch_vendor_transport_cost_per_site(
        reimbursement_db=reimbursement_db,
        attendance_db=attendance_db,
        work_site_ids=work_site_ids,
        site_date_ranges=site_date_ranges,
    )
    
    # --- Build nested structure for each work site ---
    
    # Pre-index assignments by work_site_id once, instead of rescanning the
    # full ``site_employee_assignments`` dict twice per record (O(records *
    # pairs)).
    site_to_emp_assignments: Dict[int, List[Tuple[int, List[AssignWork]]]] = defaultdict(list)
    for (s_id, e_id), assigns in site_employee_assignments.items():
        site_to_emp_assignments[s_id].append((e_id, assigns))

    records = []
    
    for work_site in work_sites_list:
        ws_id = work_site.id
        
        # Get reference objects
        project = projects_map.get(work_site.project_id)
        site = sites_map.get(work_site.site_id)
        circle = circles_map.get(work_site.circle_id)
        po = pos_map.get(work_site.purchase_order_id)
        
        # Get PM (reporting manager of first employee assigned to this site)
        pm = None
        site_assignments = site_to_emp_assignments.get(ws_id, [])
        if site_assignments:
            first_emp_id = site_assignments[0][0]
            manager_id = employee_to_manager.get(first_emp_id)
            if manager_id:
                pm = manager_map.get(manager_id)
        
        # Get all WSAs for this site
        site_wsas = site_to_wsas.get(ws_id, [])
        
        # Get all assignments for this site (flat list for status calculation)
        all_site_assignments = [
            assign
            for _, assigns in site_assignments
            for assign in assigns
        ]
        
        # Calculate site status based on wd_status (work done status, not assignment status)
        # For submissions, status is based on work done submission status
        if all_site_assignments:
            # Get all activity statuses
            wd_statuses = [a.wd_status for a in all_site_assignments if a.wd_status is not None]
            if wd_statuses:
                # Calculate status using the new logic
                site_status_code = calculate_submission_status(wd_statuses)
                # Map work done status to label
                status_labels = {
                    WorkDoneStatus.NOT_ADDED: "NOT_ADDED",
                    WorkDoneStatus.IN_DRAFT: "IN_DRAFT",
                    WorkDoneStatus.SUBMITTED: "SUBMITTED",
                    WorkDoneStatus.REVERTED: "REVERTED",
                }
                site_status_label = status_labels.get(site_status_code, "UNKNOWN")
            else:
                site_status_code = WorkDoneStatus.NOT_ADDED
                site_status_label = "NOT_ADDED"
        else:
            site_status_code = WorkDoneStatus.NOT_ADDED
            site_status_label = "NOT_ADDED"
        
        # Build assignee list using reusable builder
        assignee_list, total_work_done_site = build_assignee_list_for_site(
            attendance_db=attendance_db,
            site_assignments=site_assignments,
            work_site=work_site,
            employee_map=employee_map,
            wsa_map=wsa_map,
            types_map=types_map,
            activities_map=activities_map,
            po_type_map=po_type_map,
            po_type_activity_map=po_type_activity_map,
            get_status_name_func=get_status_name,
            work_statuses=WORK_STATUSES,
            employee_site_claims_map=employee_site_claims_map,
            employee_site_salary_map=employee_site_salary_map,
            employee_site_material_map=employee_site_material_map,
            assignee_start_date_map=assignee_start_date_map,
        )
        
        # For submissions, we don't show unassigned work (everything should be assigned)
        unassigned_list = []
        
        # Get date range for this site from bulk calculation
        date_range = site_date_ranges.get(ws_id)
        if not date_range:
            # Skip work sites without any progress records
            continue
        start_date_val, end_date_val = date_range
        
        # Get visit number for this work site
        visit_no = visit_numbers.get(ws_id, 0)
        
        # Build complete record using reusable builder
        record = build_work_done_record_from_site(
            work_site=work_site,
            site=site,
            project=project,
            circle=circle,
            po=po,
            pm=pm,
            start_date_val=start_date_val,
            end_date_val=end_date_val,
            total_work_done_site=total_work_done_site,
            site_status_code=site_status_code,
            site_status_label=site_status_label,
            assignee_list=assignee_list,
            unassigned_list=unassigned_list,
            work_site_claims_map=work_site_claims_map,
            visit_no=visit_no,
            site_salary_map=site_salary_map,
            site_material_map=site_material_map,
            site_vendor_map=site_vendor_map,
            site_transport_map=site_transport_map,
        )
        
        records.append(record)
    
    # --- Apply view type filter ---
    records = apply_view_type_filter(records, view_type)
    
    # --- Apply all numeric filters ---
    records = apply_all_numeric_filters(
        records=records,
        filters={
            "work_done_filter": work_done_filter,
            "salary_filter": salary_filter,
            "total_cost_filter": total_cost_filter,
            "transport_filter": transport_filter,
            "material_filter": material_filter,
            "misc_filter": misc_filter,
            "claims_filter": claims_filter,
            "net_value_filter": net_value_filter,
            "visit_no_filter": visit_no_filter,
        }
    )
    
    # --- Calculate aggregated metrics ---
    
    # --- Calculate total_wd_this_month and wd_today ---
    # Formula: completed sites work done + submitted sites work done
    
    today = date.today()
    first_day_of_month = date(today.year, today.month, 1)
    
    # Create work_sites_map for lookup
    work_sites_map = {ws.id: ws for ws in work_sites_list}
    
    # 1. Get submitted work done for this month (from WorkDoneSubmission table)
    submitted_sites_work_done_month = fetch_submitted_work_done_for_month(
        attendance_db=attendance_db,
        today=today,
        first_day_of_month=first_day_of_month,
        work_done_status_submitted=WorkDoneStatus.SUBMITTED,
    )
    
    # 2. Get completed work assignments for this month (from AssignWork table)
    completed_sites_work_done_month = fetch_completed_assignments_work_done_for_month(
        attendance_db=attendance_db,
        today=today,
        first_day_of_month=first_day_of_month,
        work_status_completed=WORK_STATUSES["COMPLETED"],
        work_done_status_not_added=WorkDoneStatus.NOT_ADDED,
        wsa_map=wsa_map,
        work_sites_map=work_sites_map,
        po_type_map=po_type_map,
        po_type_activity_map=po_type_activity_map,
        get_po_type_activity_amount_func=get_po_type_activity_amount,
    )
    
    # Calculate total_wd_this_month using calculation function
    total_wd_month_data = calculate_total_work_done_this_month(
        completed_sites_work_done=completed_sites_work_done_month,
        submitted_sites_work_done=submitted_sites_work_done_month
    )
    total_wd_this_month = WorkDoneBreakdown(**total_wd_month_data)
    
    # 3. Get submitted work done for today (from WorkDoneSubmission table)
    submitted_sites_work_done_today = fetch_submitted_work_done_for_today(
        attendance_db=attendance_db,
        today=today,
        work_done_status_submitted=WorkDoneStatus.SUBMITTED,
    )
    
    # 4. Get completed work assignments for today (from AssignWork table)
    completed_sites_work_done_today = fetch_completed_assignments_work_done_for_today(
        attendance_db=attendance_db,
        today=today,
        work_status_completed=WORK_STATUSES["COMPLETED"],
        work_done_status_not_added=WorkDoneStatus.NOT_ADDED,
        wsa_map=wsa_map,
        work_sites_map=work_sites_map,
        po_type_map=po_type_map,
        po_type_activity_map=po_type_activity_map,
        get_po_type_activity_amount_func=get_po_type_activity_amount,
    )
    
    # Calculate wd_today using calculation function
    wd_today_data = calculate_work_done_today(
        completed_sites_work_done=completed_sites_work_done_today,
        submitted_sites_work_done=submitted_sites_work_done_today
    )
    wd_today = WorkDoneBreakdown(**wd_today_data)
    
    # Active resources (unique employees with assignments in the result set)
    active_resources = len(employee_ids)
    
    # Active sites today (sites with submissions today)
    today_submissions_sites = (
        attendance_db.query(WorkDoneSubmission.work_site_id)
        .filter(
            and_(
                cast(WorkDoneSubmission.submitted_at, Date) == today,
                WorkDoneSubmission.work_site_id.in_(work_site_ids),
            )
        )
        .distinct()
        .all()
    )
    active_site_today = len(today_submissions_sites)
    
    # Total cost (sum of all total_cost from each record)
    # Formula: total_cost = claims_cost + vendor + transport + material + misc + salary for each site
    # All records in this API are based on completed/active assignments, so we put them in completed_sites_total_cost
    completed_sites_total_cost = sum(record.total_cost for record in records)
    submitted_sites_total_cost = 0.0  # Work done submissions don't have detailed cost data
    total_cost = TotalCostBreakdown(
        completed_sites_total_cost=completed_sites_total_cost,
        submitted_sites_total_cost=submitted_sites_total_cost
    )
    
    # --- Pagination ---
    
    total_count = len(records)
    total_pages = (total_count + page_size - 1) // page_size if page_size else 1
    
    # ``is_export`` and ``is_all`` both bypass pagination and return every
    # record that matched the filters. ``is_export`` previously required at
    # least one other filter to be active, which silently fell back to a
    # 10-record page whenever callers used the wrong query-string casing
    # (e.g. ``fromDate`` vs ``from_date``). Export should always export.
    if is_export or is_all:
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
    
    # Convert WorkDoneRecord objects to WorkDoneSubmissionRecord for type safety
    submission_records = [
        WorkDoneSubmissionRecord(**record.model_dump()) 
        for record in paginated_records
    ]
    
    # --- Build and return response using schema ---
    # Prepare available work done statuses for frontend
    wd_status_bucket = [
        StatusLabel(code=WorkDoneStatus.NOT_ADDED, label="NOT_ADDED"),
        StatusLabel(code=WorkDoneStatus.IN_DRAFT, label="IN_DRAFT"),
        StatusLabel(code=WorkDoneStatus.SUBMITTED, label="SUBMITTED"),
        StatusLabel(code=WorkDoneStatus.REVERTED, label="REVERTED"),
    ]
    
    # Prepare available work statuses for frontend
    work_status_bucket = [
        StatusLabel(code=code, label=label)
        for label, code in sorted(WORK_STATUSES.items(), key=lambda x: x[1])
    ]
    
    response_data = WorkDoneSubmissionRecordsData(
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_records=total_records,
        total_pages=total_pages,
        total_wd_this_month=total_wd_this_month,
        wd_today=wd_today,
        active_resources=active_resources,
        active_site_today=active_site_today,
        total_cost=total_cost,
        currency="INR",
        columns=AVAILABLE_COLUMNS,
        total_columns=len(AVAILABLE_COLUMNS),
        default_columns=DEFAULT_COLUMNS,
        wd_status_bucket=wd_status_bucket,
        work_status_bucket=work_status_bucket,
        records=submission_records,
    )
    
    return SuccessResponse(
        code=200,
        message="Work assignments fetched successfully",
        data=response_data.model_dump(),
        success=True,
    )
