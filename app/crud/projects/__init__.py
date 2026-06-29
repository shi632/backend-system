"""
Projects CRUD package.

The main project-entity CRUD lives in `project.py`. Zoho sync lives under
the `zoho/` subpackage. This `__init__` re-exports the public functions so
existing callers can continue using `from app.crud.projects import ...`.
"""

from app.crud.projects.project import (
    assign_circles_to_project,
    assign_client_to_project,
    build_project_response,
    create_project,
    delete_project,
    fetch_project_circles,
    get_all_projects,
    get_associated_site,
    get_client_details,
    get_project_by_id,
    get_projects_by_client_id,
    update_project,
)

__all__ = [
    "assign_circles_to_project",
    "assign_client_to_project",
    "build_project_response",
    "create_project",
    "delete_project",
    "fetch_project_circles",
    "get_all_projects",
    "get_associated_site",
    "get_client_details",
    "get_project_by_id",
    "get_projects_by_client_id",
    "update_project",
]
