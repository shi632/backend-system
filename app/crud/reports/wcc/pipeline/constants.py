"""Display labels + stage ordering for the WCC Pipeline report.

Order matches the dashboard chart (top-to-bottom workflow order).
``NOT_READY`` is intentionally excluded — those work assignments
have no work-done submission yet and have not entered the pipeline.
"""

from __future__ import annotations

from typing import List, Tuple

from app.crud.wcc.constants import WCCStatus
from app.schemas.reports.wcc import WccPipelineStage


# (stage_enum, stage_label, wcc_status_code)
PIPELINE_BUCKETS: List[Tuple[WccPipelineStage, str, int]] = [
    (WccPipelineStage.PENDING, "Pending", WCCStatus.READY_FOR_SUBMISSION),
    (WccPipelineStage.SUBMITTED, "Submitted", WCCStatus.SUBMITTED),
    (WccPipelineStage.ACCEPTED, "Accepted", WCCStatus.ACCEPTED),
    (WccPipelineStage.REJECTED, "Rejected", WCCStatus.REJECTED),
    (
        WccPipelineStage.REJECTED_WITH_AMENDMENT,
        "Rejected with modification",
        WCCStatus.REJECTED_WITH_AMENDMENT,
    ),
]
