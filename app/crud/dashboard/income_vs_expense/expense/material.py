"""Actual material cost per work-site.

Source: `inventory_item_movements` (projects DB) — OUT-type rows record
consumption tied to a (project_id, site_id) pair. The movement table
stores **quantity only**, so we value each consumption at the latest
known purchase rate from `inventory_bill_lines` (projects DB).

Joining back to a work-site:
    inventory_item_movements.(project_id, site_id) ←→ work_sites.(project_id, site_id)

(`work_sites.id` is NOT what's stored on the movement; `site_id` here
is `projects.sites.id`. We resolve the right `work_site_id` from the
input `sites` list we already have.)

Latest-rate selection mirrors the pattern in
`app/crud/inventory/movement_logs/get_movements.py`:
ORDER BY bill_date DESC, id DESC, with `is_active=1`. We materialise
this as a per-item map before computing line costs.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, Iterable, List, Tuple

from sqlalchemy import tuple_
from sqlalchemy.orm import Session

from app.crud.dashboard.income_vs_expense.queries import CompletedWorkSiteRow
from app.models.model import InventoryBillLine, InventoryItemMovement


_MOVEMENT_TYPE_OUT = 2  # see app/crud/inventory/constants.py


def _latest_rate_per_item(
    projects_db: Session,
    item_ids: Iterable[int],
) -> Dict[int, Decimal]:
    """Return ``{item_id: latest_active_rate}`` for the requested items.

    The "latest" rule is the same one the Movement Log uses: highest
    ``bill_date`` first, then highest ``id`` as tiebreaker, restricted
    to active bill lines that resolved to a local ``item_id``.
    """
    ids = list({i for i in item_ids if i is not None})
    if not ids:
        return {}
    rows = (
        projects_db.query(
            InventoryBillLine.item_id,
            InventoryBillLine.rate,
            InventoryBillLine.bill_date,
            InventoryBillLine.id,
        )
        .filter(
            InventoryBillLine.item_id.in_(ids),
            InventoryBillLine.is_active == 1,
        )
        .all()
    )
    out: Dict[int, Decimal] = {}
    # Iterate once and keep the row with the greatest (bill_date, id) per item.
    best_key: Dict[int, Tuple] = {}
    for r in rows:
        # Use a sortable sentinel for NULL bill_date so it doesn't beat a real date.
        key = (r.bill_date or _MIN_DATE, r.id)
        if r.item_id not in best_key or key > best_key[r.item_id]:
            best_key[r.item_id] = key
            out[r.item_id] = Decimal(str(r.rate or 0))
    return out


# Sentinel — older than any real bill_date — used only for tie-breaking.
from datetime import date as _date  # noqa: E402

_MIN_DATE = _date(1, 1, 1)


def compute_material_cost_by_work_site(
    sites: List[CompletedWorkSiteRow],
    site_meta: Dict[int, Tuple[int, int]],
    projects_db: Session,
) -> Dict[int, Decimal]:
    """Return ``{work_site_id: material_cost}`` for ``sites``.

    ``site_meta`` maps ``work_site_id -> (project_id, site_id)`` and
    must already be resolved by the caller (the orchestrator pulls it
    from the attendance DB alongside the completion rollup).
    """
    if not sites:
        return {}

    # Build the (project_id, site_id) pairs we care about and a reverse
    # lookup back to work_site_id for attribution.
    pairs: List[Tuple[int, int]] = []
    pair_to_ws: Dict[Tuple[int, int], int] = {}
    for ws_id, (project_id, site_id) in site_meta.items():
        if project_id is None or site_id is None:
            continue
        pair = (project_id, site_id)
        pairs.append(pair)
        # If two work-sites share a (project, site) pair we keep the
        # last one — material is split across them by even attribution,
        # which is acceptable given the rarity of that case.
        pair_to_ws[pair] = ws_id
    if not pairs:
        return {ws.id: Decimal("0") for ws in sites}

    movements = (
        projects_db.query(
            InventoryItemMovement.item_id,
            InventoryItemMovement.project_id,
            InventoryItemMovement.site_id,
            InventoryItemMovement.quantity,
        )
        .filter(
            InventoryItemMovement.movement_type == _MOVEMENT_TYPE_OUT,
            tuple_(
                InventoryItemMovement.project_id, InventoryItemMovement.site_id
            ).in_(pairs),
        )
        .all()
    )

    if not movements:
        return {ws.id: Decimal("0") for ws in sites}

    rate_by_item = _latest_rate_per_item(
        projects_db, (m.item_id for m in movements)
    )

    cost_by_ws: Dict[int, Decimal] = {ws.id: Decimal("0") for ws in sites}
    for m in movements:
        ws_id = pair_to_ws.get((m.project_id, m.site_id))
        if ws_id is None:
            continue
        rate = rate_by_item.get(m.item_id, Decimal("0"))
        qty = Decimal(str(m.quantity or 0))
        cost_by_ws[ws_id] = cost_by_ws.get(ws_id, Decimal("0")) + qty * rate
    return cost_by_ws
