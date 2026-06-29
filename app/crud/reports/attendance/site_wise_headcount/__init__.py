"""Site-wise Headcount report — public surface.

Re-exports the orchestrator so callers (fetchers) only import from the
subpackage root.
"""

from app.crud.reports.attendance.site_wise_headcount.service import (
    compute_site_wise_headcount,
)

__all__ = ["compute_site_wise_headcount"]
