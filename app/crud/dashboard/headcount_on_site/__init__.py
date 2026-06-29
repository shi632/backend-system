"""Headcount-on-Site (Live) dashboard KPI.

Public entry point: :func:`compute_headcount_on_site` from
:mod:`.service`. Returns the per-site count of employees who checked
in as present today, plus a headline ``total_present`` grand total.
"""

from app.crud.dashboard.headcount_on_site.service import (
    compute_headcount_on_site,
)

__all__ = ["compute_headcount_on_site"]
