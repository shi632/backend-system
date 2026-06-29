"""Late / Early Departure orchestrator."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.crud.reports.attendance.formulas import punctuality_percentage
from app.crud.reports.attendance.late_early_departure.formulas import (
    format_period_label,
)
from app.crud.reports.attendance.late_early_departure.queries import (
    aggregate_late_early_counts,
    filter_employee_ids_by_site,
    get_employee_directory,
    get_primary_site_name,
)
from app.crud.reports.attendance.period import resolve_period
from app.crud.reports.builders import build_late_early_departure
from app.schemas.reports._common import EmployeeRef
from app.schemas.reports.attendance import (
    LateEarlyDepartureFilter,
    LateEarlyDepartureRecord,
    LateEarlyDepartureResponse,
)


def _split_month_year(raw: str | None) -> tuple[int | None, int | None]:
    """Parse ``MM-YYYY`` (validated upstream) into ``(month, year)`` ints."""
    if not raw:
        return None, None
    mm, yy = raw.split("-", 1)
    return int(mm), int(yy)


def compute_late_early_departure(
    filters: LateEarlyDepartureFilter,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
) -> LateEarlyDepartureResponse:
    """Per-employee late / early counts plus punctuality % over the period."""
    month_int, year_int = _split_month_year(filters.month)
    from_date, to_date = resolve_period(
        date_filter=filters.date_filter,
        from_date=filters.from_date,
        to_date=filters.to_date,
        month=month_int,
        year=year_int,
    )
    period_label = format_period_label(from_date, to_date)

    # 1. Candidate employees (optionally filtered by name / id substring).
    directory = get_employee_directory(employees_db, employee=filters.employee)
    if not directory:
        return build_late_early_departure(
            records=[],
            page=filters.page,
            page_size=filters.page_size,
            total_count=0,
        )

    candidate_ids = [d[0] for d in directory]

    # 2. Cross-DB site filter (substring on site name / code).
    if filters.site:
        allowed = filter_employee_ids_by_site(
            attendance_db, projects_db, candidate_ids, filters.site
        )
        directory = [d for d in directory if d[0] in allowed]
        if not directory:
            return build_late_early_departure(
                records=[],
                page=filters.page,
                page_size=filters.page_size,
                total_count=0,
            )
        candidate_ids = [d[0] for d in directory]

    # 3. Aggregate counts for every candidate (needed to apply
    #    min_* thresholds before paginating).
    counts = aggregate_late_early_counts(
        attendance_db, candidate_ids, from_date, to_date
    )

    enriched: list[tuple] = []
    for emp_id, name, designation in directory:
        c = counts.get(
            emp_id, {"present": 0, "late_days": 0, "early_departures": 0}
        )
        present = c["present"]
        late_days = c["late_days"]
        early = c["early_departures"]
        punctuality = punctuality_percentage(present, late_days)
        enriched.append(
            (emp_id, name, designation, present, late_days, early, punctuality)
        )

    if filters.min_late_days is not None:
        enriched = [e for e in enriched if e[4] >= filters.min_late_days]
    if filters.min_early_departures is not None:
        enriched = [e for e in enriched if e[5] >= filters.min_early_departures]
    if filters.min_present is not None:
        enriched = [e for e in enriched if e[3] >= filters.min_present]
    if filters.min_punctuality_percentage is not None:
        enriched = [
            e for e in enriched if e[6] >= filters.min_punctuality_percentage
        ]

    enriched.sort(key=lambda r: (-r[4], -r[5], r[1].lower()))
    total_count = len(enriched)

    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page_rows = enriched[start:end]

    page_emp_ids = [r[0] for r in page_rows]
    site_names = get_primary_site_name(attendance_db, projects_db, page_emp_ids)

    records: list[LateEarlyDepartureRecord] = []
    for emp_id, name, designation, present, late_days, early, punctuality in page_rows:
        records.append(
            LateEarlyDepartureRecord(
                employee=EmployeeRef(
                    employee_id=emp_id,
                    name=name,
                    designation=designation,
                ),
                month=period_label,
                site=site_names.get(emp_id, ""),
                late_days=late_days,
                early_departures=early,
                present=present,
                punctuality_percentage=punctuality,
            )
        )

    return build_late_early_departure(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )


__all__ = ["compute_late_early_departure"]
