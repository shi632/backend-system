"""Orchestrator for the Pending WCC Ageing KPI.

This is a classic aging analytics chart: a snapshot of every WCC
currently sitting in the ``Pending`` (``READY_FOR_SUBMISSION``) state,
grouped by how long it has been waiting.

Pipeline:
    1. Pull every assignment currently in Pending plus its
       eligibility moment (``pending_at``) \u2014 see :mod:`.queries`.
    2. For each row compute ``age_days = floor((now \u2212 pending_at) / 1 day)``.
    3. Route each row into one of the fixed :data:`AGE_BUCKETS`.
    4. Emit a bar-chart payload with the bucket counts plus a headline
       ``total`` equal to the number of pending WCCs right now.

There is intentionally **no** ``date_filter`` parameter. Aging is a
"right now" snapshot \u2014 a ``last_6_months`` aging view doesn't have a
meaningful interpretation, so the route mirrors the WCC-Pipeline
endpoint and accepts no filter.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.crud.dashboard.pending_wcc_ageing.constants import (
    AGE_BUCKETS,
    find_bucket,
)
from app.crud.dashboard.pending_wcc_ageing.queries import (
    fetch_pending_assignments,
)
from app.schemas.dashboard import (
    ChartSeries,
    PendingWccAgeingResponse,
)


_SERIES_NAME = "Pending WCC"


def _age_in_days(pending_at: datetime, now: datetime) -> int:
    """Return the floored number of whole days between ``pending_at`` and ``now``.

    Both timestamps are coerced to tz-aware UTC. ``pending_at`` comes
    from Postgres as a tz-aware value already; the explicit replace is
    a guard for the rare case it isn't.
    """
    if pending_at.tzinfo is None:
        pending_at = pending_at.replace(tzinfo=timezone.utc)
    delta = now - pending_at
    # ``timedelta.days`` floors toward negative infinity, which is what
    # we want \u2014 an item approved 6 hours ago has age 0 days, not 1.
    return delta.days


def compute_pending_wcc_ageing(
    attendance_db: Session,
    now: Optional[datetime] = None,
) -> PendingWccAgeingResponse:
    """Compute the Pending WCC Ageing chart payload.

    Args:
        attendance_db: Session against the attendance DB.
        now: Override for the "as of" timestamp. Defaults to the
            current UTC time; only intended for deterministic tests.
    """
    if now is None:
        now = datetime.now(timezone.utc)

    rows = fetch_pending_assignments(attendance_db)

    # Seed every bucket with 0 so the chart shape is stable even when
    # no rows fall into a given bucket \u2014 the frontend can rely on the
    # categories array length matching the series data length.
    counts_by_label: Dict[str, int] = {b.label: 0 for b in AGE_BUCKETS}

    for row in rows:
        age = _age_in_days(row.pending_at, now)
        bucket = find_bucket(age)
        if bucket is not None:
            counts_by_label[bucket.label] += 1
        # Negative ages (clock-skewed / bad data) intentionally drop on
        # the floor \u2014 see ``find_bucket`` docstring.

    categories: List[str] = [b.label for b in AGE_BUCKETS]
    data: List[float] = [float(counts_by_label[b.label]) for b in AGE_BUCKETS]

    return PendingWccAgeingResponse(
        categories=categories,
        series=[ChartSeries(name=_SERIES_NAME, data=data)],
        # ``total`` is the headline number shown above the chart \u2014 the
        # live count of WCCs sitting in Pending right now.
        total=sum(counts_by_label.values()),
    )
