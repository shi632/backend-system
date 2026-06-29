"""
Builders for attendance-related response objects.
Contains all functions for building response schemas and structures.
"""

from typing import Optional
from app.schemas.attendance import (
    SiteInfoSchema,
    ProjectInfoSchema,
    CircleInfoSchema,
    ActivityInfoSchema,
    WorkInfoSchema,
)


def build_employee_work_map(work_assignments: list) -> dict:
    """
    Build a mapping of employee_id to their work assignment.

    Args:
        work_assignments (list): List of AssignWork objects

    Returns:
        dict: Mapping of employee_id -> work_assignment
    """
    employee_work_map = {}
    for wa in work_assignments:
        if wa.employee_id not in employee_work_map:
            employee_work_map[wa.employee_id] = wa
    return employee_work_map


def build_work_site_map(work_sites: list) -> dict:
    """
    Build a mapping of work_site_id to WorkSite object.

    Args:
        work_sites (list): List of WorkSite objects

    Returns:
        dict: Mapping of work_site_id -> work_site
    """
    return {ws.id: ws for ws in work_sites}


def build_work_site_activity_map(work_site_activities: list) -> dict:
    """
    Build a mapping of work_activity_id to WorkSiteActivity object.

    Args:
        work_site_activities (list): List of WorkSiteActivity objects

    Returns:
        dict: Mapping of work_activity_id -> work_site_activity
    """
    return {wsa.id: wsa for wsa in work_site_activities}


def build_site_map(sites: list) -> dict:
    """
    Build a mapping of site_id to Site object.

    Args:
        sites (list): List of Site objects

    Returns:
        dict: Mapping of site_id -> site
    """
    return {s.id: s for s in sites}


def build_project_map(projects: list) -> dict:
    """
    Build a mapping of project_id to Project object.

    Args:
        projects (list): List of Project objects

    Returns:
        dict: Mapping of project_id -> project
    """
    return {p.id: p for p in projects}


def build_type_map(types: list) -> dict:
    """
    Build a mapping of type_id to Type object.

    Args:
        types (list): List of Type objects

    Returns:
        dict: Mapping of type_id -> type
    """
    return {t.id: t for t in types}


def build_circle_map(circles: list) -> dict:
    """
    Build a mapping of circle_id to Circle object.

    Args:
        circles (list): List of Circle objects

    Returns:
        dict: Mapping of circle_id -> circle
    """
    return {c.id: c for c in circles}


def build_work_data_maps(fetched_data: dict) -> dict:
    """
    Build all necessary mappings from fetched data.

    Args:
        fetched_data (dict): Dictionary containing all fetched data from fetch_all_work_data_for_employees

    Returns:
        dict: Dictionary containing all necessary maps for building work info
    """
    return {
        "employee_work_map": build_employee_work_map(fetched_data["work_assignments"]),
        "work_site_map": build_work_site_map(fetched_data["work_sites"]),
        "work_site_activity_map": build_work_site_activity_map(
            fetched_data["work_site_activities"]
        ),
        "site_map": build_site_map(fetched_data["sites"]),
        "project_map": build_project_map(fetched_data["projects"]),
        "type_map": build_type_map(fetched_data["types"]),
        # `circles` is a new key — default to [] so older callers that don't
        # populate it (if any) don't blow up the dict access below.
        "circle_map": build_circle_map(fetched_data.get("circles", []) or []),
    }


def build_site_info(site) -> Optional[SiteInfoSchema]:
    """
    Build SiteInfoSchema from Site object.

    Args:
        site: Site object or None

    Returns:
        SiteInfoSchema or None
    """
    if not site:
        return None
    
    return SiteInfoSchema(
        id=site.id,
        name=site.name,
    )


def build_project_info(project) -> Optional[ProjectInfoSchema]:
    """
    Build ProjectInfoSchema from Project object.

    Args:
        project: Project object or None

    Returns:
        ProjectInfoSchema or None
    """
    if not project:
        return None
    
    return ProjectInfoSchema(
        id=project.id,
        name=project.name,
    )


def build_circle_info(circle) -> Optional[CircleInfoSchema]:
    """
    Build CircleInfoSchema from Circle object.

    Args:
        circle: Circle object or None

    Returns:
        CircleInfoSchema or None
    """
    if not circle:
        return None

    return CircleInfoSchema(
        id=circle.id,
        code=circle.code,
        name=circle.name,
    )


def build_activity_info(work_site_activity, type_obj) -> Optional[ActivityInfoSchema]:
    """
    Build ActivityInfoSchema from WorkSiteActivity and Type objects.

    Args:
        work_site_activity: WorkSiteActivity object or None
        type_obj: Type object or None

    Returns:
        ActivityInfoSchema or None
    """
    if not work_site_activity:
        return None
    
    return ActivityInfoSchema(
        type_id=work_site_activity.type_id,
        type_name=type_obj.name if type_obj else None,
    )


def build_work_info_for_employee(employee_id: int, work_data_maps: dict) -> WorkInfoSchema:
    """
    Build complete work information for a single employee.

    Args:
        employee_id (int): Employee ID to build info for
        work_data_maps (dict): Dictionary containing all necessary maps

    Returns:
        WorkInfoSchema: Complete work information
    """
    site_info = None
    project_info = None
    circle_info = None
    activity_info = None
    activity_status = None

    # Get work assignment for this employee
    work_assignment = work_data_maps["employee_work_map"].get(employee_id)

    if work_assignment:
        # Get work site
        work_site = work_data_maps["work_site_map"].get(work_assignment.work_site_id)

        if work_site:
            # Build site and project info
            site = work_data_maps["site_map"].get(work_site.site_id)
            project = work_data_maps["project_map"].get(work_site.project_id)

            site_info = build_site_info(site)
            project_info = build_project_info(project)

            # Circle comes from the Site — every Site has a non-null
            # circle_id, so this populates whenever the site itself does.
            if site is not None:
                circle = work_data_maps.get("circle_map", {}).get(site.circle_id)
                circle_info = build_circle_info(circle)

        # Get work site activity
        work_site_activity = work_data_maps["work_site_activity_map"].get(
            work_assignment.work_id
        )

        if work_site_activity:
            # Get type object
            type_obj = work_data_maps["type_map"].get(work_site_activity.type_id)
            
            # Build activity info
            activity_info = build_activity_info(work_site_activity, type_obj)
            activity_status = work_site_activity.status

    return WorkInfoSchema(
        site=site_info,
        project=project_info,
        circle=circle_info,
        activity=activity_info,
        activity_status=activity_status,
    )
