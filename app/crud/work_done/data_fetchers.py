"""
Reusable data fetching functions for work done module
"""

from typing import Dict, List, Set
from sqlalchemy.orm import Session

from app.models.model import (
    Activity,
    AssignWork,
    Circle,
    ClaimSite,
    Disbursement,
    Employee,
    EmployeeJobDetail,
    POType,
    POTypeActivity,
    Project,
    PurchaseOrder,
    Site,
    Type,
    WorkSite,
    WorkSiteActivity,
)


def fetch_reference_data(
    *,
    projects_db: Session,
    type_ids: Set[int],
    activity_ids: Set[int],
    project_ids: Set[int],
    site_ids: Set[int],
    circle_ids: Set[int],
    po_ids: Set[int],
) -> Dict:
    """
    Fetch all reference data in batch to minimize database queries.
    
    This is a reusable function that can be used across different APIs.
    
    Returns:
        Dictionary containing all reference data maps
    """
    # Fetch Types and Activities
    types = projects_db.query(Type).filter(Type.id.in_(type_ids)).all() if type_ids else []
    activities = projects_db.query(Activity).filter(Activity.id.in_(activity_ids)).all() if activity_ids else []
    
    # Fetch Projects, Sites, Circles, POs
    projects = projects_db.query(Project).filter(Project.id.in_(project_ids)).all() if project_ids else []
    sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all() if site_ids else []
    circles = projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all() if circle_ids else []
    pos = projects_db.query(PurchaseOrder).filter(PurchaseOrder.id.in_(po_ids)).all() if po_ids else []
    
    # Fetch POTypes
    po_types = []
    if po_ids and type_ids:
        po_types = (
            projects_db.query(POType)
            .filter(
                POType.purchase_order_id.in_(po_ids),
                POType.type_id.in_(type_ids),
            )
            .all()
        )
    
    # Fetch POTypeActivities
    po_type_ids = [pt.id for pt in po_types]
    po_type_activities = []
    if po_type_ids and activity_ids:
        po_type_activities = (
            projects_db.query(POTypeActivity)
            .filter(
                POTypeActivity.po_type_id.in_(po_type_ids),
                POTypeActivity.activity_id.in_(activity_ids),
            )
            .all()
        )
    
    return {
        "types_map": {t.id: t for t in types},
        "activities_map": {a.id: a for a in activities},
        "projects_map": {p.id: p for p in projects},
        "sites_map": {s.id: s for s in sites},
        "circles_map": {c.id: c for c in circles},
        "pos_map": {po.id: po for po in pos},
        "po_type_map": {(pt.purchase_order_id, pt.type_id): pt for pt in po_types},
        "po_type_activity_map": {(pta.po_type_id, pta.activity_id): pta for pta in po_type_activities},
    }


def fetch_employees_data(
    *,
    employees_db: Session,
    employee_ids: Set[int],
    fetch_managers: bool = True,
) -> Dict:
    """
    Fetch employees and their reporting managers.
    
    Reusable across any API that needs employee data.
    
    Returns:
        Dictionary with employee_map, manager_map, employee_to_manager mapping
    """
    # Fetch employees
    employees = (
        employees_db.query(Employee)
        .filter(Employee.employee_id.in_(employee_ids))
        .all()
    ) if employee_ids else []
    
    employee_map = {emp.employee_id: emp for emp in employees}
    
    # Get reporting managers
    employee_to_manager = {}
    manager_map = {}
    
    if fetch_managers and employee_ids:
        job_details = (
            employees_db.query(EmployeeJobDetail)
            .filter(EmployeeJobDetail.employee_id.in_(employee_ids))
            .all()
        )
        employee_to_manager = {
            jd.employee_id: jd.reporting_manager 
            for jd in job_details 
            if jd.reporting_manager
        }
        
        # Fetch managers
        manager_ids = set(employee_to_manager.values())
        if manager_ids:
            managers = (
                employees_db.query(Employee)
                .filter(Employee.employee_id.in_(manager_ids))
                .all()
            )
            manager_map = {mgr.employee_id: mgr for mgr in managers}
    
    return {
        "employee_map": employee_map,
        "manager_map": manager_map,
        "employee_to_manager": employee_to_manager,
    }


