"""
Reusable builders for work done response objects
"""

from collections import defaultdict
from datetime import date as date_type, datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.model import (
    AssignWork,
    Circle,
    Employee,
    POType,
    POTypeActivity,
    Project,
    PurchaseOrder,
    Site,
    Type,
    Activity,
    WorkSite,
    WorkSiteActivity,
    WorkProgress,
)
from app.schemas.work_done import (
    ActivityDetail,
    AssignedByInfo,
    AssigneeDetail,
    CircleInfo,
    ClaimsInfo,
    PMInfo,
    POInfo,
    ProjectInfo,
    StatusLabel,
    TypeDetail,
    UnassignedDetail,
    WorkDoneRecord,
    WorkDoneRecordsData,
    WorkDoneStatusInfo,
    WorkDoneBreakdown,
    TotalCostBreakdown,
)
from app.utils.response import SuccessResponse
from app.crud.work_done.constants import WorkDoneStatus
from app.crud.work_done.calculations import (
    calculate_site_total_cost,
    calculate_site_net_value,
    calculate_site_totals,
)


def calculate_visit_numbers(
    *,
    attendance_db: Session,
    work_site_ids: List[int]
) -> Dict[int, int]:
    """
    Calculate visit numbers for work sites based on unique dates in WorkProgress.
    Visit number = count of unique dates where employees worked on each work site.
    
    Args:
        attendance_db: Attendance database session
        work_site_ids: List of work site IDs to calculate visit numbers for
        
    Returns:
        Dictionary mapping work_site_id -> visit_no (count of unique dates)
    """
    if not work_site_ids:
        return {}
    
    # Query to count distinct dates per work site from WorkProgress
    visit_counts = (
        attendance_db.query(
            WorkProgress.work_site_id,
            func.count(func.distinct(func.date(WorkProgress.started_at))).label("visit_no")
        )
        .filter(
            WorkProgress.work_site_id.in_(work_site_ids),
            WorkProgress.started_at.isnot(None)
        )
        .group_by(WorkProgress.work_site_id)
        .all()
    )
    
    # Build dictionary mapping work_site_id -> visit_no
    visit_map = {row.work_site_id: row.visit_no for row in visit_counts}
    
    return visit_map


def calculate_site_date_ranges(
    *,
    attendance_db: Session,
    work_site_ids: List[int]
) -> Dict[int, Tuple[date_type, date_type]]:
    """
    Calculate start and end dates for multiple work sites in bulk from WorkProgress records.
    Uses SQL aggregation for efficiency.
    
    start_date: earliest started_at for each work site
    end_date: latest ended_at (or started_at if ended_at is null) for each work site
    
    Args:
        attendance_db: Attendance database session
        work_site_ids: List of work site IDs to calculate date ranges for
        
    Returns:
        Dictionary mapping work_site_id -> (start_date, end_date)
        Only includes work_sites that have WorkProgress records
    """
    if not work_site_ids:
        return {}
    
    # Query to get min started_at and max ended_at per work site
    date_ranges = (
        attendance_db.query(
            WorkProgress.work_site_id,
            func.min(WorkProgress.started_at).label("min_start"),
            func.max(
                func.coalesce(WorkProgress.ended_at, WorkProgress.started_at)
            ).label("max_end")
        )
        .filter(
            WorkProgress.work_site_id.in_(work_site_ids),
            WorkProgress.started_at.isnot(None)
        )
        .group_by(WorkProgress.work_site_id)
        .all()
    )
    
    # Build dictionary mapping work_site_id -> (start_date, end_date)
    date_range_map = {}
    for row in date_ranges:
        if row.min_start and row.max_end:
            start_date = row.min_start.date() if isinstance(row.min_start, datetime) else row.min_start
            end_date = row.max_end.date() if isinstance(row.max_end, datetime) else row.max_end
            date_range_map[row.work_site_id] = (start_date, end_date)
    
    return date_range_map


