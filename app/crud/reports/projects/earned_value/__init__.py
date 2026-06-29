"""Earned Value Report.

Wraps the per-project EVM snapshot (see ``..snapshot``) with the
derived schedule / cost variances and indices.
"""

from app.crud.reports.projects.earned_value.service import (
    compute_earned_value,
)

__all__ = ["compute_earned_value"]
