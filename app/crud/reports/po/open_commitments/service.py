"""Service orchestrator for the Open Commitments by Project report.

Pulls per-PO commitment inputs from the projects DB, classifies each
PO as ``open`` / ``wip`` / ``billed`` via two attendance-DB lookups,
then rolls everything up to one record per project.
"""

from __future__ import annotations

import json
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.crud.reports.builders import build_open_commitments_by_project
from app.crud.reports.po.open_commitments.formulas import (
    po_commitment,
    round_money,
)
from app.crud.reports.po.open_commitments.queries import (
    get_billed_amount_by_project,
    get_billed_amount_by_project_in_circles,
    get_circle_ids_by_search,
    get_po_rows_by_project,
    get_pos_in_circles,
    get_pos_with_paid_invoices,
    get_pos_with_worksites,
)
from app.schemas.reports._common import ProjectRef
from app.schemas.reports.po import (
    OpenCommitmentsByProjectFilter,
    OpenCommitmentsByProjectRecord,
    OpenCommitmentsByProjectResponse,
)
from app.utils.utils import apply_numeric_filters_to_records


def _project_code(project_id: int) -> str:
    return f"PRJ-{project_id}"


def _parse_numeric_filter(raw: Optional[str]) -> Optional[dict]:
    """Parse a JSON numeric-filter query-param, swallowing bad JSON."""
    if not raw:
        return None
    try:
        params = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return params if isinstance(params, dict) else None


def compute_open_commitments_by_project(
    filters: OpenCommitmentsByProjectFilter,
    projects_db: Session,
    attendance_db: Session,
) -> OpenCommitmentsByProjectResponse:
    """Compute the paginated Open Commitments by Project payload."""
    po_rows = get_po_rows_by_project(projects_db, filters.project)

    # Cross-DB classification — collect ids first, then look them up
    # in the attendance DB.
    po_ids = [r.po_id for r in po_rows]
    project_ids = list({r.project_id for r in po_rows})

    # Circle scoping: when supplied, restrict the PO universe to POs
    # that have at least one work-site in a matching circle. Open POs
    # (no work-sites) are excluded by construction.
    circle_ids = get_circle_ids_by_search(projects_db, filters.circle)
    circle_filter_active = filters.circle is not None and filters.circle.strip() != ""

    if circle_filter_active:
        if not circle_ids:
            # Filter supplied but matched zero circles → empty report.
            return build_open_commitments_by_project(
                records=[],
                page=filters.page,
                page_size=filters.page_size,
                total_count=0,
            )
        pos_in_circle = get_pos_in_circles(attendance_db, po_ids, circle_ids)
        po_rows = [r for r in po_rows if r.po_id in pos_in_circle]
        po_ids = [r.po_id for r in po_rows]
        project_ids = list({r.project_id for r in po_rows})

    pos_with_worksites = get_pos_with_worksites(attendance_db, po_ids)
    pos_with_paid = get_pos_with_paid_invoices(attendance_db, po_ids)
    if circle_filter_active:
        billed_by_project = get_billed_amount_by_project_in_circles(
            attendance_db, project_ids, circle_ids
        )
    else:
        billed_by_project = get_billed_amount_by_project(attendance_db, project_ids)

    # Per-project accumulator.
    acc: Dict[int, Dict[str, float | int | str]] = {}
    for row in po_rows:
        pid = row.project_id
        bucket = acc.setdefault(
            pid,
            {
                "project_name": row.project_name,
                "open_pos": 0,
                "total_committed": 0.0,
                "open_commitment": 0.0,
                "wip": 0.0,
            },
        )

        commitment = po_commitment(row.po_quantity, row.amount_sum)
        bucket["total_committed"] = float(bucket["total_committed"]) + commitment

        has_worksite = row.po_id in pos_with_worksites
        has_paid = row.po_id in pos_with_paid

        if not has_worksite:
            bucket["open_pos"] = int(bucket["open_pos"]) + 1
            bucket["open_commitment"] = float(bucket["open_commitment"]) + commitment
        elif not has_paid:
            # In-progress: scoped to work-sites but no PAID invoice yet.
            bucket["wip"] = float(bucket["wip"]) + commitment

    records: List[OpenCommitmentsByProjectRecord] = []
    for pid, b in acc.items():
        records.append(
            OpenCommitmentsByProjectRecord(
                project=ProjectRef(
                    id=pid,
                    project_code=_project_code(pid),
                    project_name=str(b["project_name"]),
                ),
                open_pos=int(b["open_pos"]),
                total_committed=round_money(float(b["total_committed"])),
                billed=round_money(billed_by_project.get(pid, 0.0)),
                open_commitment=round_money(float(b["open_commitment"])),
                wip=round_money(float(b["wip"])),
            )
        )

    # Application-level numeric filters on every amount column.
    for field_name, raw in (
        ("total_committed", filters.total_committed_filter),
        ("billed", filters.billed_filter),
        ("open_commitment", filters.open_commitment_filter),
        ("wip", filters.wip_filter),
    ):
        params = _parse_numeric_filter(raw)
        if params:
            records = apply_numeric_filters_to_records(records, field_name, params)

    # Highest commitment first, then alphabetical project name.
    records.sort(key=lambda r: (-r.total_committed, r.project.project_name.lower()))

    total_count = len(records)
    page = filters.page
    page_size = filters.page_size
    start = (page - 1) * page_size
    end = start + page_size
    page_records = records[start:end]

    return build_open_commitments_by_project(
        records=page_records,
        page=page,
        page_size=page_size,
        total_count=total_count,
    )
