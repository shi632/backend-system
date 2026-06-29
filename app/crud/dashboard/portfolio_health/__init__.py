"""Portfolio Health KPI package.

Computes per-project health status (``On Track`` / ``At Risk`` /
``Critical`` / ``On Hold``) using an EVM-inspired dual-index model
(revenue + site progress) with time-aware tolerance bands. See
:mod:`.service` for the orchestrator and :mod:`.queries` for raw reads.
"""

from app.crud.dashboard.portfolio_health.service import (
    STATUS_AT_RISK,
    STATUS_CRITICAL,
    STATUS_ON_HOLD,
    STATUS_ON_TRACK,
    compute_portfolio_health,
    compute_project_status_map,
)

__all__ = [
    "compute_portfolio_health",
    "compute_project_status_map",
    "STATUS_ON_TRACK",
    "STATUS_AT_RISK",
    "STATUS_CRITICAL",
    "STATUS_ON_HOLD",
]
