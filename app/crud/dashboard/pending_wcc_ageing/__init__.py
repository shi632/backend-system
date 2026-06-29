"""Pending WCC Ageing dashboard KPI.

Public entry point: :func:`compute_pending_wcc_ageing` from
:mod:`.service`. The orchestrator returns a snapshot of every WCC
currently sitting in the ``Pending`` (``READY_FOR_SUBMISSION``) state,
bucketed by how long it has been waiting (``0\u20137 days``, ``8\u201314``,
``15\u201330``, ``31\u201360``, ``60+``).
"""

from app.crud.dashboard.pending_wcc_ageing.service import (
    compute_pending_wcc_ageing,
)

__all__ = ["compute_pending_wcc_ageing"]
