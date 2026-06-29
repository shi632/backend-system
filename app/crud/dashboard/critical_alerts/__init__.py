"""Critical Alerts dashboard tile.

Surfaces the four "needs-action-now" counters shown on the
leadership dashboard:

    * Attendance NA (today)
    * Project Cost Overrun (lifetime, ACTIVE budgets only)
    * WCC Aging (>= 15 days pending)
    * Claims Aging (>= 15 days unapproved)

The numbers are intentionally aggregated org-wide — this is an
admin/leadership view, not a per-user inbox.
"""

from app.crud.dashboard.critical_alerts.service import compute_critical_alerts

__all__ = ["compute_critical_alerts"]