def build_activity_detail(
    *,
    activity: Activity,
    assignment: Optional[AssignWork],
    amount: Optional[float],
    assignment_status_code: Optional[int],
    assignment_status_label: Optional[str],
    wd_status_code: int,
    wd_status_label: str,
) -> ActivityDetail:
    """Build an ActivityDetail schema object."""
    return ActivityDetail(
        id=activity.id,
        work_assignment_id=assignment.id if assignment else None,
        name=activity.name,
        status=StatusLabel(
            code=assignment_status_code, 
            label=assignment_status_label
        ) if assignment_status_code else None,
        work_done=WorkDoneStatusInfo(
            amount=amount,
            status=StatusLabel(code=wd_status_code, label=wd_status_label)
        )
    )


def build_type_detail(
    *,
    type_obj: Type,
    activities: List[ActivityDetail],
) -> TypeDetail:
    """Build a TypeDetail schema object."""
    return TypeDetail(
        id=type_obj.id,
        name=type_obj.name,
        activities=activities,
    )


def build_assigned_by_info(employee: Optional[Employee]) -> Optional[AssignedByInfo]:
    """Build AssignedByInfo from employee object."""
    if not employee:
        return None
    return AssignedByInfo(
        id=employee.employee_id,
        name=employee.short_name or employee.first_name
    )


def build_pm_info(employee: Optional[Employee]) -> PMInfo:
    """Build PMInfo from employee object."""
    return PMInfo(
        id=employee.employee_id if employee else None,
        name=employee.short_name if employee else None,
    )


def build_po_info(po: Optional[PurchaseOrder]) -> POInfo:
    """Build POInfo from PurchaseOrder object."""
    return POInfo(
        id=po.id if po else None,
        po_number=po.po_number if po else None,
    )


def build_project_info(project: Optional[Project]) -> ProjectInfo:
    """Build ProjectInfo from Project object."""
    return ProjectInfo(
        id=project.id if project else None,
        client=None,  # Add client_id from project if needed
        name=project.name if project else None,
    )


def build_circle_info(circle: Optional[Circle]) -> CircleInfo:
    """Build CircleInfo from Circle object."""
    return CircleInfo(
        id=circle.id if circle else None,
        name=circle.name if circle else None,
    )


def build_site_info(site: Optional[Site]) -> Dict:
    """Build site information dictionary."""
    return {
        "site_uid": site.id if site else None,
        "site_id": site.site_id if site else None,
        "site_name": site.name if site else None,
    }


def build_claims_info(
    *,
    claim_id: Optional[int] = None,
    claimed_amount: float = 0.0,
    disbursed_amount: float = 0.0,
) -> ClaimsInfo:
    """
    Build ClaimsInfo object with dummy data.
    
    Reusable across any API that needs claims structure.
    """
    return ClaimsInfo(
        id=claim_id,
        claimed_amount=claimed_amount,
        disbursed_amount=disbursed_amount,
    )


def get_po_type_activity_amount(
    *,
    po_id: Optional[int],
    type_id: int,
    activity_id: int,
    po_type_map: Dict,
    po_type_activity_map: Dict,
) -> Optional[float]:
    """
    Get amount from POTypeActivity lookup.
    
    Reusable helper for getting activity amounts.
    """
    if not po_id:
        return None
    
    po_type = po_type_map.get((po_id, type_id))
    if not po_type:
        return None
    
    pta = po_type_activity_map.get((po_type.id, activity_id))
    if not pta:
        return None
    
    return pta.amount


def build_empty_work_done_response(page: int, page_size: int) -> SuccessResponse:
    """
    Build an empty success response with default values for work done records.
    
    Args:
        page: Current page number
        page_size: Number of records per page
        
    Returns:
        SuccessResponse with empty data
    """
    # Prepare available work done statuses for frontend
    wd_status_bucket = [
        StatusLabel(code=WorkDoneStatus.NOT_ADDED, label="NOT_ADDED"),
        StatusLabel(code=WorkDoneStatus.IN_DRAFT, label="IN_DRAFT"),
        StatusLabel(code=WorkDoneStatus.SUBMITTED, label="SUBMITTED"),
        StatusLabel(code=WorkDoneStatus.REVERTED, label="REVERTED"),
    ]
    
    data = WorkDoneRecordsData(
        page=page,
        page_size=page_size,
        total_count=0,
        total_records=0,
        total_pages=0,
        currency="INR",
        total_wd_this_month=WorkDoneBreakdown(),
        wd_today=WorkDoneBreakdown(),
        active_resources=0,
        active_site_today=0,
        total_cost=TotalCostBreakdown(),
        columns=[],
        total_columns=0,
        default_columns=[],
        wd_status_bucket=wd_status_bucket,
        work_status_bucket=[],
        records=[],
    )
    
    return SuccessResponse(
        code=200,
        message="No work done records found",
        data=data.model_dump(),
        success=True,
    )


