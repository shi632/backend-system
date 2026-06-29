"""
Reusable filter utilities for work done module
"""

import json
from typing import Dict, List, Optional

from sqlalchemy import and_, cast, Date
from sqlalchemy.orm import Session, Query

from app.crud.work_done.constants import WorkDoneStatus
from app.crud.work.helpers import STATUSES as WORK_STATUSES
from app.models.model import AssignWork, EmployeeJobDetail
from app.utils.utils import csv_filter, apply_numeric_filters_to_records


def parse_filter_json(filter_str: Optional[str]) -> Optional[Dict]:
    """
    Parse JSON filter string, return None if invalid or empty.
    
    Validates that the result is a dictionary for use with numeric filters.
    Reusable across all APIs that need JSON filter parsing.
    """
    if not filter_str:
        return None
    try:
        parsed = json.loads(filter_str)
        # Validate that the parsed result is a dictionary
        if not isinstance(parsed, dict):
            return None
        return parsed
    except (json.JSONDecodeError, TypeError):
        return None


def apply_date_filters(
    query: Query,
    column,
    from_date: Optional[Date] = None,
    to_date: Optional[Date] = None,
) -> Query:
    """
    Apply date range filters to a query.
    
    Reusable for any query that needs date filtering.
    """
    if from_date and to_date:
        query = query.filter(
            and_(
                cast(column, Date) >= from_date,
                cast(column, Date) <= to_date,
            )
        )
    return query


def apply_status_filter(query: Query, status_filter: Optional[str]) -> Query:
    """
    Apply status filter to query.
    
    Handles both single and comma-separated status values.
    Reusable across any query that filters by status.
    """
    if not status_filter:
        return query
    
    if "," in str(status_filter):
        status_values = [v.strip() for v in str(status_filter).split(",") if v.strip()]
        status_codes = []
        for v in status_values:
            try:
                status_codes.append(int(v))
            except ValueError:
                pass
        if status_codes:
            query = query.filter(AssignWork.status.in_(status_codes))
    else:
        try:
            status_code = int(status_filter)
            query = query.filter(AssignWork.status == status_code)
        except ValueError:
            pass
    
    return query


def apply_role_based_access(
    *,
    query: Query,
    user_role: str,
    user_id: int,
    employees_db: Session,
    page: int = 1,
    page_size: int = 10,
):
    """
    Apply role-based access control to query.
    
    Returns:
        Modified query, or SuccessResponse with empty data if user has no access
        
    Reusable across any API that needs RBAC filtering.
    """
    from app.crud.work_done.builders import build_empty_work_done_response
    
    if user_role.upper() in ("OPS", "ADMIN", "HR"):
        # Full access
        return query
    
    elif user_role.upper() == "PM":
        # Only records for employees reporting to this PM
        reporting_employees = (
            employees_db.query(EmployeeJobDetail.employee_id)
            .filter(EmployeeJobDetail.reporting_manager == user_id)
            .all()
        )
        reporting_ids = [row.employee_id for row in reporting_employees]
        
        if reporting_ids:
            query = query.filter(AssignWork.employee_id.in_(reporting_ids))
            return query
        else:
            # PM with no reports - return empty response
            return build_empty_work_done_response(page, page_size)
    
    return query


def apply_view_type_filter(records: List, view_type: str) -> List:
    """
    Filter records by view type.
    
    View types:
    - all: Show all records
    - completed: Show completed sites that are still in draft for work done
                 (wd_status = IN_DRAFT). Sites whose work done has already been
                 SUBMITTED are excluded — those belong to /wd/submission/all.
                 Nested assignee/type/activity lists are pruned in-place to only
                 those matching activities, and the unassigned list is dropped.
    - pending: Show sites whose overall site status is WIP (work in progress).
               Site status is computed via
               `calculate_site_status_from_assignments` from the work module,
               which is the same source used to populate `record.status`.
               All activities are returned with their existing statuses; no
               per-activity pruning is performed.
    - unassigned: Show sites that have at least one unassigned activity. For
                  those sites, both `assignee` and `unassigned` arrays are
                  returned as-is (no per-activity pruning), so any assigned
                  activities on those sites also surface alongside the
                  unassigned ones.
    
    Reusable for any list of work site records.
    """
    if not view_type or view_type.lower() == "all":
        return records
    
    if view_type.lower() == "completed":
        completed_code = WORK_STATUSES["COMPLETED"]
        in_draft_code = WorkDoneStatus.IN_DRAFT
        filtered: List = []
        for record in records:
            if record.status.code != completed_code:
                continue
            new_assignees = []
            for assignee in record.assignee or []:
                new_types = []
                for type_obj in assignee.type or []:
                    matching_activities = [
                        act for act in (type_obj.activities or [])
                        if act.status is not None
                        and act.status.code == completed_code
                        and act.work_done is not None
                        and act.work_done.status is not None
                        and act.work_done.status.code == in_draft_code
                    ]
                    if matching_activities:
                        type_obj.activities = matching_activities
                        new_types.append(type_obj)
                if new_types:
                    assignee.type = new_types
                    new_assignees.append(assignee)
            if new_assignees:
                record.assignee = new_assignees
                # Unassigned activities cannot be "in draft" for a work done
                # submission (no assignee), so drop them from this view.
                record.unassigned = []
                filtered.append(record)
        return filtered
    
    elif view_type.lower() == "pending":
        # record.status.code is populated upstream by
        # app.crud.work.helpers.calculate_site_status_from_assignments
        # (same helper the work module uses), so comparing to WIP here is
        # equivalent to recomputing site status from raw assignments.
        wip_code = WORK_STATUSES["WIP"]
        return [r for r in records if r.status.code == wip_code]
    
    elif view_type.lower() == "unassigned":
        # Gate sites on having unassigned activities; keep `assignee` as-is so
        # any assigned activities on those sites surface alongside.
        return [
            r for r in records
            if r.unassigned and len(r.unassigned) > 0
        ]
    
    # Invalid view type, show all
    return records


