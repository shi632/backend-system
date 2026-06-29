"""Shared formulas and constants for attendance-domain reports.

Centralises the rules that classify an :class:`Attendance` row into a
single bucket and the time-of-day thresholds used for late / early
detection. Reports import from here so the maths is identical across
``monthly-summary``, ``late-early-departure`` and the workforce-cost
report.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Optional

from app.schemas.attendance import AttendanceStatus

# ---------------------------------------------------------------------------
# Attendance status buckets used by SQL aggregations. Codes are sourced
# from :class:`app.schemas.attendance.AttendanceStatus` so the report
# layer stays in lock-step with the canonical enum.
# ---------------------------------------------------------------------------

PRESENT_STATUSES = (AttendanceStatus.P.value,)
ABSENT_STATUSES = (AttendanceStatus.A.value, AttendanceStatus.ABSENT_NA.value)
LEAVE_STATUSES = (AttendanceStatus.L.value,)
OOD_STATUSES = (AttendanceStatus.OUTSTATION.value,)

# Mutually-exclusive bucket labels used by the classifier. The order
# below also documents bucket precedence (OOD wins over LEAVE wins over
# PRESENT wins over ABSENT).
BUCKET_OOD = "out_on_duty"
BUCKET_LEAVE = "leave"
BUCKET_PRESENT = "present"
BUCKET_ABSENT = "absent"
BUCKET_PENDING = "pending"  # status=0 / no signal — excluded from totals

# ---------------------------------------------------------------------------
# Shift cut-offs (IST). India operates on UTC+05:30 — these are the
# defaults used when the workspace has no per-site shift definition
# (none exists in the schema today).
# ---------------------------------------------------------------------------

IST_OFFSET = timedelta(hours=5, minutes=30)

# 09:30 IST = 04:00 UTC — checkin later than this is "late".
LATE_CUTOFF_IST = time(9, 30)
# 18:00 IST = 12:30 UTC — checkout earlier than this is "early departure".
EARLY_DEPARTURE_CUTOFF_IST = time(18, 0)

# Standard working day for OOD / labour-cost prorations.
STANDARD_HOURS_PER_DAY = 8.0
STANDARD_WORKING_DAYS_PER_MONTH = 22


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def to_ist(ts: Optional[datetime]) -> Optional[datetime]:
    """Normalise a timezone-aware UTC timestamp to IST.

    Naive timestamps are assumed to be UTC.
    """
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone(IST_OFFSET))


def classify_attendance_row(
    status: Optional[int],
    leave_id: Optional[int],
    out_att_id: Optional[int],
) -> str:
    """Return the mutually-exclusive bucket label for one attendance row."""
    if out_att_id is not None or status == AttendanceStatus.OUTSTATION.value:
        return BUCKET_OOD
    if leave_id is not None or status == AttendanceStatus.L.value:
        return BUCKET_LEAVE
    if status == AttendanceStatus.P.value:
        return BUCKET_PRESENT
    if status in (AttendanceStatus.A.value, AttendanceStatus.ABSENT_NA.value):
        return BUCKET_ABSENT
    return BUCKET_PENDING


def is_late_checkin(checkin_time: Optional[datetime]) -> bool:
    """``True`` when the IST time-of-day is strictly past the late cut-off."""
    local = to_ist(checkin_time)
    if local is None:
        return False
    return local.time() > LATE_CUTOFF_IST


def is_early_checkout(checkout_time: Optional[datetime]) -> bool:
    """``True`` when the IST time-of-day is strictly before the early cut-off."""
    local = to_ist(checkout_time)
    if local is None:
        return False
    return local.time() < EARLY_DEPARTURE_CUTOFF_IST


# ---------------------------------------------------------------------------
# Percentages
# ---------------------------------------------------------------------------


def attendance_percentage(present: int, working_days: int) -> int:
    """Whole-percent attendance ratio.

    ``working_days`` should already exclude ``pending`` rows. Returns
    ``0`` when ``working_days`` is zero so callers never have to guard.
    """
    if working_days <= 0:
        return 0
    return round((present / working_days) * 100)


def punctuality_percentage(present: int, late_days: int) -> int:
    """Whole-percent on-time ratio out of present days.

    ``late_days`` is clamped to ``present`` so a stale denominator
    never produces a negative percentage.
    """
    if present <= 0:
        return 0
    on_time = max(present - min(late_days, present), 0)
    return round((on_time / present) * 100)