def build_assignee_list_for_site(
    *,
    attendance_db: Session,
    site_assignments: List[Tuple[int, List[AssignWork]]],
    work_site: WorkSite,
    employee_map: Dict,
    wsa_map: Dict,
    types_map: Dict,
    activities_map: Dict,
    po_type_map: Dict,
    po_type_activity_map: Dict,
    get_status_name_func,
    work_statuses: Dict,
    employee_site_claims_map: Dict,
    employee_site_salary_map: Optional[Dict[Tuple[int, int], float]] = None,
    employee_site_material_map: Optional[Dict[Tuple[int, int], float]] = None,
    assignee_start_date_map: Optional[Dict[Tuple[int, int], date_type]] = None,
) -> Tuple[List[AssigneeDetail], float]:
    """
    Build assignee list for a work site with nested type and activity details.
    
    Args:
        employee_site_claims_map: Dict[(work_site_id, employee_id), {claimed_amount, disbursed_amount}]
        employee_site_salary_map: Optional Dict[(work_site_id, employee_id), salary_cost]
        employee_site_material_map: Optional Dict[(work_site_id, employee_id), material_cost]
            (only populated for inventory OUT movements tagged with a work_assignment_id)
    
    Returns:
        Tuple of (assignee_list, total_work_done_site)
    """
    assignee_list = []
    total_work_done_site = 0.0
    
    for emp_id, emp_assignments in site_assignments:
        employee = employee_map.get(emp_id)
        if not employee:
            continue
        
        # Get assignee's start_date from work progress records.
        # Prefer the pre-computed bulk map to avoid N+1 (one row per
        # (site, employee)); fall back to the per-pair query only if the
        # caller did not pass the map.
        if assignee_start_date_map is not None:
            start_date = assignee_start_date_map.get((work_site.id, emp_id))
        else:
            start_date = get_assignee_start_date(attendance_db, work_site.id, emp_id)
        
        # Get assigned_by from first assignment
        first_assignment = emp_assignments[0] if emp_assignments else None
        assigned_by_data = None
        if first_assignment and first_assignment.assigned_by:
            assigned_by_emp = employee_map.get(first_assignment.assigned_by)
            assigned_by_data = build_assigned_by_info(assigned_by_emp)
        
        # Group assignments by type
        type_to_assignments: Dict[int, List[AssignWork]] = defaultdict(list)
        for assign in emp_assignments:
            wsa = wsa_map.get(assign.work_id)
            if wsa:
                type_to_assignments[wsa.type_id].append(assign)
        
        # Build types list
        types_list = []
        assignee_total_work_done = 0.0
        
        for type_id_val, type_assignments in type_to_assignments.items():
            type_obj = types_map.get(type_id_val)
            if not type_obj:
                continue
            
            # Group by activity
            activity_to_assignment: Dict[int, AssignWork] = {}
            for assign in type_assignments:
                wsa = wsa_map.get(assign.work_id)
                if wsa:
                    activity_to_assignment[wsa.activity_id] = assign
            
            # Build activities list
            activities_list = []
            for activity_id_val, assign in activity_to_assignment.items():
                activity = activities_map.get(activity_id_val)
                if not activity:
                    continue
                
                # Get work done status
                wd_status_code = assign.wd_status if assign.wd_status is not None else WorkDoneStatus.NOT_ADDED
                
                # Show all activities regardless of wd_status (NOT_ADDED, IN_DRAFT, SUBMITTED, REVERTED)
                # This allows users to see all work and decide what to submit
                
                # Get amount from POTypeActivity
                amount = get_po_type_activity_amount(
                    po_id=work_site.purchase_order_id,
                    type_id=type_id_val,
                    activity_id=activity_id_val,
                    po_type_map=po_type_map,
                    po_type_activity_map=po_type_activity_map
                )
                
                # Track work done for site aggregation (only count SUBMITTED)
                if wd_status_code == WorkDoneStatus.SUBMITTED and amount:
                    assignee_total_work_done += amount
                    total_work_done_site += amount
                
                # Get assignment status
                assignment_status_code = assign.status if assign.status is not None else work_statuses["OPEN"]
                assignment_status_label = get_status_name_func(assignment_status_code)
                
                # Map work done status to label
                wd_status_labels = {
                    WorkDoneStatus.NOT_ADDED: "NOT_ADDED",
                    WorkDoneStatus.IN_DRAFT: "IN_DRAFT",
                    WorkDoneStatus.SUBMITTED: "SUBMITTED",
                    WorkDoneStatus.REVERTED: "REVERTED",
                }
                wd_status_label = wd_status_labels.get(wd_status_code, "UNKNOWN")
                
                activities_list.append(build_activity_detail(
                    activity=activity,
                    assignment=assign,
                    amount=amount,
                    assignment_status_code=assignment_status_code,
                    assignment_status_label=assignment_status_label,
                    wd_status_code=wd_status_code,
                    wd_status_label=wd_status_label
                ))
            
            # Only add type if it has activities
            if activities_list:
                types_list.append(build_type_detail(
                    type_obj=type_obj,
                    activities=activities_list
                ))
        
        # Only add assignee if they have types with activities
        if types_list:
            # Get claims data for this employee at this site
            claims_key = (work_site.id, employee.employee_id)
            employee_claims = employee_site_claims_map.get(claims_key, {"claimed_amount": 0.0, "disbursed_amount": 0.0})
            claimed_amount = employee_claims.get("claimed_amount", 0.0)
            disbursed_amount = employee_claims.get("disbursed_amount", 0.0)

            # Per-employee salary cost (from WorkProgress hours * hourly_rate of CTC).
            salary_cost = 0.0
            if employee_site_salary_map:
                salary_cost = employee_site_salary_map.get(claims_key, 0.0)

            # Per-employee inventory consumption cost — only OUT movements tagged
            # with this assignee's work_assignment_id contribute here. The rest
            # of the site's inventory cost surfaces at the site-level only.
            material_cost = 0.0
            if employee_site_material_map:
                material_cost = employee_site_material_map.get(claims_key, 0.0)

            # Calculate total_cost and net_value using calculation functions.
            # Use disbursed_amount as the claims component (matches the
            # site-level claims source — Disbursement.amount_disbursed).
            calculated_values = calculate_site_totals(
                claims_cost=disbursed_amount,
                vendor=None,  # Vendor service cost is per-vendor (not per-employee).
                transport=None,  # Vendor transport cost is per-trip (not per-employee).
                material=material_cost,
                misc=0.0,  # No actual misc-cost ledger.
                salary=salary_cost,
                work_done=assignee_total_work_done,
            )

            assignee_list.append(AssigneeDetail(
                id=employee.employee_id,
                name=employee.short_name or employee.first_name,
                start_date=start_date.isoformat() if start_date is not None else None,
                type=types_list,
                vendor=None,
                claims=build_claims_info(
                    claim_id=None,  # Multiple claims may exist, so no single ID
                    claimed_amount=claimed_amount,
                    disbursed_amount=disbursed_amount,
                ),
                total_salary_cost=salary_cost,
                transport=None,
                material=build_claims_info(
                    claim_id=None,
                    claimed_amount=material_cost,
                    disbursed_amount=material_cost,
                ) if material_cost else None,
                misc=0.0,
                total_cost=calculated_values["total_cost"],
                net_value=calculated_values["net_value"],
                assigned_by=assigned_by_data,
            ))
    
    return assignee_list, total_work_done_site


