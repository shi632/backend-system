"""Open Commitments by Project report.

Per-project rollup of purchase-order commitments split into ``open``
(activities not assigned yet), ``wip`` (assigned but not yet billed),
and ``billed`` (paid invoices).
"""

from app.crud.reports.po.open_commitments.service import (
    compute_open_commitments_by_project,
)

__all__ = ["compute_open_commitments_by_project"]
