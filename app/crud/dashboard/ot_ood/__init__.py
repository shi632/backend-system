"""OT & Out-on-Duty (OOD) dashboard KPI.

Public entry point: :func:`compute_ot_ood` from :mod:`.service`.
Returns the current-ISO-week totals for OT hours and OOD hours plus
the week-over-week change for each.
"""

from app.crud.dashboard.ot_ood.service import compute_ot_ood

__all__ = ["compute_ot_ood"]
