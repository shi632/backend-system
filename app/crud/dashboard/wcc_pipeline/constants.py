"""Display labels + WCC status codes for the dashboard pipeline chart.

Order is the workflow order rendered top-to-bottom on the horizontal
bar chart. ``NOT_READY`` is intentionally excluded — those work
assignments have no work-done submission yet and therefore have not
entered the WCC pipeline.
"""

from __future__ import annotations

from typing import List, Tuple

from app.crud.wcc.constants import WCCStatus


PIPELINE_BUCKETS: List[Tuple[str, int]] = [
    ("Pending", WCCStatus.READY_FOR_SUBMISSION),
    ("Submitted", WCCStatus.SUBMITTED),
    ("Accepted", WCCStatus.ACCEPTED),
    ("Rejected", WCCStatus.REJECTED),
    ("Rejected with modification", WCCStatus.REJECTED_WITH_AMENDMENT),
]
