"""Schemas for projects-section reports.

Covers: Earned Value, EAC / ETC Forecast, Project Comparison (Plan vs
Actual snapshot), plus the shared project-status / portfolio-health
enums used across the projects domain.
"""

from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.reports._common import PaginationFilter, ProjectRef


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class EacFormula(str, Enum):
    """EAC formula variants (PMBOK).

    * ``cpi``       — EAC = BAC / CPI (typical: future performance matches past).
    * ``average``   — EAC = AC + (BAC − EV) (atypical: future at planned rate).
    * ``spi_cpi``   — EAC = AC + (BAC − EV) / (CPI × SPI) (schedule-pressured).
    """

    CPI = "cpi"
    AVERAGE = "average"
    SPI_CPI = "spi_cpi"


class ProjectStatus(str, Enum):
    """Project lifecycle status."""

    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class PortfolioHealthStatus(str, Enum):
    """Per-project health status — mirrors the Portfolio Health labels.

    Wire values are snake_case so they're URL-safe as query-string
    inputs; the human-readable label used by the dashboard chart
    (``On Track`` / ``At Risk`` / ``Critical`` / ``On Hold``) is
    exposed via :pyattr:`label`.
    """

    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    CRITICAL = "critical"
    ON_HOLD = "on_hold"

    @property
    def label(self) -> str:
        return _PORTFOLIO_STATUS_LABELS[self]


_PORTFOLIO_STATUS_LABELS: dict["PortfolioHealthStatus", str] = {}


def _init_portfolio_status_labels() -> None:
    _PORTFOLIO_STATUS_LABELS.update(
        {
            PortfolioHealthStatus.ON_TRACK: "On Track",
            PortfolioHealthStatus.AT_RISK: "At Risk",
            PortfolioHealthStatus.CRITICAL: "Critical",
            PortfolioHealthStatus.ON_HOLD: "On Hold",
        }
    )


_init_portfolio_status_labels()


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


class EarnedValueFilter(PaginationFilter):
    """Query-params for the Earned Value report."""

    as_of_date: date = Field(
        default_factory=date.today,
        description="As-of date for the EV snapshot (YYYY-MM-DD). Defaults to today.",
    )
    project: Optional[str] = Field(
        None,
        description=(
            "Filter by project code or name (case-insensitive substring "
            "match)."
        ),
    )
    wbs_level: int = Field(
        1,
        ge=1,
        le=5,
        description="WBS roll-up level (1 = project root). Defaults to 1.",
    )


class EacEtcForecastFilter(PaginationFilter):
    """Query-params for the EAC / ETC Forecast report."""

    as_of_month: int = Field(
        default_factory=lambda: date.today().month,
        ge=1,
        le=12,
        description="As-of month (1–12). Defaults to current month.",
    )
    as_of_year: int = Field(
        default_factory=lambda: date.today().year,
        ge=2000,
        le=2100,
        description="As-of year (four-digit). Defaults to current year.",
    )
    project: Optional[str] = Field(
        None,
        description=(
            "Filter by project code or name (case-insensitive substring "
            "match)."
        ),
    )
    formula_variant: EacFormula = Field(
        EacFormula.CPI,
        description="EAC formula variant. Defaults to ``cpi``.",
    )


class ProjectComparisonFilter(BaseModel):
    """Query-params for the Project Comparison (Plan vs Actual) snapshot."""

    date_filter: Optional[str] = Field(
        None,
        description=(
            "Preset date range applied to ACTUALS (work-done + vendor "
            "bills). One of: last_7_days, this_month, previous_month, "
            "previous_quarter, previous_year, today. Overrides "
            "from_date / to_date when supplied."
        ),
    )
    from_date: Optional[str] = Field(
        None,
        description="Range start (YYYY-MM-DD). Required together with to_date.",
    )
    to_date: Optional[str] = Field(
        None,
        description="Range end (YYYY-MM-DD). Required together with from_date.",
    )


# ---------------------------------------------------------------------------
# Records / responses
# ---------------------------------------------------------------------------


