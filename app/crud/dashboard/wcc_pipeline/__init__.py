"""WCC Pipeline dashboard KPI.

Public entry-point: :func:`compute_wcc_pipeline` from :mod:`.service`.
The orchestrator counts work-assignments grouped by ``wcc_status``
across the five pipeline buckets, optionally scoped to a date range.
"""

from app.crud.dashboard.wcc_pipeline.service import compute_wcc_pipeline

__all__ = ["compute_wcc_pipeline"]
