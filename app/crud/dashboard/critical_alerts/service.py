"""Orchestrator for the Critical Alerts tile.

Assembles the four bucketed alert lists into the response shape the
frontend consumes:

    {
        "alerts": {
            "attendance": [...],
            "project":    [...],
            "wcc":        [...],
            "claims":     [...]
        }
    }

Each bucket is a list so we can add additional alerts per category
later without breaking the contract.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.dashboard.critical_alerts.constants import (
    CLAIMS_AGING_DAYS,
    WCC_AGING_DAYS,
)
from app.crud.dashboard.critical_alerts.queries import (
    count_attendance_na_today,
    count_claims_aged,
    count_project_cost_overruns,
    count_wcc_aged,
)
from app.schemas.dashboard import (
    CriticalAlertBuckets,
    CriticalAlertItem,
    CriticalAlertsResponse,
)

_log = logging.getLogger(__name__)


def _safe(name: str, fn, *args, **kwargs) -> int:
    """Invoke ``fn`` and log+swallow exceptions so one bucket cannot
    take down the whole tile.
    """
    try:
        return int(fn(*args, **kwargs) or 0)
    except Exception:  # noqa: BLE001
        _log.exception("critical_alerts: %s failed", name)
        return 0


def compute_critical_alerts(
    attendance_db: Session,
    projects_db: Session,
    reimbursement_db: Session,
    salary_db: Session,
    now: Optional[datetime] = None,
) -> CriticalAlertsResponse:
    """Build the Critical Alerts payload as of ``now`` (UTC)."""
    now = now or datetime.now(timezone.utc)

    attendance_na = _safe(
        "attendance_na_today",
        count_attendance_na_today,
        attendance_db,
        now,
    )
    project_overruns = _safe(
        "project_cost_overruns",
        count_project_cost_overruns,
        attendance_db,
        projects_db,
        reimbursement_db,
        salary_db,
    )
    wcc_aged = _safe(
        "wcc_aged",
        count_wcc_aged,
        attendance_db,
        now,
        WCC_AGING_DAYS,
    )
    claims_aged = _safe(
        "claims_aged",
        count_claims_aged,
        reimbursement_db,
        now,
        CLAIMS_AGING_DAYS,
    )

    return CriticalAlertsResponse(
        alerts=CriticalAlertBuckets(
            attendance=[
                CriticalAlertItem(
                    label="Attendance NA",
                    key="attendance_na",
                    count=attendance_na,
                    timeframe="yesterday",
                    severity="critical",
                )
            ],
            project=[
                CriticalAlertItem(
                    label="Project Cost Overrun",
                    key="project_cost_overrun",
                    count=project_overruns,
                    timeframe="overall",
                    severity="critical",
                )
            ],
            wcc=[
                CriticalAlertItem(
                    label="WCC Aging",
                    key="wcc_aging",
                    count=wcc_aged,
                    timeframe=f"{WCC_AGING_DAYS} Days",
                    severity="critical",
                )
            ],
            claims=[
                CriticalAlertItem(
                    label="Claims Expenses Aging",
                    key="claims_expenses_aging",
                    count=claims_aged,
                    timeframe=f"{CLAIMS_AGING_DAYS} Days",
                    severity="critical",
                )
            ],
        )
    )
