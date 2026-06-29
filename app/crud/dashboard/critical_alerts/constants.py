"""Tunable thresholds for the Critical Alerts tile.

Status codes are sourced from their canonical enums so the dashboard
stays in lock-step with the rest of the codebase — never hard-code
the integer here.
"""

from __future__ import annotations

from app.crud.budget.constants import BudgetStatus
from app.schemas.attendance import AttendanceStatus
from app.schemas.claims import ClaimApprovalStep

# Re-exported as plain ints for use in SQLAlchemy filters. The values
# come straight from the canonical enums above.
ATTENDANCE_STATUS_ABSENT_NA: int = int(AttendanceStatus.ABSENT_NA)

# "Live baseline" for an executing project — the final approval state
# in the budget workflow (DRAFT -> SUBMITTED -> APPROVED -> L1_APPROVED).
# Treat L1_APPROVED budgets as the plan-of-record.
BUDGET_STATUS_LIVE: int = BudgetStatus.L1_APPROVED

# SLA: any WCC sitting in Pending for >= this many days is an alert.
WCC_AGING_DAYS = 15

# SLA: any unapproved claim older than this many days is an alert.
CLAIMS_AGING_DAYS = 15

# Final sign-off step in the claim approval workflow — anything below
# this is treated as "still pending".
CLAIM_FINAL_STEP: str = ClaimApprovalStep.FINANCE.value
