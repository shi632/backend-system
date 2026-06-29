"""
Attendance CRUD operations.
Organized into:
- data_fetchers.py: All database queries
- builders.py: All response schemas and builders
- attendance.py: Main attendance operations
"""

from app.crud.attendance.data_fetchers import fetch_all_work_data_for_employees
from app.crud.attendance.builders import (
    build_work_data_maps,
    build_work_info_for_employee,
    WorkInfoSchema,
    SiteInfoSchema,
    ProjectInfoSchema,
    ActivityInfoSchema,
)

__all__ = [
    "fetch_all_work_data_for_employees",
    "build_work_data_maps",
    "build_work_info_for_employee",
    "WorkInfoSchema",
    "SiteInfoSchema",
    "ProjectInfoSchema",
    "ActivityInfoSchema",
]