class EarnedValueRecord(BaseModel):
    """A single project's Earned Value snapshot.

    All monetary values are in project currency. Indices are unit-less
    (1.0 = on plan; <1 = behind, >1 = ahead).
    """

    project: ProjectRef
    as_of_date: str
    wbs_level: int
    bac: float  # Budget At Completion
    pv: float   # Planned Value
    ev: float   # Earned Value
    ac: float   # Actual Cost
    sv: float   # Schedule Variance = EV - PV
    cv: float   # Cost Variance     = EV - AC
    spi: float  # Schedule Performance Index = EV / PV
    cpi: float  # Cost Performance Index     = EV / AC


class EarnedValueResponse(BaseModel):
    """Paginated payload for the Earned Value report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[EarnedValueRecord]


class EacEtcForecastRecord(BaseModel):
    """A single project's EAC / ETC forecast row."""

    project: ProjectRef
    as_of_month: str  # e.g. "May 2026"
    formula_variant: str
    bac: float  # Budget At Completion
    ev: float   # Earned Value
    ac: float   # Actual Cost
    cpi: float  # Cost Performance Index
    etc: float  # Estimate To Complete
    eac: float  # Estimate At Completion
    vac: float  # Variance At Completion = BAC - EAC


class EacEtcForecastResponse(BaseModel):
    """Paginated payload for the EAC / ETC Forecast report."""

    page: int
    page_size: int
    total_count: int
    total_records: int
    total_pages: int
    records: List[EacEtcForecastRecord]


# ---------------------------------------------------------------------------
# Project Comparison (Plan vs Actual aggregate snapshot)
# ---------------------------------------------------------------------------


class ProjectComparisonTracked(BaseModel):
    """Count of projects with budgets, broken down by latest budget status."""

    count: int = Field(..., description="Total projects with at least one active budget.")
    approved: int = Field(..., description="Projects whose latest budget is APPROVED or L1_APPROVED.")
    submitted: int = Field(..., description="Projects whose latest budget is SUBMITTED.")
    draft: int = Field(..., description="Projects whose latest budget is DRAFT.")


class ProjectComparisonMoney(BaseModel):
    """Plan vs Actual rollup for a money metric (revenue or cost)."""

    plan_vs_actual: float = Field(
        ...,
        description="Variance: planned - actual (positive = under plan / shortfall).",
    )
    planned: float = Field(..., description="Σ planned amount across projects (from budgets).")
    actual: float = Field(..., description="Σ actual amount across projects for the date window.")


class ProjectComparisonMargin(BaseModel):
    """Margin % rollup -- planned vs actual."""

    planned: str = Field(..., description="Planned margin % formatted as e.g. '28%'.")
    actual: str = Field(..., description="Actual margin % formatted as e.g. '25%'.")


class ProjectComparisonSites(BaseModel):
    """Site-level rollup across the in-scope projects."""

    planned: int = Field(..., description="Σ planned sites across budgets (project_budgets.total_project_sites).")
    actual: int = Field(..., description="Count of work_sites created for the in-scope projects.")
    completed: int = Field(..., description="Count of work_sites with completed_at NOT NULL.")
    complete_percentage: str = Field(
        ...,
        description="Completed / planned * 100, formatted as e.g. '77%' (0% when planned is 0).",
    )


class ProjectComparisonResponse(BaseModel):
    """Aggregate Plan vs Actual snapshot across all projects with budgets."""

    project_tracked: ProjectComparisonTracked
    project_revenue: ProjectComparisonMoney
    project_cost: ProjectComparisonMoney
    project_margin: ProjectComparisonMargin
    sites: ProjectComparisonSites


# ---------------------------------------------------------------------------
# Plan vs Actual Revenue by Project (dual-bar chart)
# ---------------------------------------------------------------------------


