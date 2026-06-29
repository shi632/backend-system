"""
Calculation functions for work done records.

This module contains calculation functions for work done records,
including:
- Site-wise calculations (individual WorkDoneRecord)
- Overall calculations (aggregated WorkDoneRecordsData)
- Data fetchers for aggregated metrics (database queries)
- Pure per-bucket cost formulas (salary, inventory/material, vendor service,
  vendor transport, misc) — each lives in its own helper so they can be
  unit-tested in isolation and reused by other reports.

Formulas:

Site-wise (per work site):
    total_cost = claims_cost + vendor + transport + material + misc + salary
    net_value  = work_done - total_cost
    work_done  = sum of amount of activities in po_type_activity table

Component sources:
    - claims_cost : SUM(Disbursement.amount_disbursed) for the site
                    (Disbursement -> Claims -> ClaimSite). Already in place.
    - vendor      : Vendor service cost. SUM(VendorBillAssignment.expected_amount)
                    where VendorWorkAssignment.work_site_id matches.
    - transport   : Vendor transport cost. SUM(VendorBillTrip.expected_amount /
                    distinct sites touched in the trip's legs) for trips touching
                    the site within the WorkSite lifetime.
    - material    : Inventory consumption cost. SUM(InventoryItemMovement.quantity
                    * InventoryItem.unit_cost) for OUT movements attributed to
                    the (project_id, site_id) of the WorkSite.
    - misc        : Currently 0 — no actual misc-cost ledger exists for work
                    sites (BudgetMiscCost is planning only, not actuals).
    - salary      : SUM over assignees of (hours_worked_at_site * hourly_rate),
                    hourly_rate = monthly_ctc / (working_days * hours/day).
                    hours_worked = WorkProgress(ended_at - started_at) for the
                    (work_site_id, employee_id) pair.

Overall (aggregated):
    - total_work_done_this_month: completed + submitted sites work done for this month
    - work_done_today: completed + submitted sites work done for today
    - active_resources: total employees who started sites on the day (from progress table)
    - active_sites_today: active sites on the day (from progress table)
    - total_cost: completed + submitted sites total cost
"""

from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Any

from sqlalchemy import and_, cast, Date, func, or_
from sqlalchemy.orm import Session


# Salary proration constants (kept in lock-step with workforce_cost report).
SALARY_WORKING_DAYS_PER_MONTH = 22
SALARY_HOURS_PER_DAY = 8.0
SALARY_MONTHLY_HOURS = SALARY_WORKING_DAYS_PER_MONTH * SALARY_HOURS_PER_DAY


# ============= PER-BUCKET COST FORMULAS (pure, I/O-free) =============


def calculate_salary_cost(
    monthly_ctc: Optional[float],
    hours_worked: Optional[float],
) -> float:
    """Per-employee salary cost for a work site.

    Formula:
        hourly_rate = monthly_ctc / (working_days_per_month * hours_per_day)
        salary_cost = hours_worked * hourly_rate

    Args:
        monthly_ctc: Employee's monthly CTC (decrypted from EmployeeSalary).
        hours_worked: Total hours the employee worked on the site
                      (sum of WorkProgress ended_at - started_at).

    Returns:
        Salary cost, rounded to 2dp. Zero when either input is missing/<=0.
    """
    ctc = float(monthly_ctc or 0.0)
    hours = float(hours_worked or 0.0)
    if ctc <= 0 or hours <= 0:
        return 0.0
    hourly_rate = ctc / SALARY_MONTHLY_HOURS
    return round(hours * hourly_rate, 2)


def calculate_inventory_material_cost(
    movements: Iterable[Any],
    item_unit_cost_map: Dict[int, float],
) -> float:
    """Material/inventory cost from OUT movements.

    Formula:
        material_cost = SUM(movement.quantity * unit_cost[movement.item_id])

    Args:
        movements: Iterable of InventoryItemMovement rows (movement_type=2 / OUT).
        item_unit_cost_map: ``{item_id: unit_cost}`` from InventoryItem.

    Returns:
        Material cost, rounded to 2dp. Movements whose item has no unit_cost
        entry contribute 0 (silent skip — never blanks the rest).
    """
    total = 0.0
    for m in movements:
        item_id = getattr(m, "item_id", None)
        qty = getattr(m, "quantity", None)
        if item_id is None or qty is None:
            continue
        unit_cost = item_unit_cost_map.get(int(item_id))
        if not unit_cost:
            continue
        total += float(qty) * float(unit_cost)
    return round(total, 2)


