"""Pure helpers for the Site-wise Headcount report.

Keeps all "is this designation a supervisor?" business rules in one
place — the queries layer just calls these so SQL and Python agree.
"""

from __future__ import annotations

from typing import Optional


# Designations whose normalised name contains any of these tokens are
# counted as ``supervisors``; everyone else falls into ``workers``.
# Kept generous on purpose — site managers, engineers and team leads
# all roll up into the supervisor headcount on the dashboard.
SUPERVISOR_KEYWORDS = frozenset(
    {
        "supervisor",
        "manager",
        "engineer",
        "foreman",
        "incharge",
        "in-charge",
        "lead",
        "head",
        "officer",
    }
)


def is_supervisor(designation: Optional[str]) -> bool:
    """``True`` when the designation matches any supervisor keyword."""
    if not designation:
        return False
    norm = designation.strip().lower()
    if not norm:
        return False
    return any(token in norm for token in SUPERVISOR_KEYWORDS)


def split_headcount(designations: list[Optional[str]]) -> tuple[int, int]:
    """Return ``(supervisors, workers)`` for a list of designations.

    Both buckets are mutually exclusive — every designation is
    classified by :func:`is_supervisor`.
    """
    supervisors = 0
    workers = 0
    for d in designations:
        if is_supervisor(d):
            supervisors += 1
        else:
            workers += 1
    return supervisors, workers
