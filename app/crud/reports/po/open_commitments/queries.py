"""SQL helpers for the Open Commitments by Project report.

Each helper is scoped to a single SQLAlchemy ``Session`` (i.e. a
single database engine) so we never cross-engine-join. Results are
stitched together in :mod:`.service`.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.model import (
    Circle,
    InvoiceSubmission,
    POType,
    POTypeActivity,
    Project,
    PurchaseOrder,
    WorkSite,
)


# Mirror of ``app.crud.invoices.constants.INVOICE_STATUS_PAID`` — the
# invoice lifecycle uses 1=Submitted, 2=Accepted, 3=Rejected, 4=Paid.
INVOICE_STATUS_PAID = 4


# ---------------------------------------------------------------------------
# projects DB
# ---------------------------------------------------------------------------


def get_po_rows_by_project(
    projects_db: Session,
    project_filter: Optional[str],
) -> List[Tuple[int, str, int, Optional[int], float]]:
    """Return one row per active PO with project & commitment inputs.

    Each row is ``(project_id, project_name, po_id, po_quantity,
    activity_amount_sum)``. The amount sum is taken over all active
    ``po_type_activity`` rows joined via active ``po_type`` rows.
    """
    q = (
        projects_db.query(
            Project.id.label("project_id"),
            Project.name.label("project_name"),
            PurchaseOrder.id.label("po_id"),
            PurchaseOrder.quantity.label("po_quantity"),
            func.coalesce(func.sum(POTypeActivity.amount), 0.0).label("amount_sum"),
        )
        .join(PurchaseOrder, PurchaseOrder.project_id == Project.id)
        .outerjoin(
            POType,
            (POType.purchase_order_id == PurchaseOrder.id)
            & (POType.is_active == 1),
        )
        .outerjoin(
            POTypeActivity,
            (POTypeActivity.po_type_id == POType.id)
            & (POTypeActivity.is_active == 1),
        )
        .filter(Project.is_active == 1, PurchaseOrder.is_active == 1)
        .group_by(Project.id, Project.name, PurchaseOrder.id, PurchaseOrder.quantity)
    )

    if project_filter:
        needle = project_filter.strip()
        if needle:
            like = f"%{needle.lower()}%"
            # Match against either the project name or the synthetic
            # ``PRJ-{id}`` project code.
            code_like = needle.lower().replace("prj-", "").strip()
            filters = [func.lower(Project.name).like(like)]
            if code_like.isdigit():
                filters.append(Project.id == int(code_like))
            q = q.filter(or_(*filters))

    return q.all()


# ---------------------------------------------------------------------------
# attendance DB
# ---------------------------------------------------------------------------


def get_pos_with_worksites(
    attendance_db: Session,
    po_ids: List[int],
) -> Set[int]:
    """Return the subset of ``po_ids`` that have ≥1 ``work_sites`` row."""
    if not po_ids:
        return set()
    rows = (
        attendance_db.query(WorkSite.purchase_order_id)
        .filter(WorkSite.purchase_order_id.in_(po_ids))
        .distinct()
        .all()
    )
    return {r[0] for r in rows if r[0] is not None}


def get_pos_with_paid_invoices(
    attendance_db: Session,
    po_ids: List[int],
) -> Set[int]:
    """Return the subset of ``po_ids`` with ≥1 PAID invoice.

    An invoice is attributed to a PO via its ``work_site``'s
    ``purchase_order_id``.
    """
    if not po_ids:
        return set()
    rows = (
        attendance_db.query(WorkSite.purchase_order_id)
        .join(InvoiceSubmission, InvoiceSubmission.work_site_id == WorkSite.id)
        .filter(
            WorkSite.purchase_order_id.in_(po_ids),
            InvoiceSubmission.invoice_status == INVOICE_STATUS_PAID,
        )
        .distinct()
        .all()
    )
    return {r[0] for r in rows if r[0] is not None}


def get_billed_amount_by_project(
    attendance_db: Session,
    project_ids: List[int],
) -> Dict[int, float]:
    """Return ``{project_id: Σ paid invoice_amount}`` for the given projects."""
    if not project_ids:
        return {}
    rows = (
        attendance_db.query(
            WorkSite.project_id,
            func.coalesce(func.sum(InvoiceSubmission.invoice_amount), 0.0),
        )
        .join(InvoiceSubmission, InvoiceSubmission.work_site_id == WorkSite.id)
        .filter(
            WorkSite.project_id.in_(project_ids),
            InvoiceSubmission.invoice_status == INVOICE_STATUS_PAID,
        )
        .group_by(WorkSite.project_id)
        .all()
    )
    return {pid: float(total or 0.0) for pid, total in rows if pid is not None}


def get_circle_ids_by_search(
    projects_db: Session,
    circle: Optional[str],
) -> Optional[List[int]]:
    """Resolve a circle code/name substring to a list of circle ids.

    Returns ``None`` when no filter is supplied (= "any circle"). An
    empty list means the filter was supplied but matched nothing —
    callers should treat that as a no-op miss (no POs).
    """
    if not circle:
        return None
    needle = circle.strip()
    if not needle:
        return None
    like = f"%{needle.lower()}%"
    rows = (
        projects_db.query(Circle.id)
        .filter(
            Circle.is_active == 1,
            or_(
                func.lower(Circle.code).like(like),
                func.lower(Circle.name).like(like),
            ),
        )
        .all()
    )
    return [r[0] for r in rows]


def get_pos_in_circles(
    attendance_db: Session,
    po_ids: List[int],
    circle_ids: List[int],
) -> Set[int]:
    """Return POs that have ≥1 ``work_sites`` row in the given circles."""
    if not po_ids or not circle_ids:
        return set()
    rows = (
        attendance_db.query(WorkSite.purchase_order_id)
        .filter(
            WorkSite.purchase_order_id.in_(po_ids),
            WorkSite.circle_id.in_(circle_ids),
        )
        .distinct()
        .all()
    )
    return {r[0] for r in rows if r[0] is not None}


def get_billed_amount_by_project_in_circles(
    attendance_db: Session,
    project_ids: List[int],
    circle_ids: List[int],
) -> Dict[int, float]:
    """Same as :func:`get_billed_amount_by_project` but circle-scoped."""
    if not project_ids or not circle_ids:
        return {}
    rows = (
        attendance_db.query(
            WorkSite.project_id,
            func.coalesce(func.sum(InvoiceSubmission.invoice_amount), 0.0),
        )
        .join(InvoiceSubmission, InvoiceSubmission.work_site_id == WorkSite.id)
        .filter(
            WorkSite.project_id.in_(project_ids),
            WorkSite.circle_id.in_(circle_ids),
            InvoiceSubmission.invoice_status == INVOICE_STATUS_PAID,
        )
        .group_by(WorkSite.project_id)
        .all()
    )
    return {pid: float(total or 0.0) for pid, total in rows if pid is not None}
