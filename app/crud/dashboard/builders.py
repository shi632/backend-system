"""Builders for the Dashboard module.

Builders are responsible for shaping raw values produced by fetchers into
the response objects expected by the API layer.
"""

from typing import List, Tuple

from app.schemas.dashboard import (
    BarChartResponse,
    ChartSeries,
    PieChartResponse,
    TopStat,
)


def build_top_stat(label: str, value: int) -> TopStat:
    """Build a single dashboard top-stat tile."""
    return TopStat(label=label, value=value)


def build_bar_chart(
    categories: List[str],
    series: List[Tuple[str, List[float]]],
) -> BarChartResponse:
    """Build a react-apexcharts compatible bar-chart payload.

    Args:
        categories: Labels for the x-axis (e.g. ``["Jan-2026", "Feb-2026"]``).
        series: List of ``(series_name, data)`` tuples. Each ``data`` list
            must be the same length as ``categories``.
    """
    return BarChartResponse(
        categories=categories,
        series=[ChartSeries(name=name, data=data) for name, data in series],
    )


def build_pie_chart(slices: List[Tuple[str, float]]) -> PieChartResponse:
    """Build a react-apexcharts compatible pie-chart payload.

    Args:
        slices: List of ``(label, value)`` tuples — one per slice.
    """
    labels = [label for label, _ in slices]
    series = [value for _, value in slices]
    return PieChartResponse(
        labels=labels,
        series=series,
        total=sum(series),
    )
