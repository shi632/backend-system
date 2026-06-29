"""Aging bucket definitions for the Pending WCC Ageing KPI.

Each bucket is a half-open ``[lower, upper)`` range expressed in **days
of age**. ``upper = None`` represents the open-ended tail bucket
(``60+ days``). The list is iterated in order, so the first matching
bucket wins \u2014 always order from narrowest to widest.

Cutoffs (7 / 14 / 30 / 60) line up with the conversational thresholds
"1 week / 2 weeks / 1 month / 2 months" that the dashboard audience
already uses when triaging the WCC backlog.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class AgeBucket:
    """A single bar on the aging chart.

    Attributes:
        label: Human-readable label shown on the x-axis.
        lower: Inclusive lower bound in days.
        upper: Exclusive upper bound in days. ``None`` = open-ended
            (the tail bucket).
    """

    label: str
    lower: int
    upper: Optional[int]


# Ordered narrowest \u2192 widest. ``find_bucket`` relies on first-match
# semantics, so the open-ended tail must come last.
AGE_BUCKETS: List[AgeBucket] = [
    AgeBucket(label="0\u20137 days", lower=0, upper=8),
    AgeBucket(label="8\u201314 days", lower=8, upper=15),
    AgeBucket(label="15\u201330 days", lower=15, upper=31),
    AgeBucket(label="31\u201360 days", lower=31, upper=61),
    AgeBucket(label="60+ days", lower=61, upper=None),
]


def find_bucket(age_days: int) -> Optional[AgeBucket]:
    """Return the bucket containing ``age_days`` or ``None`` if negative.

    Negative ages can only appear if a Work-Done was approved with a
    future ``decided_at`` (clock skew / data-entry error). We drop
    those rows rather than charge them to the ``0\u20137`` bucket so they
    show up as a data-quality issue instead of healthy backlog.
    """
    if age_days < 0:
        return None
    for bucket in AGE_BUCKETS:
        if bucket.upper is None or age_days < bucket.upper:
            return bucket
    return None  # unreachable \u2014 the last bucket is open-ended
