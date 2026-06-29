"""Database queries for the Pending WCC Ageing KPI.

Returns one row per work-assignment that is currently sitting in the
``Pending`` (``READY_FOR_SUBMISSION``) state \u2014 the snapshot is anchored
on ``AssignWork.wcc_status`` so it reflects the live pipeline. For
each such assignment we also return the moment it became eligible
(``pending_at``), computed as the earliest APPROVED Work-Done's
``decided_at`` (falling back to ``submitted_at`` when ``decided_at`` is
NULL).

The orchestrator turns ``(now - pending_at)`` into a day-count and
drops each row into one of the :data:`AGE_BUCKETS` ranges.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, NamedTuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crud.wcc.constants import WCCStatus
from app.crud.work_done.constants import WorkDoneStatus
from app.models.model import AssignWork, WorkDoneSubmission


class PendingRow(NamedTuple):
    """One assignment currently in Pending plus its eligibility moment."""

    work_assignment_id: int
    pending_at: datetime


def fetch_pending_assignments(attendance_db: Session) -> List[PendingRow]:
    """Return every work-assignment currently sitting in Pending.

    Only assignments with at least one APPROVED Work-Done are returned
    \u2014 without an approved WD the WCC cannot be in Pending in the first
    place. ``pending_at`` is the *earliest* approval timestamp for that
    assignment so the resulting age captures the full wait even when
    the WD was resubmitted multiple times.
    """
    rows = (
        attendance_db.query(
            AssignWork.id.label("work_assignment_id"),
            # COALESCE so we still get a timestamp on rows where
            # decided_at was never written (older data / direct inserts).
            func.min(
                func.coalesce(
                    WorkDoneSubmission.decided_at,
                    WorkDoneSubmission.submitted_at,
                )
            ).label("pending_at"),
        )
        .join(
            WorkDoneSubmission,
            WorkDoneSubmission.work_assignment_id == AssignWork.id,
        )
        .filter(
            AssignWork.wcc_status == WCCStatus.READY_FOR_SUBMISSION,
            WorkDoneSubmission.status == WorkDoneStatus.SUBMITTED,
        )
        # Group by the assignment so func.min() collapses multiple WDs
        # per assignment into a single eligibility moment.
        .group_by(AssignWork.id)
        .all()
    )

    return [
        PendingRow(
            work_assignment_id=r.work_assignment_id,
            pending_at=r.pending_at,
        )
        for r in rows
    ]
