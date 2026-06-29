"""Per-project EVM snapshot shared by the project-finance reports.

Computes (BAC, PV, EV, AC) for each candidate project as of a given
date. Both the Earned Value and EAC/ETC Forecast reports consume this
output and apply their own derived indices on top.
"""

from app.crud.reports.projects.snapshot.service import (
    ProjectSnapshot,
    compute_project_snapshots,
)

__all__ = ["ProjectSnapshot", "compute_project_snapshots"]
