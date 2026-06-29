from datetime import date, datetime
import secrets

from sqlalchemy import func

from app.models.model import WorkProgress

STATUSES = {
    "OPEN": 1,
    "ACCEPTED": 2,
    "WIP": 3,
    "ACCESS ISSUE": 4,
    "COMPLETED": 5,
    "REVISIT": 6,
    "REJECTED": 7,
    "REASSIGNED": 8,  # Added for task reassignment
    "CANCELLED": 9,
}


def get_status_name(status_code):
    for name, code in STATUSES.items():
        if code == status_code:
            return name
    return "UNKNOWN"


def generate_team_id() -> str:
    """Human-readable team identifier: TEAM-YYYYMMDDHHMMSS-XXXXXX (UTC)."""
    return (
        f"TEAM-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-"
        f"{secrets.token_hex(3).upper()}"
    )

# Helper to compute global status for types
def compute_global_status(types_list):
    if not types_list:
        return "OPEN"
    statuses = [t["status"]["code"] for t in types_list]
    completed_code = STATUSES["COMPLETED"]
    open_code = STATUSES["OPEN"]
    # All completed
    if all(s == completed_code for s in statuses):
        return "COMPLETED"
    # All open
    if all(s == open_code for s in statuses):
        return "OPEN"
    # Mixed (some completed, some open/pending)
    return "OPEN"


def calculate_type_status_from_assignments(
    assignments, type_id, work_id_to_type_id=None
):
    """
    Given a list of AssignWork objects and a type_id,
    returns the status code for that type based on its activities.

    Note: This function calculates status for an employee's assigned type.
    """
    # Use mapping if provided, else fallback to .type_id
    relevant = []
    for a in assignments:
        aid = getattr(a, "type_id", None)
        if work_id_to_type_id is not None:
            aid = work_id_to_type_id.get(getattr(a, "work_id", None))
        if aid == type_id:
            relevant.append(a)
    if not relevant:
        return STATUSES["OPEN"]  # Default to OPEN if no assignments for this type

    statuses = set(a.status for a in relevant)

    if all(s == STATUSES["OPEN"] for s in statuses):
        return STATUSES["OPEN"]
    if all(s == STATUSES["ACCEPTED"] for s in statuses):
        return STATUSES["ACCEPTED"]
    if all(s == STATUSES["COMPLETED"] for s in statuses):
        return STATUSES["COMPLETED"]
    if all(s == STATUSES["REASSIGNED"] for s in statuses):
        return STATUSES["REASSIGNED"]
    if all(s == STATUSES["CANCELLED"] for s in statuses):
        return STATUSES["CANCELLED"]

    terminal_statuses = {
        STATUSES["COMPLETED"],
        STATUSES["CANCELLED"],
        STATUSES["REASSIGNED"],
    }
    if all(s in terminal_statuses for s in statuses):
        return STATUSES["COMPLETED"]

    if STATUSES["WIP"] in statuses:
        return STATUSES["WIP"]
    # If mixed (OPEN/ACCEPTED/COMPLETED), treat as WIP
    return STATUSES["WIP"]


def calculate_site_status_from_assignments(assignments, work_id_to_type_id=None):
    """
    Given a list of AssignWork objects for a site,
    returns the overall site status code based on all types.

    Note: This function calculates status for an employee's assigned site,
    not for global site status across all employees.
    """
    # Use mapping if provided, else fallback to .type_id
    type_ids = set()
    for a in assignments:
        tid = getattr(a, "type_id", None)
        if work_id_to_type_id is not None:
            tid = work_id_to_type_id.get(getattr(a, "work_id", None))
        if tid is not None:
            type_ids.add(tid)
    type_statuses = []
    for tid in type_ids:
        status = calculate_type_status_from_assignments(
            assignments, tid, work_id_to_type_id
        )
        if status is not None:
            type_statuses.append(status)

    if not type_statuses:
        return STATUSES["OPEN"]

    if all(s == STATUSES["OPEN"] for s in type_statuses):
        return STATUSES["OPEN"]
    if all(s == STATUSES["ACCEPTED"] for s in type_statuses):
        return STATUSES["ACCEPTED"]
    if all(s == STATUSES["COMPLETED"] for s in type_statuses):
        return STATUSES["COMPLETED"]
    if all(s == STATUSES["REASSIGNED"] for s in type_statuses):
        return STATUSES["REASSIGNED"]
    if all(s == STATUSES["CANCELLED"] for s in type_statuses):
        return STATUSES["CANCELLED"]

    # Treat all terminal statuses as COMPLETED at site level
    terminal_statuses = {
        STATUSES["COMPLETED"],
        STATUSES["CANCELLED"],
        STATUSES["REASSIGNED"],
    }
    if all(s in terminal_statuses for s in type_statuses):
        return STATUSES["COMPLETED"]

    if STATUSES["WIP"] in type_statuses:
        return STATUSES["WIP"]
    if STATUSES["OPEN"] in type_statuses:
        return STATUSES["OPEN"]
    # If mixed, treat as WIP
    return STATUSES["WIP"]


def get_started_today_sites(attendance_db, employee_id, work_site_to_assign_work_ids):
    """
    Returns a set of work_site_ids that have been started today by the employee.
    
    Args:
        work_site_to_assign_work_ids: Dict mapping work_site_id to set of AssignWork.id values
    
    Note: WorkProgress.work_id refers to AssignWork.id
    """
    assign_work_ids = {wid for wids in work_site_to_assign_work_ids.values() for wid in wids}
    if not assign_work_ids:
        return set()
    
    # Query WorkProgress where work_id (AssignWork.id) was started today
    started_today_assign_work_ids = set(
        wid
        for (wid,) in attendance_db.query(WorkProgress.work_id)
        .filter(
            WorkProgress.employee_id == employee_id,
            WorkProgress.work_id.in_(assign_work_ids),
            func.date(WorkProgress.started_at) == date.today(),
        )
        .all()
    )

    # Return work_site_ids that have any AssignWork started today
    return {
        ws_id
        for ws_id, wids in work_site_to_assign_work_ids.items()
        if wids & started_today_assign_work_ids
    }


def compute_can_restart(work_site_id, site_status_code, started_today_sites):
    # Return False if already started today OR if status is terminal
    if work_site_id in started_today_sites:
        return False
    if site_status_code in (STATUSES["COMPLETED"], STATUSES["CANCELLED"]):
        return False
    return True