def calculate_vendor_service_cost(billed_amounts: Iterable[Optional[float]]) -> float:
    """Vendor service cost for a work site.

    Formula:
        vendor_cost = SUM(VendorBillAssignment.expected_amount)

    Only assignments whose VendorWorkAssignment.work_site_id matches the
    target site contribute. The fetcher applies that filter; this helper
    just sums the snapshot amounts.

    Returns:
        Vendor service cost, rounded to 2dp.
    """
    total = 0.0
    for amt in billed_amounts:
        if amt is None:
            continue
        total += float(amt)
    return round(total, 2)


def calculate_vendor_transport_cost(
    trip_amounts: Iterable[Optional[float]],
) -> float:
    """Vendor transport cost for a work site.

    Each trip amount is the *site share* — the fetcher already divides the
    trip's billed amount by the number of distinct sites touched in its
    legs so multi-stop trips don't fully charge every site.

    Formula (per trip): trip_share = expected_amount / distinct_sites_touched
    Site total         : SUM(trip_share) over trips touching the site.

    Returns:
        Vendor transport cost, rounded to 2dp.
    """
    total = 0.0
    for amt in trip_amounts:
        if amt is None:
            continue
        total += float(amt)
    return round(total, 2)


def calculate_misc_cost(amounts: Optional[Iterable[Optional[float]]] = None) -> float:
    """Misc cost for a work site.

    No actual-misc ledger exists yet (BudgetMiscCost is planning-only),
    so this defaults to 0. Accepts an optional iterable so callers can
    plug a source in later without touching the formula contract.
    """
    if not amounts:
        return 0.0
    total = 0.0
    for amt in amounts:
        if amt is None:
            continue
        total += float(amt)
    return round(total, 2)


def hourly_rate_from_monthly_ctc(monthly_ctc: Optional[float]) -> float:
    """Convert monthly CTC into an hourly rate using the project-wide divisor.

    Exposed for callers that need the rate itself (e.g. per-employee
    breakdowns) rather than the final cost.
    """
    ctc = float(monthly_ctc or 0.0)
    if ctc <= 0:
        return 0.0
    return ctc / SALARY_MONTHLY_HOURS


# ============= SITE-WISE CALCULATIONS (Individual WorkDoneRecord) =============

def calculate_site_total_cost(
    claims_cost: Optional[float] = None,
    vendor: Optional[float] = None,
    transport: Optional[float] = None,
    material: Optional[float] = None,
    misc: Optional[float] = None,
    salary: Optional[float] = None,
) -> float:
    """
    Calculate total cost for a single work site record.
    
    Formula: total_cost = claims_cost + vendor + transport + material + misc + salary
    
    This is used for individual WorkDoneRecord calculations.
    
    Args:
        claims_cost: Claims cost (optional)
        vendor: Vendor cost (optional)
        transport: Transport cost (optional)
        material: Material cost (optional)
        misc: Miscellaneous cost (optional)
        salary: Total salary cost (optional)
    
    Returns:
        float: The calculated total cost (sum of all components)
    
    Note:
        - None values are treated as 0.0
        - All components are optional to handle partial data
    
    Example:
        >>> calculate_site_total_cost(
        ...     claims_cost=100.0,
        ...     vendor=200.0,
        ...     transport=50.0,
        ...     material=150.0,
        ...     misc=25.0,
        ...     salary=500.0
        ... )
        1025.0
    """
    return round(
        (claims_cost or 0.0)
        + (vendor or 0.0)
        + (transport or 0.0)
        + (material or 0.0)
        + (misc or 0.0)
        + (salary or 0.0),
        2,
    )


def calculate_site_net_value(
    work_done: Optional[float] = None,
    total_cost: Optional[float] = None,
) -> float:
    """
    Calculate net value for a single work site record.
    
    Formula: net_value = work_done - total_cost
    
    This is used for individual WorkDoneRecord calculations.
    
    Args:
        work_done: Total work done amount (sum of activity amounts from po_type_activity table)
        total_cost: Total cost amount (optional)
    
    Returns:
        float: The calculated net value
    
    Note:
        - None values are treated as 0.0
        - Positive net_value means profit, negative means loss
    
    Example:
        >>> calculate_site_net_value(work_done=1500.0, total_cost=1025.0)
        475.0
    """
    return round((work_done or 0.0) - (total_cost or 0.0), 2)


