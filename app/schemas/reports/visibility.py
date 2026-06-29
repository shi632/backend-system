"""Schemas for the Reports landing-page visibility bootstrap.

Returned by ``GET /reports/visibility`` so the frontend can render only
the report tiles the user is allowed to see in a single round-trip,
instead of firing every report endpoint and reacting to 403s.
"""

from pydantic import BaseModel


class ReportVisibility(BaseModel):
    """Single ``{show: bool}`` flag for one report card / section."""

    show: bool = False


class ReportsVisibilityResponse(BaseModel):
    """Per-report show/hide flags for the Reports landing page.

    ``show`` on the top-level mirrors the parent ``Reports`` feature
    grant; each child flag mirrors the matching
    ``reports.<section>.<report>`` feature_code.
    """

    show: bool = False
    # Attendance
    monthly_attendance: ReportVisibility
    headcount_site_wise: ReportVisibility
    ood: ReportVisibility
    late_early_departure: ReportVisibility
    workforce_cost_by_project: ReportVisibility
    # Projects
    earned_value: ReportVisibility
    eac_etc_forecast: ReportVisibility
    # Finance
    vendor_balance_summary: ReportVisibility
    pnl_by_project: ReportVisibility
    # Vendor
    work_done_vs_billed: ReportVisibility
    # Work Done
    work_done_summary: ReportVisibility
    # Expense
    expense_by_employee: ReportVisibility
    expense_by_category: ReportVisibility
    # PO
    open_commitments_by_project: ReportVisibility
    # WCC
    wcc_pipeline: ReportVisibility