def build_unassigned_list_for_site(
    *,
    work_site: WorkSite,
    site_wsas: List[WorkSiteActivity],
    assigned_wsa_ids: Set[int],
    po_bundle: List[Dict],  # Complete list of type_id/activity_id combinations from PO
    activities_map: Dict,
    types_map: Dict,
    po_type_map: Dict,
    po_type_activity_map: Dict,
) -> List[UnassignedDetail]:
    """
    Build unassigned activities list for a work site.
    
    Logic: For each activity in the PO bundle, check if it's been assigned at this site.
    If not assigned, include it in the unassigned list.
    """
    unassigned_list = []
    
    if not work_site.purchase_order_id or not po_bundle:
        return unassigned_list
    
    # Build a set of (type_id, activity_id) combinations that are assigned at this site
    assigned_combinations = set()
    for wsa in site_wsas:
        if wsa.id in assigned_wsa_ids:
            assigned_combinations.add((wsa.type_id, wsa.activity_id))
    
    # Find unassigned activities from the PO bundle
    type_to_unassigned_activities: Dict[int, List[ActivityDetail]] = defaultdict(list)
    
    for bundle_item in po_bundle:
        type_id = bundle_item['type_id']
        activity_id = bundle_item['activity_id']
        
        # Check if this type+activity combination is assigned at this site
        if (type_id, activity_id) not in assigned_combinations:
            # This activity is unassigned for this site
            activity = activities_map.get(activity_id)
            if not activity:
                continue
            
            # Get amount from POTypeActivity
            amount = get_po_type_activity_amount(
                po_id=work_site.purchase_order_id,
                type_id=type_id,
                activity_id=activity_id,
                po_type_map=po_type_map,
                po_type_activity_map=po_type_activity_map
            )
            
            type_to_unassigned_activities[type_id].append(build_activity_detail(
                activity=activity,
                assignment=None,
                amount=amount,
                assignment_status_code=None,
                assignment_status_label=None,
                wd_status_code=WorkDoneStatus.NOT_ADDED,
                wd_status_label="NOT_ADDED"
            ))
    
    if not type_to_unassigned_activities:
        return unassigned_list
    
    # Build unassigned list with types
    if type_to_unassigned_activities:
        unassigned_types = []
        for type_id_val, activities_list in type_to_unassigned_activities.items():
            type_obj = types_map.get(type_id_val)
            if type_obj:
                unassigned_types.append(build_type_detail(
                    type_obj=type_obj,
                    activities=activities_list
                ))
        
        # Calculate total_cost and net_value for unassigned work
        # Unassigned work has no work_done amount yet, so both will be 0
        calculated_values = calculate_site_totals(
            claims_cost=0.0,
            vendor=None,
            transport=None,
            material=None,
            misc=0.0,
            salary=0.0,
            work_done=0.0  # No work done yet for unassigned
        )
        
        unassigned_list.append(UnassignedDetail(
            type=unassigned_types,
            vendor=None,
            claims=build_claims_info(),
            total_salary_cost=0.0,
            transport=None,
            material=None,
            misc=0.0,
            total_cost=calculated_values["total_cost"],
            net_value=calculated_values["net_value"],
            assigned_by=None,
        ))
    
    return unassigned_list


