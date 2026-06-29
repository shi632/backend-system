"""Tunable constants for the Portfolio Health KPI.

Kept centralised so the SLA / tolerance bands can be tweaked without
hunting through the orchestrator. All values are intentional product
decisions, not derived from the schema.
"""

from __future__ import annotations

# --- Budget source ---------------------------------------------------------

# Only an ACTIVE project budget contributes to the plan. DRAFT (1),
# SUBMITTED (2), APPROVED-but-not-yet-promoted (3), REJECTED (5) and
# CLOSED (6) are out by design — they don't represent the current
# execution baseline.
BUDGET_STATUS_ACTIVE = 4

# --- Work-done source (mirrors income_vs_expense) --------------------------

# WorkDoneSubmission.status codes counted as billable actual revenue:
# 1=SUBMITTED, 2=APPROVED. DRAFT (0) is excluded so unsubmitted figures
# don't inflate income. REJECTED (3) / CANCELLED (4) carry no value.
INCOME_SUBMISSION_STATUSES = (1, 2)

# --- Performance bands (EVM-style SPI/CPI on time-prorated plan) -----------

# An index of 1.0 = perfectly on plan for the time elapsed. We accept a
# ~5% shortfall as healthy noise; 80-95% as warning; <80% as critical.
HEALTHY_INDEX_MIN = 0.95
WARNING_INDEX_MIN = 0.80

# Grace window: in the first 20% of the overlap period the actuals are
# very noisy (day-1 of a month, weekends, etc.). Within the grace
# window we never demote past ``warning`` on numbers alone — avoids
# day-2 false-critical alarms.
GRACE_ELAPSED_RATIO = 0.20

# --- Calendar / month conversion -------------------------------------------

# Average days per month used to convert duration_months (Numeric) to a
# concrete project window and to prorate the monthly site target onto
# any filter window. 365.25/12.
DAYS_PER_MONTH = 30.4375
