"""EAC / ETC Forecast Report orchestrator."""

from __future__ import annotations

import calendar
from datetime import date

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_eac_etc_forecast
from app.crud.reports.projects.eac_etc_forecast.formulas import (
    compute_eac_etc,
    variance_at_completion,
)
from app.crud.reports.projects.snapshot import (
    ProjectSnapshot,
    compute_project_snapshots,
)
from app.schemas.reports._common import ProjectRef
from app.schemas.reports.projects import (
    EacEtcForecastFilter,
    EacEtcForecastRecord,
    EacEtcForecastResponse,
    EacFormula,
)

_MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def _month_end(year: int, month: int) -> date:
    """Return the last calendar day of ``year``-``month``."""
    _first_weekday, last_day = calendar.monthrange(year, month)
    return date(year, month, last_day)


def _to_record(
    snap: ProjectSnapshot,
    as_of_label: str,
    formula: EacFormula,
) -> EacEtcForecastRecord:
    eac, etc, cpi = compute_eac_etc(snap.bac, snap.pv, snap.ev, snap.ac, formula)
    return EacEtcForecastRecord(
        project=ProjectRef(
            id=snap.project_id,
            project_code=snap.project_code,
            project_name=snap.project_name,
        ),
        as_of_month=as_of_label,
        formula_variant=formula.value,
        bac=snap.bac,
        ev=snap.ev,
        ac=snap.ac,
        cpi=cpi,
        etc=etc,
        eac=eac,
        vac=variance_at_completion(snap.bac, eac),
    )


def compute_eac_etc_forecast(
    filters: EacEtcForecastFilter,
    projects_db: Session,
    attendance_db: Session,
    reimbursement_db: Session,
) -> EacEtcForecastResponse:
    """Return the paginated EAC / ETC Forecast payload."""
    as_of = _month_end(filters.as_of_year, filters.as_of_month)
    as_of_label = f"{_MONTH_NAMES[filters.as_of_month - 1]} {filters.as_of_year}"

    snapshots = compute_project_snapshots(
        as_of=as_of,
        project=filters.project,
        projects_db=projects_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
    )

    # Largest expected overrun first (most negative VAC = highest EAC
    # relative to BAC).
    snapshots.sort(
        key=lambda s: (
            -(compute_eac_etc(s.bac, s.pv, s.ev, s.ac, filters.formula_variant)[0]),
            s.project_name.lower(),
        )
    )
    total_count = len(snapshots)

    start = (filters.page - 1) * filters.page_size
    end = start + filters.page_size
    page = snapshots[start:end]

    records = [_to_record(s, as_of_label, filters.formula_variant) for s in page]
    return build_eac_etc_forecast(
        records=records,
        page=filters.page,
        page_size=filters.page_size,
        total_count=total_count,
    )
