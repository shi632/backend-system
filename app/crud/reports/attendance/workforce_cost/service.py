"""Workforce Cost by Project orchestrator."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from app.crud.reports.attendance.period import resolve_period
from app.crud.reports.attendance.workforce_cost.formulas import (
    hourly_rate_from_monthly_ctc,
    labor_cost,
    project_code_for,
    shift_hours,
)
from app.crud.reports.attendance.workforce_cost.queries import (
    get_employee_meta,
    get_monthly_ctc_map,
    list_attendance_for_projects,
    list_projects,
)
from app.crud.reports.builders import build_workforce_cost
from app.schemas.reports._common import EmployeeRef, ProjectRef
from app.schemas.reports.attendance import (
    WorkforceCostFilter,
    WorkforceCostRecord,
    WorkforceCostResponse,
)


def compute_workforce_cost(
    filters: WorkforceCostFilter,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    salary_db: Session,
) -> WorkforceCostResponse:
    """Per-(project, employee) allocated hours + labour cost over the period."""
    from_date, to_date = resolve_period(
        date_filter=filters.date_filter,
        from_date=filters.from_date,
        to_date=filters.to_date,
    )

    # 1. Candidate projects.
    projects = list_projects(projects_db, project=filters.project)
    if not projects:
        return build_workforce_cost(
            records=[],
            page=filters.page,
            page_size=filters.page_size,
            total_count=0,
        )
    project_map = {pid: name for pid, name in projects}

    # 2. Pull every attendance row attributable to those projects.
    att_rows = list_attendance_for_projects(
        attendance_db, project_map.keys(), from_date, to_date
    )

    # Accumulate hours per (project_id, employee_id).
    hours_by_pair: dict[tuple[int, int], float] = defaultdict(float)
    for project_id, employee_id, ci, co in att_rows:
        hours_by_pair[(project_id, employee_id)] += shift_hours(ci, co)

    # 3. Apply department filter — we need employee meta for every
    #    employee that appears. Pre-load meta to filter rows.
    candidate_emp_ids = {emp for (_p, emp) in hours_by_pair.keys()}
    meta_all = get_employee_meta(
        employees_db, candidate_emp_ids, department=filters.department
    )

    allowed_employees = set(meta_all.keys())
    pairs = [
        (pid, eid, hrs)
        for (pid, eid), hrs in hours_by_pair.items()
        if eid in allowed_employees and hrs > 0
    ]

    # Sort: largest cost first proxy via hours (cost not yet known).
    pairs.sort(key=lambda t: (-t[2], project_map.get(t[0], ""), t[1]))
    total_count = len(pairs)

    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page_pairs = pairs[start:end]

    # 4. Decrypt salaries only for the page slice.
    page_emp_ids = {eid for (_p, eid, _h) in page_pairs}
    ctc_map = get_monthly_ctc_map(salary_db, page_emp_ids)

    records: list[WorkforceCostRecord] = []
    for project_id, employee_id, hours in page_pairs:
        rate = hourly_rate_from_monthly_ctc(ctc_map.get(employee_id))
        cost = labor_cost(hours, rate)
        name, designation, _dept = meta_all.get(
            employee_id, ("", "", "")
        )
        records.append(
            WorkforceCostRecord(
                project=ProjectRef(
                    id=project_id,
                    project_code=project_code_for(project_id),
                    project_name=project_map.get(project_id, ""),
                ),
                employee=EmployeeRef(
                    employee_id=employee_id,
                    name=name,
                    designation=designation,
                ),
                allocated_hours=round(hours, 2),
                labor_cost=cost,
            )
        )

    return build_workforce_cost(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )


__all__ = ["compute_workforce_cost"]
