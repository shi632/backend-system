"""
Vendor work-operations helpers — role gating + status rollups.

Status code constants live in `app.crud.vendors.work_operations.constants`
(`VendorWorkStatus`). This file holds the non-constant helpers.
"""

from app.crud.vendors.work_operations.constants import VendorWorkStatus


# Roles allowed to perform vendor work-actions and approvals.
# Admin can do everything; pm/ops/finance also allowed at every step
# (per ops requirements — finer per-step gating can be added later if needed).
ALLOWED_ROLES = {"pm", "ops", "finance", "admin"}


def is_role_allowed(current_user) -> bool:
    """True if the current user's role is one of the four allowed roles."""
    if not isinstance(current_user, dict):
        return False
    role = str(current_user.get("role", "")).strip().lower()
    return role in ALLOWED_ROLES


# ── Status rollups (used by get_vendor_work_assignments grouping) ──
# Vendor flow is LINEAR (1 → 2 → 3 → 4 → 5 → 6) — slowest activity drives
# the type/site rollup status.


def calculate_type_status_from_assignments(
    assignments, type_id, work_id_to_type_id=None
):
    """Slowest (min) status among assignments under this type."""
    relevant = []
    for a in assignments:
        aid = getattr(a, "type_id", None)
        if work_id_to_type_id is not None:
            aid = work_id_to_type_id.get(
                getattr(a, "work_site_activity_id", None)
                or getattr(a, "work_id", None)
            )
        if aid == type_id:
            relevant.append(a)
    if not relevant:
        return VendorWorkStatus.PENDING_ACCEPTANCE
    statuses = [a.status for a in relevant if a.status is not None]
    if not statuses:
        return VendorWorkStatus.PENDING_ACCEPTANCE
    return min(statuses)


def calculate_site_status_from_assignments(assignments, work_id_to_type_id=None):
    """Slowest (min) type-level status among all types at the site."""
    type_ids = set()
    for a in assignments:
        tid = getattr(a, "type_id", None)
        if work_id_to_type_id is not None:
            tid = work_id_to_type_id.get(
                getattr(a, "work_site_activity_id", None)
                or getattr(a, "work_id", None)
            )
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
        return VendorWorkStatus.PENDING_ACCEPTANCE
    return min(type_statuses)
