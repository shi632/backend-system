"""WIP PO-activity total — single source of truth for in-flight work-done value.

An assignment is counted when it is currently in WIP status and its
``started_at`` falls inside the requested window. Each such assignment
contributes the ``po_type_activities.amount`` it would earn on
completion, resolved cross-DB the same way ``move_to_draft`` snapshots
amounts onto ``WorkDoneSubmission``:

    AssignWork (status=WIP, started_at in [start, end))
        -> WorkSiteActivity (type_id, activity_id)
        -> WorkSite.purchase_order_id
        -> POType (purchase_order_id, type_id) -> po_type_id
        -> POTypeActivity (po_type_id, activity_id) -> amount

Lives in the work_done module so any caller that needs in-flight
work-done value (dashboard tiles, work-done analytics, etc.) shares
the same definition.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Tuple

from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.crud.work.helpers import STATUSES as WORK_SITE_STATUSES
from app.models.model import (
    AssignWork,
    POType,
    POTypeActivity,
    WorkSite,
    WorkSiteActivity,
)


_WIP_STATUS = WORK_SITE_STATUSES["WIP"]  # 3


def _fetch_wip_assignments_in_window(
    attendance_db: Session,
    start: datetime,
    end: datetime,
) -> List[Tuple[int, int, int]]:
    """Return ``(work_site_id, type_id, activity_id)`` per WIP assignment.

    An assignment is included when it is currently in WIP status and
    its ``started_at`` is in ``[start, end)``. We project only the
    columns needed to look the PO-activity amount up cross-DB, so the
    result stays small even on large attendance tables.
    """
    rows = (
        attendance_db.query(
            AssignWork.work_site_id,
            WorkSiteActivity.type_id,
            WorkSiteActivity.activity_id,
        )
        .join(WorkSiteActivity, WorkSiteActivity.id == AssignWork.work_id)
        .filter(
            AssignWork.status == _WIP_STATUS,
            AssignWork.started_at.isnot(None),
            AssignWork.started_at >= start,
            AssignWork.started_at < end,
        )
        .all()
    )
    return [(r.work_site_id, r.type_id, r.activity_id) for r in rows]


def _fetch_purchase_order_by_work_site(
    attendance_db: Session,
    work_site_ids: List[int],
) -> Dict[int, int]:
    """Return ``{work_site_id: purchase_order_id}`` for the given sites."""
    if not work_site_ids:
        return {}
    rows = (
        attendance_db.query(WorkSite.id, WorkSite.purchase_order_id)
        .filter(WorkSite.id.in_(work_site_ids))
        .all()
    )
    return {r.id: r.purchase_order_id for r in rows}


def _fetch_po_type_map(
    projects_db: Session,
    purchase_order_ids: List[int],
    type_ids: List[int],
) -> Dict[Tuple[int, int], int]:
    """Return ``{(purchase_order_id, type_id): po_type_id}``.

    Mirrors the lookup used by ``move_to_draft`` so the resolution
    matches what the system would snapshot onto a WorkDoneSubmission
    when this assignment eventually transitions to draft.
    """
    if not purchase_order_ids or not type_ids:
        return {}
    rows = (
        projects_db.query(POType.id, POType.purchase_order_id, POType.type_id)
        .filter(
            and_(
                POType.purchase_order_id.in_(purchase_order_ids),
                POType.type_id.in_(type_ids),
                POType.is_active == 1,
            )
        )
        .all()
    )
    return {(r.purchase_order_id, r.type_id): r.id for r in rows}


def _fetch_po_type_activity_amounts(
    projects_db: Session,
    po_type_ids: List[int],
    activity_ids: List[int],
) -> Dict[Tuple[int, int], Decimal]:
    """Return ``{(po_type_id, activity_id): amount}`` for active rows."""
    if not po_type_ids or not activity_ids:
        return {}
    rows = (
        projects_db.query(
            POTypeActivity.po_type_id,
            POTypeActivity.activity_id,
            POTypeActivity.amount,
        )
        .filter(
            and_(
                POTypeActivity.po_type_id.in_(po_type_ids),
                POTypeActivity.activity_id.in_(activity_ids),
                POTypeActivity.is_active == 1,
            )
        )
        .all()
    )
    return {
        (r.po_type_id, r.activity_id): Decimal(str(r.amount or 0)) for r in rows
    }


def compute_wip_po_activity_total(
    attendance_db: Session,
    projects_db: Session,
    start: datetime,
    end: datetime,
) -> Decimal:
    """Return the sum of PO-activity amounts for WIP assignments in the window.

    Resolution chain matches ``move_to_draft``:

        AssignWork (status=WIP, started_at in [start, end))
            -> WorkSiteActivity (type_id, activity_id)
            -> WorkSite.purchase_order_id
            -> POType (purchase_order_id, type_id) -> po_type_id
            -> POTypeActivity (po_type_id, activity_id) -> amount
    """
    wip_rows = _fetch_wip_assignments_in_window(attendance_db, start, end)
    if not wip_rows:
        return Decimal("0")

    work_site_ids = list({r[0] for r in wip_rows})
    type_ids = list({r[1] for r in wip_rows})
    activity_ids = list({r[2] for r in wip_rows})

    po_by_ws = _fetch_purchase_order_by_work_site(attendance_db, work_site_ids)
    purchase_order_ids = list({po for po in po_by_ws.values() if po is not None})

    po_type_map = _fetch_po_type_map(projects_db, purchase_order_ids, type_ids)
    po_type_ids = list(set(po_type_map.values()))
    amount_map = _fetch_po_type_activity_amounts(
        projects_db, po_type_ids, activity_ids
    )

    total = Decimal("0")
    for work_site_id, type_id, activity_id in wip_rows:
        purchase_order_id = po_by_ws.get(work_site_id)
        if purchase_order_id is None:
            continue
        po_type_id = po_type_map.get((purchase_order_id, type_id))
        if po_type_id is None:
            continue
        total += amount_map.get((po_type_id, activity_id), Decimal("0"))
    return total