def fetch_work_site_activities(
    *,
    attendance_db: Session,
    work_site_ids: List[int],
) -> Dict:
    """
    Fetch work site activities and create useful mappings.
    
    Returns:
        Dictionary with activities list, map, and groupings
    """
    work_site_activities = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.work_site_id.in_(work_site_ids))
        .all()
    ) if work_site_ids else []
    
    wsa_map = {wsa.id: wsa for wsa in work_site_activities}
    
    # Group by work_site_id
    from collections import defaultdict
    site_to_wsas = defaultdict(list)
    for wsa in work_site_activities:
        site_to_wsas[wsa.work_site_id].append(wsa)
    
    # Create work_id to type_id mapping
    work_id_to_type_id = {wsa.id: wsa.type_id for wsa in work_site_activities}
    
    return {
        "work_site_activities": work_site_activities,
        "wsa_map": wsa_map,
        "site_to_wsas": site_to_wsas,
        "work_id_to_type_id": work_id_to_type_id,
    }


def fetch_assignments(
    *,
    attendance_db: Session,
    work_site_ids: List[int],
    work_site_activity_ids: List[int],
    from_date = None,
    to_date = None,
) -> Dict:
    """
    Fetch assignments with optional date filtering.
    
    Reusable function for any API needing assignment data.
    
    Returns:
        Dictionary with assignments and useful groupings
    """
    from sqlalchemy import and_, cast, Date
    from collections import defaultdict
    
    query = attendance_db.query(AssignWork).filter(
        AssignWork.work_site_id.in_(work_site_ids),
        AssignWork.work_id.in_(work_site_activity_ids),
    ) if work_site_ids and work_site_activity_ids else attendance_db.query(AssignWork).filter(False)
    
    # Push the date filter into SQL so we don't materialize every assignment
    # at the requested sites just to throw most of them away in Python.
    # Using ``cast(created_at, Date)`` preserves the original inclusive
    # semantics (whole-day boundaries) that the previous Python loop used.
    if from_date and to_date:
        query = query.filter(
            and_(
                cast(AssignWork.created_at, Date) >= from_date,
                cast(AssignWork.created_at, Date) <= to_date,
            )
        )
    
    assignments = query.all()
    
    # Group assignments by work_site_id, employee_id
    site_employee_assignments: Dict[tuple, List[AssignWork]] = defaultdict(list)
    assigned_wsa_ids: Set[int] = set()
    employee_ids: Set[int] = set()
    assigned_by_ids: Set[int] = set()
    
    for assignment in assignments:
        key = (assignment.work_site_id, assignment.employee_id)
        site_employee_assignments[key].append(assignment)
        assigned_wsa_ids.add(assignment.work_id)
        employee_ids.add(assignment.employee_id)
        if assignment.assigned_by:
            assigned_by_ids.add(assignment.assigned_by)
    
    return {
        "assignments": assignments,
        "site_employee_assignments": site_employee_assignments,
        "assigned_wsa_ids": assigned_wsa_ids,
        "employee_ids": employee_ids,
        "assigned_by_ids": assigned_by_ids,
    }