def calculate_site_work_done(activities: List[Dict[str, Any]]) -> float:
    """
    Calculate work done amount for a site from po_type_activity records.
    
    Formula: work_done = sum of amount of activities in po_type_activity table
    
    Args:
        activities: List of activity records from po_type_activity table.
                   Each should have an 'amount' field.
                   Can be dicts or objects with 'amount' attribute.
    
    Returns:
        float: Sum of all activity amounts
    
    Example:
        >>> activities = [
        ...     {'amount': 100.0},
        ...     {'amount': 200.0},
        ...     {'amount': 150.0}
        ... ]
        >>> calculate_site_work_done(activities)
        450.0
    """
    total = 0.0
    for activity in activities:
        if isinstance(activity, dict):
            total += activity.get('amount', 0.0) or 0.0
        else:
            total += getattr(activity, 'amount', 0.0) or 0.0
    return total


def calculate_site_totals(
    claims_cost: Optional[float] = None,
    vendor: Optional[float] = None,
    transport: Optional[float] = None,
    material: Optional[float] = None,
    misc: Optional[float] = None,
    salary: Optional[float] = None,
    work_done: Optional[float] = None,
) -> Dict[str, float]:
    """
    Calculate total cost and net value for a single work site record.
    
    This is a convenience function that calculates both total_cost and net_value
    from the provided components for an individual WorkDoneRecord.
    
    Args:
        claims_cost: Claims cost (optional)
        vendor: Vendor cost (optional)
        transport: Transport cost (optional)
        material: Material cost (optional)
        misc: Miscellaneous cost (optional)
        salary: Total salary cost (optional)
        work_done: Total work done amount (optional)
    
    Returns:
        dict: Dictionary with 'total_cost' and 'net_value' keys
        
    Example:
        >>> result = calculate_site_totals(
        ...     claims_cost=100.0,
        ...     vendor=200.0,
        ...     transport=50.0,
        ...     material=150.0,
        ...     misc=25.0,
        ...     salary=500.0,
        ...     work_done=1500.0
        ... )
        >>> result
        {'total_cost': 1025.0, 'net_value': 475.0}
    """
    total_cost = calculate_site_total_cost(
        claims_cost=claims_cost,
        vendor=vendor,
        transport=transport,
        material=material,
        misc=misc,
        salary=salary,
    )
    
    net_value = calculate_site_net_value(
        work_done=work_done,
        total_cost=total_cost,
    )
    
    return {
        "total_cost": total_cost,
        "net_value": net_value,
    }


# ============= OVERALL CALCULATIONS (Aggregated WorkDoneRecordsData) =============

def calculate_total_work_done_this_month(
    completed_sites_work_done: float,
    submitted_sites_work_done: float,
    wip_sites_work_done: float = 0.0,
) -> Dict[str, float]:
    """
    Calculate total work done for this month (WorkDoneRecordsData.total_wd_this_month).
    
    This includes:
    - wip_sites_work_done: Sum of PO-activity amounts for assignments currently in WIP this month
    - completed_sites_work_done: Sum of completed sites in work Assignment table for this month
    - submitted_sites_work_done: Sum of activity amounts submitted for work done for this month
    
    Args:
        completed_sites_work_done: Total work done from completed sites this month
        submitted_sites_work_done: Total work done from submitted sites this month
        wip_sites_work_done: Total in-flight work done from WIP sites this month
    
    Returns:
        WorkDoneBreakdown: Object with breakdown
            - wip_sites_work_done: float
            - completed_sites_work_done: float
            - submitted_sites_work_done: float
    
    Example:
        >>> calculate_total_work_done_this_month(
        ...     completed_sites_work_done=5000.0,
        ...     submitted_sites_work_done=3000.0,
        ...     wip_sites_work_done=384.0,
        ... )
        {
            'wip_sites_work_done': 384.0,
            'completed_sites_work_done': 5000.0,
            'submitted_sites_work_done': 3000.0
        }
    """
    return {
        "wip_sites_work_done": wip_sites_work_done,
        "completed_sites_work_done": completed_sites_work_done,
        "submitted_sites_work_done": submitted_sites_work_done,
    }


