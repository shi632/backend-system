"""Out-on-Duty orchestrator."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from app.crud.reports.attendance.out_on_duty.formulas import (
    average_hours,
    dedupe_purposes,
    overlap_days,
    total_hours_from_days,
)
from app.crud.reports.attendance.out_on_duty.queries import (
    get_employee_meta,
    list_ood_logs,
)
from app.crud.reports.attendance.period import resolve_period
from app.crud.reports.builders import build_out_on_duty
from app.schemas.reports._common import EmployeeRef
from app.schemas.reports.attendance import (
    OutOnDutyFilter,
    OutOnDutyRecord,
    OutOnDutyResponse,
)


def compute_out_on_duty(
    filters: OutOnDutyFilter,
    employees_db: Session,
    attendance_db: Session,
) -> OutOnDutyResponse:
    """Aggregate OOD logs per employee over the resolved period."""
    from_date, to_date = resolve_period(
        date_filter=filters.date_filter,
        from_date=filters.from_date,
        to_date=filters.to_date,
    )

    logs = list_ood_logs(
        attendance_db,
        from_date,
        to_date,
        purpose=filters.purpose,
        location=filters.location,
    )

    # Aggregate per employee in Python — every log contributes its
    # overlap (in days) with the window.
    per_emp: dict[int, dict] = defaultdict(
        lambda: {"days": 0, "count": 0, "remarks": []}
    )
    for emp_id, lf, lt, _loc, remarks in logs:
        days = overlap_days(lf, lt, from_date, to_date)
        if days <= 0:
            continue
        bucket = per_emp[emp_id]
        bucket["days"] += days
        bucket["count"] += 1
        bucket["remarks"].append(remarks)

    # Apply min_frequency filter on the aggregated counts.
    if filters.min_frequency is not None:
        per_emp = {
            eid: agg
            for eid, agg in per_emp.items()
            if agg["count"] >= filters.min_frequency
        }

    sorted_ids = sorted(per_emp.keys(), key=lambda e: -per_emp[e]["count"])
    total_count = len(sorted_ids)

    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page_ids = sorted_ids[start:end]

    meta = get_employee_meta(employees_db, page_ids)

    records: list[OutOnDutyRecord] = []
    for emp_id in page_ids:
        agg = per_emp[emp_id]
        name, designation = meta.get(emp_id, ("", ""))
        total_hours = total_hours_from_days(agg["days"])
        records.append(
            OutOnDutyRecord(
                employee=EmployeeRef(
                    employee_id=emp_id,
                    name=name,
                    designation=designation,
                ),
                ood_count=agg["count"],
                total_hours=total_hours,
                avg_hours_per_ood=average_hours(total_hours, agg["count"]),
                purposes=dedupe_purposes(agg["remarks"]),
            )
        )

    return build_out_on_duty(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )


__all__ = ["compute_out_on_duty"]
