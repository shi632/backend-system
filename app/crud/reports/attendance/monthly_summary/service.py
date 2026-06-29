"""Service layer for the Monthly Attendance Summary report."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.crud.reports.attendance.formulas import attendance_percentage
from app.crud.reports.attendance.monthly_summary.formulas import month_window
from app.crud.reports.attendance.monthly_summary.queries import (
    aggregate_monthly_counts,
    get_employee_directory,
    get_employee_ids_for_sites,
    get_site_ids_matching,
)
from app.crud.reports.builders import build_monthly_attendance_summary
from app.schemas.reports.attendance import (
    MonthlyAttendanceFilter,
    MonthlyAttendanceRecord,
    MonthlyAttendanceSummaryResponse,
)


def compute_monthly_attendance_summary(
    filters: MonthlyAttendanceFilter,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
) -> MonthlyAttendanceSummaryResponse:
    """Compute the paginated Monthly Attendance Summary payload."""
    from_date, to_date = month_window(filters.year, filters.month)

    # 1. Master universe — active employees with active job details,
    #    narrowed by designation / department if requested.
    directory = get_employee_directory(
        employees_db,
        designation=filters.designation,
        department=filters.department,
    )

    # 2. Optional site filter: cross-DB lookup ``Site`` → ``WorkSite``
    #    → ``AssignWork`` to derive the employee_ids that have ever
    #    been assigned to a matching site.
    if filters.site:
        site_ids = get_site_ids_matching(projects_db, filters.site)
        if not site_ids:
            return build_monthly_attendance_summary(
                records=[], page=filters.page,
                page_size=filters.page_size, total_count=0,
            )
        site_employee_ids = get_employee_ids_for_sites(attendance_db, site_ids)
        if not site_employee_ids:
            return build_monthly_attendance_summary(
                records=[], page=filters.page,
                page_size=filters.page_size, total_count=0,
            )
        directory = [
            row for row in directory if row[0] in site_employee_ids
        ]

    directory.sort(key=lambda r: (r[1].lower(), r[0]))
    total_count = len(directory)

    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page_rows = directory[start:end]

    # 3. Bucketed counts for the page slice only — keeps the heavy
    #    aggregate query bounded by ``page_size`` employees.
    page_ids = [row[0] for row in page_rows]
    counts_map = aggregate_monthly_counts(
        attendance_db, page_ids, from_date, to_date
    )

    records = [
        _to_record(employee_id, full_name, designation, counts_map.get(employee_id))
        for (employee_id, full_name, designation, _department) in page_rows
    ]
    return build_monthly_attendance_summary(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_record(
    employee_id: int,
    name: str,
    designation: str,
    counts: Optional[dict[str, int]],
) -> MonthlyAttendanceRecord:
    counts = counts or {}
    present = int(counts.get("present", 0))
    absent = int(counts.get("absent", 0))
    leave = int(counts.get("leave", 0))
    ood = int(counts.get("out_on_duty", 0))
    late = int(counts.get("late", 0))

    working_days = present + absent + leave + ood
    pct = attendance_percentage(present, working_days)

    return MonthlyAttendanceRecord(
        employee_id=employee_id,
        name=name or str(employee_id),
        designation=designation or "",
        present=present,
        absent=absent,
        leave=leave,
        out_on_duty=ood,
        late=late,
        attendance_percentage=f"{pct}%",
    )