def calculate_work_done_today(
    completed_sites_work_done: float,
    submitted_sites_work_done: float,
) -> Dict[str, float]:
    """
    Calculate work done for today (WorkDoneRecordsData.wd_today).
    
    This includes:
    - completed_sites_work_done: Sum of completed sites in work Assignment table for today
    - submitted_sites_work_done: Sum of activity amounts submitted for work done for today
    
    Args:
        completed_sites_work_done: Total work done from completed sites today
        submitted_sites_work_done: Total work done from submitted sites today
    
    Returns:
        dict: Dictionary with breakdown
            - completed_sites_work_done: float
            - submitted_sites_work_done: float
    
    Example:
        >>> calculate_work_done_today(
        ...     completed_sites_work_done=500.0,
        ...     submitted_sites_work_done=300.0
        ... )
        {
            'completed_sites_work_done': 500.0,
            'submitted_sites_work_done': 300.0
        }
    """
    return {
        "completed_sites_work_done": completed_sites_work_done,
        "submitted_sites_work_done": submitted_sites_work_done,
    }


def calculate_active_resources(employee_ids: List[int]) -> int:
    """
    Calculate active resources for a particular day (WorkDoneRecordsData.active_resources).
    
    Active resources = Total unique employees who started sites on the particular day
    (found in progress table)
    
    Args:
        employee_ids: List of unique employee IDs who started sites on the day
    
    Returns:
        int: Count of active resources (unique employees)
    
    Example:
        >>> employee_ids = [101, 102, 103, 104, 105]
        >>> calculate_active_resources(employee_ids)
        5
    """
    # Return count of unique employee IDs
    return len(set(employee_ids)) if employee_ids else 0


def calculate_active_sites_today(site_ids: List[int]) -> int:
    """
    Calculate active sites for today (WorkDoneRecordsData.active_site_today).
    
    Active sites today = Active sites on the day (from progress table)
    
    Args:
        site_ids: List of unique site IDs that are active today
    
    Returns:
        int: Count of active sites
    
    Example:
        >>> site_ids = [1, 2, 3, 4, 5, 6]
        >>> calculate_active_sites_today(site_ids)
        6
    """
    # Return count of unique site IDs
    return len(set(site_ids)) if site_ids else 0


def calculate_overall_total_cost(
    completed_sites_total_cost: float,
    submitted_sites_total_cost: float,
) -> Dict[str, float]:
    """
    Calculate overall total cost (WorkDoneRecordsData.total_cost).
    
    This includes:
    - completed_sites_total_cost: Apply total_cost formula to completed sites
    - submitted_sites_total_cost: Apply total_cost formula to submitted sites
    
    Formula for each site: total_cost = claims_cost + vendor + transport + material + misc + salary
    
    Args:
        completed_sites_total_cost: Total cost from completed sites
        submitted_sites_total_cost: Total cost from submitted sites
    
    Returns:
        dict: Dictionary with breakdown
            - completed_sites_total_cost: float
            - submitted_sites_total_cost: float
    
    Example:
        >>> calculate_overall_total_cost(
        ...     completed_sites_total_cost=4000.0,
        ...     submitted_sites_total_cost=2500.0
        ... )
        {
            'completed_sites_total_cost': 4000.0,
            'submitted_sites_total_cost': 2500.0
        }
    """
    return {
        "completed_sites_total_cost": completed_sites_total_cost,
        "submitted_sites_total_cost": submitted_sites_total_cost,
    }


