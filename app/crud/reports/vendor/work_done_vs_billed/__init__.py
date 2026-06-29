"""Work Done vs Billed report package.

Compares ``actual_amount`` (what the work *should* have billed at,
snapshotted from source assignments / trips at bill-generation time)
against ``billed_amount`` (Zoho grand total, refreshed via webhook)
per vendor over a date range.
"""

from app.crud.reports.vendor.work_done_vs_billed.service import (
    compute_work_done_vs_billed,
)

__all__ = ["compute_work_done_vs_billed"]
