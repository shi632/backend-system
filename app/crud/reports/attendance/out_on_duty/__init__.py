"""Out-on-Duty (OOD) report — public surface."""

from app.crud.reports.attendance.out_on_duty.service import (
    compute_out_on_duty,
)

__all__ = ["compute_out_on_duty"]