class PlanVsActualRevenueFilter(BaseModel):
    """Query-params for the Plan vs Actual Revenue by Project chart.

    Single filter: ``month_year`` in ``MM-YYYY`` form (e.g.
    ``05-2026``). Defaults to the current month.
    """

    month_year: str = Field(
        default_factory=lambda: date.today().strftime("%m-%Y"),
        description=(
            "Target month in MM-YYYY format (e.g. '05-2026'). "
            "Defaults to the current month."
        ),
    )

    @field_validator("month_year")
    @classmethod
    def _validate_month_year(cls, v: str) -> str:
        raw = (v or "").strip()
        parts = raw.split("-")
        if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 4:
            raise ValueError(
                "month_year must be in 'MM-YYYY' format, e.g. '05-2026'"
            )
        try:
            mm = int(parts[0])
            yy = int(parts[1])
        except ValueError as exc:
            raise ValueError(
                "month_year must be in 'MM-YYYY' format, e.g. '05-2026'"
            ) from exc
        if not 1 <= mm <= 12:
            raise ValueError("month part must be between 01 and 12")
        if not 2000 <= yy <= 2100:
            raise ValueError("year part must be between 2000 and 2100")
        return f"{mm:02d}-{yy:04d}"

    @property
    def month(self) -> int:
        return int(self.month_year.split("-")[0])

    @property
    def year(self) -> int:
        return int(self.month_year.split("-")[1])


class PlanVsActualRevenueSeries(BaseModel):
    """One ApexCharts series (a single colour of bars across the x-axis)."""

    name: str = Field(..., description="Series label, e.g. 'Planned' or 'Actual'.")
    data: List[float] = Field(
        ...,
        description=(
            "Numeric values aligned 1:1 with ``categories`` -- ``data[i]`` "
            "is the bar height for ``categories[i]``."
        ),
    )


class PlanVsActualRevenueResponse(BaseModel):
    """Payload for the Plan vs Actual Revenue dual-bar chart.

    Shaped for ApexCharts ``column`` / ``bar`` series:

    * ``categories`` -> ``xaxis.categories`` (project labels)
    * ``series``     -> chart ``series`` prop (one entry per colour)
    """

    month_year: str = Field(..., description="Echoed filter in MM-YYYY form.")
    period_label: str = Field(
        ...,
        description="Human-readable period (e.g. 'May 2026').",
    )
    categories: List[str] = Field(
        ...,
        description="X-axis labels (project codes), in the order bars render.",
    )
    series: List[PlanVsActualRevenueSeries] = Field(
        ...,
        description=(
            "ApexCharts series. Two entries: 'Planned' and 'Actual'. Each "
            "``data`` array is the same length as ``categories``."
        ),
    )
    projects: List[ProjectRef] = Field(
        ...,
        description=(
            "Optional project metadata aligned 1:1 with ``categories`` -- "
            "lets the frontend map a clicked bar back to ``project.id`` / "
            "``project_name`` for tooltips and drill-down."
        ),
    )


# ---------------------------------------------------------------------------
# Plan vs Actual Cost by Project (dual-bar chart)
# ---------------------------------------------------------------------------


class PlanVsActualCostFilter(BaseModel):
    """Query-params for the Plan vs Actual Cost by Project chart.

    Single filter: ``month_year`` in ``MM-YYYY`` form (e.g.
    ``05-2026``). Defaults to the current month.
    """

    month_year: str = Field(
        default_factory=lambda: date.today().strftime("%m-%Y"),
        description=(
            "Target month in MM-YYYY format (e.g. '05-2026'). "
            "Defaults to the current month."
        ),
    )

    @field_validator("month_year")
    @classmethod
    def _validate_month_year(cls, v: str) -> str:
        raw = (v or "").strip()
        parts = raw.split("-")
        if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 4:
            raise ValueError(
                "month_year must be in 'MM-YYYY' format, e.g. '05-2026'"
            )
        try:
            mm = int(parts[0])
            yy = int(parts[1])
        except ValueError as exc:
            raise ValueError(
                "month_year must be in 'MM-YYYY' format, e.g. '05-2026'"
            ) from exc
        if not 1 <= mm <= 12:
            raise ValueError("month part must be between 01 and 12")
        if not 2000 <= yy <= 2100:
            raise ValueError("year part must be between 2000 and 2100")
        return f"{mm:02d}-{yy:04d}"

    @property
    def month(self) -> int:
        return int(self.month_year.split("-")[0])

    @property
    def year(self) -> int:
        return int(self.month_year.split("-")[1])


