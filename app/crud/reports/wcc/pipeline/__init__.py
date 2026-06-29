"""WCC / Sign-off Pipeline report.

Per-stage rollup of ``wcc_submissions`` with count, average dwell
days and total receivable value. Mirrors the dashboard pipeline
buckets and adds dwell + value rollups plus project / stage / period
filters.
"""

from app.crud.reports.wcc.pipeline.service import compute_wcc_pipeline

__all__ = ["compute_wcc_pipeline"]
