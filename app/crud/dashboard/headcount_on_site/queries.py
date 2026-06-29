"""Database queries for the Headcount-on-Site (Live) KPI.

Two stages, run against two different databases (no cross-DB SQL
join \u2014 see ``docs/cross_db_manual_join_pattern.md``):

1. :func:`fetch_present_headcount_by_site` runs entirely inside the
   attendance DB. It joins ``attendance \u2192 work_assignments \u2192
   work_sites`` to produce a list of ``(projects_site_id, headcount)``
   rows for employees who checked in today as present.

2. :func:`fetch_site_names` runs against the projects DB to resolve
   the ``projects_site_id`` values returned above into human-readable
   site names.
"""

from __future__ import annotations

from datetime import date
from typing import Dict, List, NamedTuple

from sqlalchemy import cast, func
from sqlalchemy.orm import Session
from sqlalchemy.types import Date

from app.models.model import (
    AssignWork,
    Attendance,
    Site,
    WorkSite,
)
from app.schemas.attendance import AttendanceStatus


# AssignWork.status code for "active". The attendance module has no
# enum for this field \u2014 the rest of the codebase uses the literal 1
# with an inline comment (see ``crud/attendance/data_fetchers.py``).
_ASSIGN_WORK_STATUS_ACTIVE = 1


class SiteHeadcountRow(NamedTuple):
    """One row from the attendance-side aggregation."""

    # ``Site.id`` in the projects DB (denormalized on ``WorkSite.site_id``).
    projects_site_id: int
    headcount: int


def fetch_present_headcount_by_site(
    attendance_db: Session,
    today: date,
) -> List[SiteHeadcountRow]:
    """Count distinct present employees per site for ``today``.

    The pipeline (all inside the attendance DB):

        attendance (status=present, checkin_time::date = today)
            \u2192 work_assignments (status=active, same employee_id)
                \u2192 work_sites (denormalized site_id)

    Notes:
        * ``COUNT(DISTINCT employee_id)`` is required because an
          employee may have multiple active assignments at the same
          site (different activities / work-orders) \u2014 we count
          *people on site*, not assignments.
        * Employees with no active assignment can't be placed on a
          site and are therefore excluded. This matches the widget's
          intent of "where are people working right now".
    """
    rows = (
        attendance_db.query(
            WorkSite.site_id.label("projects_site_id"),
            func.count(func.distinct(Attendance.employee_id)).label("headcount"),
        )
        .join(
            AssignWork,
            AssignWork.employee_id == Attendance.employee_id,
        )
        .join(
            WorkSite,
            WorkSite.id == AssignWork.work_site_id,
        )
        .filter(
            Attendance.status == AttendanceStatus.P,
            # cast() so Postgres can use the timestamp index and the
            # comparison stays SARGable. ``today`` is a plain ``date``.
            cast(Attendance.checkin_time, Date) == today,
            AssignWork.status == _ASSIGN_WORK_STATUS_ACTIVE,
        )
        .group_by(WorkSite.site_id)
        .all()
    )

    return [
        SiteHeadcountRow(
            projects_site_id=r.projects_site_id,
            headcount=r.headcount,
        )
        for r in rows
    ]


def fetch_site_names(
    projects_db: Session,
    site_ids: List[int],
) -> Dict[int, str]:
    """Resolve ``sites.id \u2192 sites.name`` for the given ids.

    Returns an empty mapping when ``site_ids`` is empty so callers can
    short-circuit without a round-trip to the DB.
    """
    if not site_ids:
        return {}

    rows = (
        projects_db.query(Site.id, Site.name)
        .filter(Site.id.in_(site_ids))
        .all()
    )
    return {row.id: row.name for row in rows}
