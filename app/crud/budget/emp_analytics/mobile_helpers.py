"""Pure helpers for the mobile dashboard endpoints.

Side-effect-free (no DB, no I/O): status bucketing and small request
helpers shared by `get_my_targets` / `get_my_projects`. The DB fetchers
live in `_fetchers.py` and the KPI builders in `_kpi_blocks.py`.
"""

# 3-state badge values + thresholds (on the sites achievement percentage).
ABOVE_TARGET = "above_target"
ON_TRACK = "on_track"
UNDER_TARGET = "under_target"
_ON_TRACK_PERCENT = 80.0
_ABOVE_TARGET_PERCENT = 100.0


def classify_status(sites_pct: float) -> str:
    """Bucket a sites achievement percentage into the 3-state badge."""
    if sites_pct >= _ABOVE_TARGET_PERCENT:
        return ABOVE_TARGET
    if sites_pct >= _ON_TRACK_PERCENT:
        return ON_TRACK
    return UNDER_TARGET


def resolve_employee_id(current_user: dict):
    """Pull the employee_id off the authenticated user, or None."""
    emp_id = current_user.get("employee_id")
    if emp_id is None:
        return None
    try:
        return int(emp_id)
    except (TypeError, ValueError):
        return None


def employee_budget_ids(*, site_targets, team_members, employee_id: int) -> set:
    """Active budget ids the employee is on (site-target or team member)."""
    ids: set[int] = set()
    for t in site_targets:
        if t.employee_id == employee_id:
            ids.add(t.budget_id)
    for m in team_members:
        if m.employee_id == employee_id:
            ids.add(m.budget_id)
    return ids
