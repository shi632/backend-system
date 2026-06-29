"""Orchestrator for the Headcount-on-Site (Live) KPI.

Combines the attendance-side aggregation with the projects-side
site-name lookup and shapes the payload expected by the dashboard
widget.

The widget shows *who is on site right now*:
    \u2022 ``total_present`` \u2014 headline number (sum across sites)
    \u2022 ``sites``         \u2014 ordered list of ``{site_name, headcount}``

"Right now" is implemented as "today" because attendance is recorded
once per day (a check-in event), not as a real-time presence stream.
"""

from __future__ import annotations

from datetime import date as date_cls
from typing import Optional

from sqlalchemy.orm import Session

from app.crud.dashboard.headcount_on_site.queries import (
    fetch_present_headcount_by_site,
    fetch_site_names,
)
from app.schemas.dashboard import (
    HeadcountOnSiteResponse,
    SiteHeadcount,
)


# Placeholder for any work_site whose ``site_id`` could not be resolved
# in the projects DB. Should be rare (only happens if a site row was
# hard-deleted while assignments still reference it) but we surface it
# in the response rather than silently dropping the count.
_UNKNOWN_SITE_NAME = "Unknown Site"


def compute_headcount_on_site(
    attendance_db: Session,
    projects_db: Session,
    today: Optional[date_cls] = None,
) -> HeadcountOnSiteResponse:
    """Compute the live Headcount-on-Site payload.

    Args:
        attendance_db: Session against the attendance DB.
        projects_db:   Session against the projects DB.
        today:         Override for the reference date. Defaults to
            ``date.today()``; only intended for deterministic tests.
    """
    if today is None:
        today = date_cls.today()

    # 1. Aggregate inside the attendance DB.
    rows = fetch_present_headcount_by_site(attendance_db, today)

    # 2. Resolve site names from the projects DB in a single IN-query.
    site_ids = [r.projects_site_id for r in rows]
    name_by_id = fetch_site_names(projects_db, site_ids)

    # 3. Shape the response. Sort by headcount descending so the busiest
    #    sites surface at the top of the widget list \u2014 ties broken by
    #    site name for a stable order across requests.
    sites = [
        SiteHeadcount(
            site_name=name_by_id.get(r.projects_site_id, _UNKNOWN_SITE_NAME),
            headcount=r.headcount,
        )
        for r in rows
    ]
    sites.sort(key=lambda s: (-s.headcount, s.site_name))

    return HeadcountOnSiteResponse(
        total_present=sum(s.headcount for s in sites),
        sites=sites,
    )
