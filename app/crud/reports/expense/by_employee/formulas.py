"""Pure helpers for the Expense Reports by Employee report.

Centralises claim-status bucketing and the total-claimed derivation
so SQL and Python agree on definitions.
"""

from __future__ import annotations

from typing import Optional


# Mutually-exclusive status buckets used by the report.
STATUS_APPROVED = "approved"
STATUS_PENDING = "pending"
STATUS_REJECTED = "rejected"
STATUS_ALL = "all"


def classify_claim_status(raw: Optional[str]) -> str:
    """Bucket a free-text claim status into approved / pending / rejected.

    ``claims.status`` is stored as strings like ``"Approved by PM"``,
    ``"Submitted"``, ``"Rejected by ADMIN"`` — we collapse them by
    prefix (case-insensitive). Anything we don't recognise is treated
    as ``pending`` so it still shows up on the dashboard.
    """
    if not raw:
        return STATUS_PENDING
    text = raw.strip().lower()
    if text.startswith("approved"):
        return STATUS_APPROVED
    if text.startswith("rejected"):
        return STATUS_REJECTED
    return STATUS_PENDING


def total_claimed(approved: float, pending: float, rejected: float) -> float:
    """``approved + pending + rejected`` rounded to two decimals."""
    return round(float(approved) + float(pending) + float(rejected), 2)


def employee_passes_status_filter(
    status_filter: str,
    reports: int,
    approved: float,
    pending: float,
    rejected: float,
) -> bool:
    """Mirror the legacy filter rules from the mock implementation.

    * ``all``     — keep when ``reports > 0``.
    * ``approved``/``pending``/``rejected`` — keep when the matching
      bucket has a non-zero amount.
    """
    if reports <= 0:
        return False
    f = (status_filter or STATUS_ALL).lower()
    if f == STATUS_ALL:
        return True
    if f == STATUS_APPROVED:
        return approved > 0
    if f == STATUS_PENDING:
        return pending > 0
    if f == STATUS_REJECTED:
        return rejected > 0
    return True