def apply_all_numeric_filters(
    records: List,
    filters: Dict[str, Optional[str]],
) -> List:
    """
    Apply all numeric filters to records.
    
    Args:
        records: List of records to filter
        filters: Dictionary with filter names and JSON strings
                 e.g., {"work_done_filter": '{"operator":"gte","value":100}', ...}
    
    Returns:
        Filtered list of records
        
    Reusable across any API that needs numeric filtering.
    """
    filter_mappings = {
        "work_done_filter": "work_done",
        "salary_filter": "total_salary_cost",
        "total_cost_filter": "total_cost",
        "transport_filter": "transport",
        "material_filter": "material",
        "misc_filter": "misc",
        "claims_filter": "claims",
        "net_value_filter": "net_value",
        "visit_no_filter": "visit_no",  # Key is visit_no_filter (internal), maps to visit_no field
    }
    
    for filter_name, field_path in filter_mappings.items():
        filter_str = filters.get(filter_name)
        if filter_str:
            filter_params = parse_filter_json(filter_str)
            if filter_params:
                records = apply_numeric_filters_to_records(records, field_path, filter_params)
    
    return records


def apply_work_site_date_range_filter(
    query: Query,
    attendance_db: Session,
    start_date: Optional[Date] = None,
    end_date: Optional[Date] = None,
) -> Query:
    """
    Apply work site start/end date filters based on work progress date ranges.
    
    Logic:
    - start_date only: Match sites where MIN(work dates) == start_date
    - end_date only: Match sites where MAX(work dates) == end_date
    - Both dates: Match sites where MIN >= start_date AND MAX <= end_date (range)
    
    Args:
        query: Base SQLAlchemy query containing WorkSite
        attendance_db: Attendance database session
        start_date: Filter by site's earliest work date
        end_date: Filter by site's latest work date
    
    Returns:
        Modified query with date range filters applied
        
    Reusable across all work done APIs that need date range filtering.
    Single source of truth for consistent date filtering behavior.
    """
    from sqlalchemy import func
    from app.models.model import WorkSite, WorkProgress
    
    if start_date and end_date:
        # Both dates provided: filter sites with work dates within range
        # Match sites where MIN(started_at) >= start_date AND MAX(ended_at/started_at) <= end_date
        sites_in_range = (
            attendance_db.query(WorkProgress.work_site_id)
            .filter(WorkProgress.started_at.isnot(None))
            .group_by(WorkProgress.work_site_id)
            .having(
                and_(
                    func.min(cast(WorkProgress.started_at, Date)) >= start_date,
                    func.max(
                        func.coalesce(
                            cast(WorkProgress.ended_at, Date),
                            cast(WorkProgress.started_at, Date)
                        )
                    ) <= end_date
                )
            )
            .subquery()
        )
        query = query.filter(
            WorkSite.id.in_(
                attendance_db.query(sites_in_range.c.work_site_id)
            )
        )
    elif start_date:
        # Only start_date provided: filter sites where MIN(started_at) == start_date
        # This matches sites whose overall start date equals the filter
        sites_with_exact_start = (
            attendance_db.query(WorkProgress.work_site_id)
            .filter(WorkProgress.started_at.isnot(None))
            .group_by(WorkProgress.work_site_id)
            .having(func.min(cast(WorkProgress.started_at, Date)) == start_date)
            .subquery()
        )
        query = query.filter(
            WorkSite.id.in_(
                attendance_db.query(sites_with_exact_start.c.work_site_id)
            )
        )
    elif end_date:
        # Only end_date provided: filter sites where MAX(ended_at/started_at) == end_date
        # This matches sites whose overall end date equals the filter
        sites_with_exact_end = (
            attendance_db.query(WorkProgress.work_site_id)
            .filter(WorkProgress.started_at.isnot(None))
            .group_by(WorkProgress.work_site_id)
            .having(
                func.max(
                    func.coalesce(
                        cast(WorkProgress.ended_at, Date),
                        cast(WorkProgress.started_at, Date)
                    )
                ) == end_date
            )
            .subquery()
        )
        query = query.filter(
            WorkSite.id.in_(
                attendance_db.query(sites_with_exact_end.c.work_site_id)
            )
        )
    
    return query