class PlanVsActualCostSeries(BaseModel):
    """One ApexCharts series (a single colour of bars across the x-axis)."""

    name: str = Field(..., description="Series label, e.g. 'Planned' or 'Actual'.")
    data: List[float] = Field(
        ...,
        description=(
            "Numeric values aligned 1:1 with ``categories`` -- ``data[i]`` "
            "is the bar height for ``categories[i]``."
        ),
    )


class PlanVsActualCostResponse(BaseModel):
    """Payload for the Plan vs Actual Cost dual-bar chart.

    Shaped for ApexCharts ``column`` / ``bar`` series:

    * ``categories`` -> ``xaxis.categories`` (project labels)
    * ``series``     -> chart ``series`` prop (one entry per colour)
    """

    month_year: str = Field(..., description="Echoed filter in MM-YYYY form.")
    period_label: str = Field(
        ...,
        description="Human-readable period (e.g. 'May 2026').",
    )
    categories: List[str] = Field(
        ...,
        description="X-axis labels (project codes), in the order bars render.",
    )
    series: List[PlanVsActualCostSeries] = Field(
        ...,
        description=(
            "ApexCharts series. Two entries: 'Planned' and 'Actual'. Each "
            "``data`` array is the same length as ``categories``."
        ),
    )
    projects: List[ProjectRef] = Field(
        ...,
        description=(
            "Optional project metadata aligned 1:1 with ``categories`` -- "
            "lets the frontend map a clicked bar back to ``project.id`` / "
            "``project_name`` for tooltips and drill-down."
        ),
    )


# ---------------------------------------------------------------------------
# Monthly Trend -- Plan vs Actual Revenue & Margin %
# (mixed bar + line chart)
# ---------------------------------------------------------------------------


class MonthlyTrendRevenueMarginFilter(BaseModel):
    """Query-params for the Monthly Trend chart (Plan vs Actual Revenue + Margin %).

    Single filter:

    * ``year`` -- four-digit calendar year. The chart spans all 12
      months of that year (Jan...Dec). Defaults to the current year.
    """

    year: int = Field(
        default_factory=lambda: date.today().year,
        ge=2000,
        le=2100,
        description="Four-digit calendar year. Defaults to current year.",
    )


class MonthlyTrendSeries(BaseModel):
    """One ApexCharts series for the mixed bar/line chart."""

    name: str = Field(..., description="Series label (e.g. 'Planned Revenue').")
    type: str = Field(
        ...,
        description=(
            "ApexCharts series type. ``'column'`` for the revenue bars, "
            "``'line'`` for the margin trend line."
        ),
    )
    data: List[float] = Field(
        ...,
        description=(
            "Numeric values aligned 1:1 with ``categories``. Margin "
            "series carry percentages (0-100) and the revenue series "
            "carry rounded money amounts."
        ),
    )


class MonthlyTrendRevenueMarginResponse(BaseModel):
    """Payload for the Monthly Trend chart.

    Shaped for ApexCharts mixed bar+line: bind ``categories`` to
    ``xaxis.categories`` and ``series`` directly to the chart's
    ``series`` prop. The two ``column`` series share the primary y-axis
    (revenue) and the ``line`` series rides the secondary axis (margin %).
    """

    year: int = Field(..., description="Echoed calendar year covered by the chart.")
    categories: List[str] = Field(
        ...,
        description=(
            "X-axis labels -- short month names in chronological order "
            "(e.g. ['Jan', 'Feb', 'Mar', ...])."
        ),
    )
    series: List[MonthlyTrendSeries] = Field(
        ...,
        description=(
            "Three entries -- 'Planned Revenue' (column), 'Actual "
            "Revenue' (column), and 'Actual Margin %' (line)."
        ),
    )