def calculate_overall_summary(
    completed_sites_work_done_this_month: float,
    submitted_sites_work_done_this_month: float,
    completed_sites_work_done_today: float,
    submitted_sites_work_done_today: float,
    active_employee_ids: List[int],
    active_site_ids: List[int],
    completed_sites_total_cost: float,
    submitted_sites_total_cost: float,
) -> Dict[str, Any]:
    """
    Calculate all overall metrics for WorkDoneRecordsData in one function.
    
    This is a convenience function that calculates all required aggregate metrics:
    - total_wd_this_month
    - wd_today
    - active_resources
    - active_site_today
    - total_cost
    
    Args:
        completed_sites_work_done_this_month: Work done from completed sites this month
        submitted_sites_work_done_this_month: Work done from submitted sites this month
        completed_sites_work_done_today: Work done from completed sites today
        submitted_sites_work_done_today: Work done from submitted sites today
        active_employee_ids: List of employee IDs active on the day
        active_site_ids: List of site IDs active today
        completed_sites_total_cost: Total cost from completed sites
        submitted_sites_total_cost: Total cost from submitted sites
    
    Returns:
        dict: Dictionary with all aggregate metrics
    
    Example:
        >>> result = calculate_overall_summary(
        ...     completed_sites_work_done_this_month=5000.0,
        ...     submitted_sites_work_done_this_month=3000.0,
        ...     completed_sites_work_done_today=500.0,
        ...     submitted_sites_work_done_today=300.0,
        ...     active_employee_ids=[101, 102, 103],
        ...     active_site_ids=[1, 2, 3, 4],
        ...     completed_sites_total_cost=4000.0,
        ...     submitted_sites_total_cost=2500.0
        ... )
        >>> result['total_wd_this_month']['completed_sites_work_done']
        5000.0
        >>> result['active_resources']
        3
    """
    return {
        "total_wd_this_month": calculate_total_work_done_this_month(
            completed_sites_work_done_this_month,
            submitted_sites_work_done_this_month
        ),
        "wd_today": calculate_work_done_today(
            completed_sites_work_done_today,
            submitted_sites_work_done_today
        ),
        "active_resources": calculate_active_resources(active_employee_ids),
        "active_site_today": calculate_active_sites_today(active_site_ids),
        "total_cost": calculate_overall_total_cost(
            completed_sites_total_cost,
            submitted_sites_total_cost
        ),
    }


# ============= DATABASE QUERY FUNCTIONS (For aggregated metrics) =============


def fetch_submitted_work_done_for_month(
    attendance_db: Session,
    today: date,
    first_day_of_month: date,
    work_done_status_submitted: int,
) -> float:
    """
    Fetch submitted work done for this month from WorkDoneSubmission table.
    
    Args:
        attendance_db: Attendance database session
        today: Today's date
        first_day_of_month: First day of current month
        work_done_status_submitted: WorkDoneStatus.SUBMITTED constant value
    
    Returns:
        float: Sum of submitted work done amounts for this month
    """
    from app.models.model import WorkDoneSubmission

    # Aggregate in SQL so we don't pull every row into Python; semantics
    # match the previous ``sum(s.amount or 0 ...)`` loop because COALESCE
    # converts NULL amounts to 0.
    total = (
        attendance_db.query(
            func.coalesce(func.sum(func.coalesce(WorkDoneSubmission.amount, 0)), 0)
        )
        .filter(
            and_(
                cast(WorkDoneSubmission.submitted_at, Date) >= first_day_of_month,
                cast(WorkDoneSubmission.submitted_at, Date) <= today,
                WorkDoneSubmission.status.in_([work_done_status_submitted]),
            )
        )
        .scalar()
    )
    return float(total or 0)


def fetch_submitted_work_done_for_today(
    attendance_db: Session,
    today: date,
    work_done_status_submitted: int,
) -> float:
    """
    Fetch submitted work done for today from WorkDoneSubmission table.
    
    Args:
        attendance_db: Attendance database session
        today: Today's date
        work_done_status_submitted: WorkDoneStatus.SUBMITTED constant value
    
    Returns:
        float: Sum of submitted work done amounts for today
    """
    from app.models.model import WorkDoneSubmission

    total = (
        attendance_db.query(
            func.coalesce(func.sum(func.coalesce(WorkDoneSubmission.amount, 0)), 0)
        )
        .filter(
            and_(
                cast(WorkDoneSubmission.submitted_at, Date) == today,
                WorkDoneSubmission.status.in_([work_done_status_submitted]),
            )
        )
        .scalar()
    )
    return float(total or 0)