def fetch_assignee_start_dates_bulk(
    *,
    attendance_db: Session,
    work_site_ids: List[int],
) -> Dict[Tuple[int, int], date_type]:
    """Return ``{(work_site_id, employee_id): earliest_started_at_date}``.

    Single grouped query over WorkProgress to eliminate the per-(site,
    employee) round-trip previously made by
    :func:`get_assignee_start_date`. Semantics match: earliest non-null
    ``started_at`` for each (site, employee) pair.
    """
    if not work_site_ids:
        return {}

    rows = (
        attendance_db.query(
            WorkProgress.work_site_id,
            WorkProgress.employee_id,
            func.min(WorkProgress.started_at).label("min_started_at"),
        )
        .filter(
            WorkProgress.work_site_id.in_(work_site_ids),
            WorkProgress.started_at.isnot(None),
        )
        .group_by(WorkProgress.work_site_id, WorkProgress.employee_id)
        .all()
    )

    out: Dict[Tuple[int, int], date_type] = {}
    for ws_id, emp_id, min_started in rows:
        if not min_started:
            continue
        out[(int(ws_id), int(emp_id))] = (
            min_started.date() if isinstance(min_started, datetime) else min_started
        )
    return out


def get_assignee_start_date(
    attendance_db: Session,
    work_site_id: int,
    employee_id: int
) -> Optional[date_type]:
    """
    Get start date for a specific assignee on a work site from work progress records.
    Returns the earliest started_at date for this employee on this site.
    Returns None if no work progress records exist for this assignee.
    """
    progress_record = (
        attendance_db.query(WorkProgress.started_at)
        .filter(WorkProgress.work_site_id == work_site_id)
        .filter(WorkProgress.employee_id == employee_id)
        .filter(WorkProgress.started_at.isnot(None))
        .order_by(WorkProgress.started_at.asc())
        .first()
    )
    
    if progress_record and progress_record.started_at:
        return progress_record.started_at.date()
    
    return None


