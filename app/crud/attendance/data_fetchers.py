"""
Data fetchers for attendance-related operations.
Contains all database query functions for fetching work-related data.
"""

from sqlalchemy.orm import Session
from app.models.model import (
    AssignWork,
    Circle,
    WorkSite,
    WorkSiteActivity,
    Site,
    Project,
    Type,
)


def fetch_active_work_assignments(employee_ids: set, attendance_db: Session):
    """
    Fetch all active work assignments for given employees.

    Args:
        employee_ids (set): Set of employee IDs
        attendance_db (Session): Database session for attendance queries

    Returns:
        list: List of AssignWork objects
    """
    if not employee_ids:
        return []
    
    return (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.employee_id.in_(employee_ids),
            AssignWork.status == 1  # Active assignments
        )
        .all()
    )


def fetch_work_sites(work_site_ids: set, attendance_db: Session):
    """
    Fetch work sites by IDs.

    Args:
        work_site_ids (set): Set of work site IDs
        attendance_db (Session): Database session

    Returns:
        list: List of WorkSite objects
    """
    if not work_site_ids:
        return []
    
    return attendance_db.query(WorkSite).filter(WorkSite.id.in_(work_site_ids)).all()


def fetch_work_site_activities(work_activity_ids: set, attendance_db: Session):
    """
    Fetch work site activities by IDs.

    Args:
        work_activity_ids (set): Set of work activity IDs
        attendance_db (Session): Database session

    Returns:
        list: List of WorkSiteActivity objects
    """
    if not work_activity_ids:
        return []
    
    return (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_activity_ids))
        .all()
    )


def fetch_sites(site_ids: set, projects_db: Session):
    """
    Fetch sites by IDs from projects database.

    Args:
        site_ids (set): Set of site IDs
        projects_db (Session): Database session for projects

    Returns:
        list: List of Site objects
    """
    if not site_ids:
        return []
    
    return projects_db.query(Site).filter(Site.id.in_(site_ids)).all()


def fetch_projects(project_ids: set, projects_db: Session):
    """
    Fetch projects by IDs from projects database.

    Args:
        project_ids (set): Set of project IDs
        projects_db (Session): Database session for projects

    Returns:
        list: List of Project objects
    """
    if not project_ids:
        return []
    
    return projects_db.query(Project).filter(Project.id.in_(project_ids)).all()


def fetch_types(type_ids: set, projects_db: Session):
    """
    Fetch work types by IDs from projects database.

    Args:
        type_ids (set): Set of type IDs
        projects_db (Session): Database session for projects

    Returns:
        list: List of Type objects
    """
    if not type_ids:
        return []
    
    return projects_db.query(Type).filter(Type.id.in_(type_ids)).all()


def fetch_circles(circle_ids: set, projects_db: Session):
    """
    Fetch circles by IDs from projects database.

    Args:
        circle_ids (set): Set of circle IDs
        projects_db (Session): Database session for projects

    Returns:
        list: List of Circle objects
    """
    if not circle_ids:
        return []

    return projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()


def fetch_all_work_data_for_employees(
    employee_ids: set,
    attendance_db: Session,
    projects_db: Session,
):
    """
    Fetch all work-related data for given employees in an optimized way.
    This is the main fetcher function that orchestrates all the smaller fetchers.

    Args:
        employee_ids (set): Set of employee IDs
        attendance_db (Session): Database session for attendance queries
        projects_db (Session): Database session for projects queries

    Returns:
        dict: Dictionary containing all fetched data and mappings
    """
    # Fetch work assignments
    work_assignments = fetch_active_work_assignments(employee_ids, attendance_db)

    # Extract IDs for next level queries
    work_site_ids = {wa.work_site_id for wa in work_assignments}
    work_activity_ids = {wa.work_id for wa in work_assignments}

    # Fetch work sites
    work_sites = fetch_work_sites(work_site_ids, attendance_db)

    # Extract site and project IDs from work sites
    site_ids_from_work = {ws.site_id for ws in work_sites}
    project_ids_from_work = {ws.project_id for ws in work_sites}

    # Fetch work site activities
    work_site_activities = fetch_work_site_activities(work_activity_ids, attendance_db)

    # Extract type IDs from activities
    type_ids = {wsa.type_id for wsa in work_site_activities}

    # Fetch sites, projects, and types from projects_db
    sites = fetch_sites(site_ids_from_work, projects_db)
    projects = fetch_projects(project_ids_from_work, projects_db)
    types = fetch_types(type_ids, projects_db)

    # Circles are reached via Site.circle_id — do this AFTER sites are fetched
    # so we have the full set of circle_ids in one IN-query.
    circle_ids = {s.circle_id for s in sites if s.circle_id}
    circles = fetch_circles(circle_ids, projects_db)

    return {
        "work_assignments": work_assignments,
        "work_sites": work_sites,
        "work_site_activities": work_site_activities,
        "sites": sites,
        "projects": projects,
        "types": types,
        "circles": circles,
    }