def fetch_claims_disbursement_data(
    *,
    reimbursement_db: Session,
    attendance_db: Session,
    work_site_ids: List[int],
) -> Dict:
    """
    Fetch claims disbursement data for work sites.
    
    Handles the case where work_site_id is null in claim_sites table
    by matching with WorkSite(purchase_order_id, project_id, site_id).
    
    Args:
        reimbursement_db: Reimbursement database session
        attendance_db: Attendance database session
        work_site_ids: List of work site IDs to fetch claims for
        
    Returns:
        Dictionary with:
        - work_site_claims_map: Dict[work_site_id, {claimed_amount, disbursed_amount}]
        - employee_site_claims_map: Dict[(work_site_id, employee_id), {claimed_amount, disbursed_amount}]
    """
    from collections import defaultdict
    
    if not work_site_ids:
        return {
            "work_site_claims_map": {},
            "employee_site_claims_map": {},
        }
    
    # First, fetch all WorkSite records to get their (po, project, site) identifiers
    work_sites = (
        attendance_db.query(WorkSite)
        .filter(WorkSite.id.in_(work_site_ids))
        .all()
    )
    
    # Create mappings for work_site resolution
    # Map: work_site_id -> (purchase_order_id, project_id, site_id)
    work_site_identifiers = {
        ws.id: (ws.purchase_order_id, ws.project_id, ws.site_id)
        for ws in work_sites
    }
    
    # Map: (purchase_order_id, project_id, site_id) -> work_site_id
    identifier_to_work_site = {
        (ws.purchase_order_id, ws.project_id, ws.site_id): ws.id
        for ws in work_sites
    }
    
    # Query disbursements with claim_sites
    # We need to join: Disbursement -> Claims -> ClaimSite
    from sqlalchemy import and_ as _and, or_ as _or, tuple_ as _tuple
    from app.models.model import Claims

    # Scope the SELECT to only the work_sites we care about. ClaimSite rows
    # may either reference the work_site directly (work_site_id IS NOT NULL)
    # or reference it indirectly via (purchase_order_id, project_id, site_id).
    # Build both predicates so the DB does the narrowing instead of loading
    # the entire reimbursement table into Python.
    ws_id_list = list(work_site_ids)
    identifier_tuples = list({
        (po, proj, site)
        for (po, proj, site) in work_site_identifiers.values()
        if po is not None and proj is not None and site is not None
    })

    scope_clauses = [ClaimSite.work_site_id.in_(ws_id_list)]
    if identifier_tuples:
        scope_clauses.append(
            _and(
                ClaimSite.work_site_id.is_(None),
                _tuple(
                    ClaimSite.purchase_order_id,
                    ClaimSite.project_id,
                    ClaimSite.site_id,
                ).in_(identifier_tuples),
            )
        )

    disbursements_query = (
        reimbursement_db.query(
            Disbursement.id.label('disbursement_id'),
            Disbursement.claim_id,
            Disbursement.employee_id,
            Disbursement.amount_claimed,
            Disbursement.amount_disbursed,
            ClaimSite.work_site_id,
            ClaimSite.purchase_order_id,
            ClaimSite.project_id,
            ClaimSite.site_id,
            ClaimSite.amount_site,
        )
        .join(Claims, Claims.id == Disbursement.claim_id)
        .join(ClaimSite, ClaimSite.claim_id == Claims.id)
        .filter(_or(*scope_clauses))
    )

    disbursements_data = disbursements_query.all()
    
    # Process disbursements and resolve work_site_id
    work_site_claims_map = defaultdict(lambda: {"claimed_amount": 0.0, "disbursed_amount": 0.0})
    employee_site_claims_map = defaultdict(lambda: {"claimed_amount": 0.0, "disbursed_amount": 0.0})
    
    for row in disbursements_data:
        # Determine the actual work_site_id
        actual_work_site_id = row.work_site_id
        
        # If work_site_id is null, resolve it from (po, project, site)
        if actual_work_site_id is None:
            identifier = (row.purchase_order_id, row.project_id, row.site_id)
            actual_work_site_id = identifier_to_work_site.get(identifier)
        
        # Only process if we found a matching work_site_id
        if actual_work_site_id and actual_work_site_id in work_site_ids:
            # Use amount_site from ClaimSite if available and non-zero
            # Otherwise use full disbursement amount
            if row.amount_site is not None and row.amount_site > 0:
                claimed_amt = row.amount_site
                disbursed_amt = row.amount_site
            else:
                claimed_amt = row.amount_claimed or 0.0
                disbursed_amt = row.amount_disbursed or 0.0
            
            # Aggregate by work_site_id
            work_site_claims_map[actual_work_site_id]["claimed_amount"] += claimed_amt
            work_site_claims_map[actual_work_site_id]["disbursed_amount"] += disbursed_amt
            
            # Aggregate by (work_site_id, employee_id)
            key = (actual_work_site_id, row.employee_id)
            employee_site_claims_map[key]["claimed_amount"] += claimed_amt
            employee_site_claims_map[key]["disbursed_amount"] += disbursed_amt

    
    return {
        "work_site_claims_map": dict(work_site_claims_map),
        "employee_site_claims_map": dict(employee_site_claims_map),
    }
