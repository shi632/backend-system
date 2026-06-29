"""Site-wise Headcount orchestrator.

Resolves the snapshot date, lists matching sites, computes the present
headcount per site, then buckets by designation. Cross-DB walks are
done in Python — never via ORM-joins — per the project's manual-join
convention.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.crud.reports.attendance.period import snapshot_date
from app.crud.reports.attendance.site_wise_headcount.formulas import (
    is_supervisor,
    split_headcount,
)
from app.crud.reports.attendance.site_wise_headcount.queries import (
    get_designations,
    get_present_employees_per_site,
    list_sites,
)
from app.crud.reports.builders import build_site_headcount
from app.schemas.reports._common import SiteRef
from app.schemas.reports.attendance import (
    SiteHeadcountFilter,
    SiteHeadcountRecord,
    SiteHeadcountResponse,
)


def compute_site_wise_headcount(
    filters: SiteHeadcountFilter,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
) -> SiteHeadcountResponse:
    """Return one row per matching site with present/supervisor/worker counts."""
    snapshot = snapshot_date(
        date_filter=filters.date_filter,
        to_date=filters.to_date,
    )

    # 1. Matching sites (projects DB only).
    sites = list_sites(projects_db, site=filters.site, circle=filters.circle)
    if not sites:
        return build_site_headcount(
            records=[],
            page=filters.page,
            page_size=filters.page_size,
            total_count=0,
        )

    # 2. Page-slice optimisation: only compute headcount for the page.
    sorted_sites = sorted(sites, key=lambda s: (s[2] or "").lower())
    total_count = len(sorted_sites)
    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page_sites = sorted_sites[start:end]

    page_site_ids = [s[0] for s in page_sites]
    presence = get_present_employees_per_site(
        attendance_db, page_site_ids, snapshot
    )

    # 3. Pull designations for every employee that appears on the page.
    all_employee_ids: set[int] = set()
    for emps in presence.values():
        all_employee_ids.update(emps)
    designations = get_designations(employees_db, all_employee_ids)

    # 4. Apply designation filter (substring) and build records.
    desig_needle = (filters.designation or "").strip().lower()

    records: list[SiteHeadcountRecord] = []
    for site_id, site_code, site_name, _circle_id, _ccode, _cname in page_sites:
        emp_ids = presence.get(site_id, set())
        if desig_needle:
            emp_ids = {
                eid
                for eid in emp_ids
                if desig_needle in (designations.get(eid, "") or "").lower()
            }
        emp_designations = [designations.get(eid, "") for eid in emp_ids]
        supervisors, workers = split_headcount(emp_designations)
        records.append(
            SiteHeadcountRecord(
                site=SiteRef(id=site_id, site_id=site_code, site_name=site_name),
                date=snapshot.isoformat(),
                head_count=supervisors + workers,
                supervisors=supervisors,
                workers=workers,
            )
        )

    return build_site_headcount(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )


# Re-export helpers occasionally useful from tests / debug shells.
__all__ = ["compute_site_wise_headcount", "is_supervisor"]