def build_work_done_record_from_site(
    *,
    work_site: WorkSite,
    site: Optional[Site],
    project: Optional[Project],
    circle: Optional[Circle],
    po: Optional[PurchaseOrder],
    pm: Optional[Employee],
    start_date_val: Optional[date_type],
    end_date_val: Optional[date_type],
    total_work_done_site: float,
    site_status_code: int,
    site_status_label: str,
    assignee_list: List[AssigneeDetail],
    unassigned_list: List[UnassignedDetail],
    work_site_claims_map: Dict[int, float],
    visit_no: int = 0,
    site_salary_map: Optional[Dict[int, float]] = None,
    site_material_map: Optional[Dict[int, float]] = None,
    site_vendor_map: Optional[Dict[int, float]] = None,
    site_transport_map: Optional[Dict[int, float]] = None,
) -> WorkDoneRecord:
    """
    Build a complete WorkDoneRecord from all components.

    The four optional site-level cost maps (salary / material / vendor /
    transport) feed the site rollup ``total_cost``. Each defaults to 0
    when missing so callers can pass only what they have.
    """
    site_info = build_site_info(site)
    
    # Get site-level claims amount from work_site_claims_map
    claims_data = work_site_claims_map.get(work_site.id, {})
    site_claims_amount = claims_data.get("disbursed_amount", 0.0) if isinstance(claims_data, dict) else 0.0

    # Per-bucket site-level costs (each defaults to 0 if the caller didn't
    # supply the map).
    salary_cost = (site_salary_map or {}).get(work_site.id, 0.0)
    material_cost = (site_material_map or {}).get(work_site.id, 0.0)
    vendor_cost = (site_vendor_map or {}).get(work_site.id, 0.0)
    transport_cost = (site_transport_map or {}).get(work_site.id, 0.0)

    # Calculate total_cost and net_value using calculation functions.
    # Misc has no actual ledger today (BudgetMiscCost is planning only) — kept 0.
    calculated_values = calculate_site_totals(
        claims_cost=site_claims_amount,
        vendor=vendor_cost,
        transport=transport_cost,
        material=material_cost,
        misc=0.0,
        salary=salary_cost,
        work_done=total_work_done_site,
    )

    return WorkDoneRecord(
        work_site_id=work_site.id,
        site_uid=site_info["site_uid"],
        site_id=site_info["site_id"],
        site_name=site_info["site_name"],
        po=build_po_info(po),
        project=build_project_info(project),
        circle=build_circle_info(circle),
        pm=build_pm_info(pm),
        start_date=start_date_val,
        end_date=end_date_val,
        visit_no=visit_no,
        created_at=work_site.created_at if work_site.created_at else datetime.now(timezone.utc),
        updated_at=work_site.updated_at if work_site.updated_at else datetime.now(timezone.utc),
        work_done=total_work_done_site,
        vendor=vendor_cost or None,
        claims=site_claims_amount,
        total_salary_cost=salary_cost,
        transport=transport_cost or None,
        material=material_cost or None,
        misc=0.0,
        total_cost=calculated_values["total_cost"],
        net_value=calculated_values["net_value"],
        status=StatusLabel(code=site_status_code, label=site_status_label),
        assignee=assignee_list,
        unassigned=unassigned_list,
    )
