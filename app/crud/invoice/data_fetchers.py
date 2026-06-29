"""
Data fetching utilities for Invoice API
"""
from typing import Dict, List, Optional, Set

from sqlalchemy.orm import Session

from app.models.model import (
    Activity,
    AssignWork,
    Circle,
    Client,
    Employee,
    Project,
    PurchaseOrder,
    Site,
    Type,
    WCCSubmission,
    WorkDoneSubmission,
    WorkSiteActivity,
)


def fetch_po_data(
    *,
    projects_db: Session,
    po_id: int
) -> Dict:
    """
    Fetch purchase order with related data.
    
    Args:
        projects_db: Projects database session
        po_id: Purchase order ID
        
    Returns:
        Dict with PO and related reference data
    """
    po = projects_db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    
    if not po:
        return {
            'po': None,
            'project': None,
            'client': None,
        }
    
    project = None
    client = None
    
    if po.project_id:
        project = projects_db.query(Project).filter(Project.id == po.project_id).first()
        
        if project and project.client_id:
            client = projects_db.query(Client).filter(Client.id == project.client_id).first()
    
    return {
        'po': po,
        'project': project,
        'client': client,
    }


def fetch_sites_data(
    *,
    projects_db: Session,
    site_ids: Set[int]
) -> Dict[int, Site]:
    """
    Fetch sites data.
    
    Args:
        projects_db: Projects database session
        site_ids: Set of site IDs
        
    Returns:
        Dict mapping site_id -> Site object
    """
    if not site_ids:
        return {}
    
    sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    return {site.id: site for site in sites}


def fetch_circles_data(
    *,
    projects_db: Session,
    circle_ids: Set[int]
) -> Dict[int, Circle]:
    """
    Fetch circles data.
    
    Args:
        projects_db: Projects database session
        circle_ids: Set of circle IDs
        
    Returns:
        Dict mapping circle_id -> Circle object
    """
    if not circle_ids:
        return {}
    
    circles = projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    return {circle.id: circle for circle in circles}


def fetch_projects_data(
    *,
    projects_db: Session,
    project_ids: Set[int]
) -> Dict[int, Project]:
    """
    Fetch projects data.
    
    Args:
        projects_db: Projects database session
        project_ids: Set of project IDs
        
    Returns:
        Dict mapping project_id -> Project object
    """
    if not project_ids:
        return {}
    
    projects = projects_db.query(Project).filter(Project.id.in_(project_ids)).all()
    return {project.id: project for project in projects}


def fetch_clients_data(
    *,
    projects_db: Session,
    client_ids: Set[int]
) -> Dict[int, Client]:
    """
    Fetch clients data.
    
    Args:
        projects_db: Projects database session
        client_ids: Set of client IDs
        
    Returns:
        Dict mapping client_id -> Client object
    """
    if not client_ids:
        return {}
    
    clients = projects_db.query(Client).filter(Client.id.in_(client_ids)).all()
    return {client.id: client for client in clients}


def fetch_employees_data(
    *,
    employees_db: Session,
    employee_ids: Set[int]
) -> Dict[int, Employee]:
    """
    Fetch employees data.
    
    Args:
        employees_db: Employees database session
        employee_ids: Set of employee IDs
        
    Returns:
        Dict mapping employee_id -> Employee object
    """
    if not employee_ids:
        return {}
    
    employees = employees_db.query(Employee).filter(Employee.employee_id.in_(employee_ids)).all()
    return {emp.employee_id: emp for emp in employees}


def fetch_types_activities_data(
    *,
    projects_db: Session,
    type_ids: Set[int],
    activity_ids: Set[int]
) -> tuple[Dict[int, Type], Dict[int, Activity]]:
    """
    Fetch types and activities data.
    
    Args:
        projects_db: Projects database session
        type_ids: Set of type IDs
        activity_ids: Set of activity IDs
        
    Returns:
        Tuple of (types_dict, activities_dict)
    """
    types_dict = {}
    activities_dict = {}
    
    if type_ids:
        types = projects_db.query(Type).filter(Type.id.in_(type_ids)).all()
        types_dict = {t.id: t for t in types}
    
    if activity_ids:
        activities = projects_db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
        activities_dict = {a.id: a for a in activities}
    
    return types_dict, activities_dict


def fetch_pm_assignments(
    *,
    attendance_db: Session,
    work_site_ids: List[int]
) -> Dict[int, int]:
    """
    Fetch PM assignments for work sites.
    
    Args:
        attendance_db: Attendance database session
        work_site_ids: List of work site IDs
        
    Returns:
        Dict mapping work_site_id -> assigned_by (PM employee_id)
    """
    if not work_site_ids:
        return {}
    
    pm_assignments = (
        attendance_db.query(
            AssignWork.work_site_id,
            AssignWork.assigned_by,
        )
        .filter(AssignWork.work_site_id.in_(work_site_ids))
        .distinct(AssignWork.work_site_id)
        .all()
    )
    
    return {ws_id: assigned_by for ws_id, assigned_by in pm_assignments}


def fetch_wcc_status_for_worksites(
    *,
    attendance_db: Session,
    work_site_ids: List[int]
) -> Dict[int, int]:
    """
    Fetch max WCC status for each work site.
    
    Args:
        attendance_db: Attendance database session
        work_site_ids: List of work site IDs
        
    Returns:
        Dict mapping work_site_id -> max_wcc_status
    """
    if not work_site_ids:
        return {}
    
    from sqlalchemy import func
    
    wcc_status_results = (
        attendance_db.query(
            WCCSubmission.work_site_id,
            func.max(WCCSubmission.wcc_status).label("max_wcc_status"),
        )
        .filter(WCCSubmission.work_site_id.in_(work_site_ids))
        .group_by(WCCSubmission.work_site_id)
        .all()
    )
    
    return {ws_id: max_status for ws_id, max_status in wcc_status_results}


def fetch_work_site_activities(
    *,
    attendance_db: Session,
    work_site_ids: List[int]
) -> List[WorkSiteActivity]:
    """
    Fetch work site activities.
    
    Args:
        attendance_db: Attendance database session
        work_site_ids: List of work site IDs
        
    Returns:
        List of WorkSiteActivity objects
    """
    if not work_site_ids:
        return []
    
    return (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.work_site_id.in_(work_site_ids))
        .all()
    )


def fetch_assignments_with_details(
    *,
    attendance_db: Session,
    work_site_id: int
) -> List[tuple]:
    """
    Fetch assignments with WorkSiteActivity, WorkDone, and WCC for a work site.
    
    Args:
        attendance_db: Attendance database session
        work_site_id: Work site ID
        
    Returns:
        List of tuples (AssignWork, WorkSiteActivity, WorkDoneSubmission, WCCSubmission)
    """
    return (
        attendance_db.query(
            AssignWork,
            WorkSiteActivity,
            WorkDoneSubmission,
            WCCSubmission
        )
        .join(WorkSiteActivity, WorkSiteActivity.id == AssignWork.work_id)
        .outerjoin(
            WorkDoneSubmission,
            WorkDoneSubmission.work_assignment_id == AssignWork.id
        )
        .outerjoin(
            WCCSubmission,
            WCCSubmission.work_assignment_id == AssignWork.id
        )
        .filter(AssignWork.work_site_id == work_site_id)
        .all()
    )
