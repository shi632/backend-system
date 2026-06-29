"""Pending Approval Queue KPI.

Computes, for the logged-in user, the number of items currently
sitting in each of the four approval inboxes they are responsible
for (attendance, reimbursement claims, vendor work, work-done).

The entry point :func:`compute_pending_approvals` is the only public
symbol; queue-specific helpers live in :mod:`.queries`.
"""

from app.crud.dashboard.pending_approvals.service import (
    compute_pending_approvals,
)

__all__ = ["compute_pending_approvals"]