def fetch_completed_assignments_work_done_for_month(
    attendance_db: Session,
    today: date,
    first_day_of_month: date,
    work_status_completed: int,
    work_done_status_not_added: int,
    wsa_map: Dict[int, Any],
    work_sites_map: Dict[int, Any],
    po_type_map: Dict[int, Any],
    po_type_activity_map: Dict[int, Any],
    get_po_type_activity_amount_func: callable,
) -> float:
    """
    Fetch and calculate work done from completed assignments for this month.
    
    Args:
        attendance_db: Attendance database session
        today: Today's date
        first_day_of_month: First day of current month
        work_status_completed: WORK_STATUSES["COMPLETED"] constant value
        work_done_status_not_added: WorkDoneStatus.NOT_ADDED constant value
        wsa_map: WorkSiteActivity map (id -> WorkSiteActivity)
        work_sites_map: WorkSite map (id -> WorkSite)
        po_type_map: POType map
        po_type_activity_map: POTypeActivity map
        get_po_type_activity_amount_func: Function to get amount from POTypeActivity
    
    Returns:
        float: Total work done from completed assignments this month
    """
    from app.models.model import AssignWork

    # The Python loop below already discards any assignment whose work_id
    # isn't in ``wsa_map`` or whose work_site_id isn't in ``work_sites_map``.
    # Push those filters into SQL so we don't pull every COMPLETED assignment
    # in the org just to throw most of them away.
    wsa_ids = list(wsa_map.keys()) if wsa_map else []
    ws_ids = list(work_sites_map.keys()) if work_sites_map else []
    if not wsa_ids or not ws_ids:
        return 0.0

    month_completed_assignments = (
        attendance_db.query(AssignWork)
        .filter(
            and_(
                cast(AssignWork.completed_at, Date) >= first_day_of_month,
                cast(AssignWork.completed_at, Date) <= today,
                AssignWork.status == work_status_completed,
                or_(
                    AssignWork.wd_status == work_done_status_not_added,
                    AssignWork.wd_status.is_(None)
                ),
                AssignWork.work_site_id.in_(ws_ids),
                AssignWork.work_id.in_(wsa_ids),
            )
        )
        .all()
    )
    
    completed_sites_work_done_month = 0.0
    for assignment in month_completed_assignments:
        wsa = wsa_map.get(assignment.work_id)
        if wsa and assignment.work_site_id:
            work_site = work_sites_map.get(assignment.work_site_id)
            if work_site and work_site.purchase_order_id:
                amount = get_po_type_activity_amount_func(
                    po_id=work_site.purchase_order_id,
                    type_id=wsa.type_id,
                    activity_id=wsa.activity_id,
                    po_type_map=po_type_map,
                    po_type_activity_map=po_type_activity_map
                )
                if amount:
                    completed_sites_work_done_month += amount
    
    return completed_sites_work_done_month


def fetch_completed_assignments_work_done_for_today(
    attendance_db: Session,
    today: date,
    work_status_completed: int,
    work_done_status_not_added: int,
    wsa_map: Dict[int, Any],
    work_sites_map: Dict[int, Any],
    po_type_map: Dict[int, Any],
    po_type_activity_map: Dict[int, Any],
    get_po_type_activity_amount_func: callable,
) -> float:
    """
    Fetch and calculate work done from completed assignments for today.
    
    Args:
        attendance_db: Attendance database session
        today: Today's date
        work_status_completed: WORK_STATUSES["COMPLETED"] constant value
        work_done_status_not_added: WorkDoneStatus.NOT_ADDED constant value
        wsa_map: WorkSiteActivity map (id -> WorkSiteActivity)
        work_sites_map: WorkSite map (id -> WorkSite)
        po_type_map: POType map
        po_type_activity_map: POTypeActivity map
        get_po_type_activity_amount_func: Function to get amount from POTypeActivity
    
    Returns:
        float: Total work done from completed assignments today
    """
    from app.models.model import AssignWork

    # Mirror the scoping applied to the monthly fetcher above so we don't
    # pull every COMPLETED assignment in the org for the day.
    wsa_ids = list(wsa_map.keys()) if wsa_map else []
    ws_ids = list(work_sites_map.keys()) if work_sites_map else []
    if not wsa_ids or not ws_ids:
        return 0.0

    today_completed_assignments = (
        attendance_db.query(AssignWork)
        .filter(
            and_(
                cast(AssignWork.completed_at, Date) == today,
                AssignWork.status == work_status_completed,
                or_(
                    AssignWork.wd_status == work_done_status_not_added,
                    AssignWork.wd_status.is_(None)
                ),
                AssignWork.work_site_id.in_(ws_ids),
                AssignWork.work_id.in_(wsa_ids),
            )
        )
        .all()
    )
    
    completed_sites_work_done_today = 0.0
    for assignment in today_completed_assignments:
        wsa = wsa_map.get(assignment.work_id)
        if wsa and assignment.work_site_id:
            work_site = work_sites_map.get(assignment.work_site_id)
            if work_site and work_site.purchase_order_id:
                amount = get_po_type_activity_amount_func(
                    po_id=work_site.purchase_order_id,
                    type_id=wsa.type_id,
                    activity_id=wsa.activity_id,
                    po_type_map=po_type_map,
                    po_type_activity_map=po_type_activity_map
                )
                if amount:
                    completed_sites_work_done_today += amount
    
    return completed_sites_work_done_today
