"""
Bulk WCC Helper Functions
Data fetching and mapping utilities for bulk operations
"""
from typing import Dict, List, Tuple

from sqlalchemy.orm import Session

from app.models.model import (
    Activity,
    AssignWork,
    PurchaseOrder,
    Site,
    Type,
    WCCSubmission,
    WorkSite,
    WorkSiteActivity,
)


def fetch_reference_data(
    projects_db: Session,
    po_numbers: List[str],
    site_ids: List[str],
    type_names: List[str],
    activity_names: List[str],
) -> Tuple[Dict, Dict, Dict, Dict]:
    """
    Fetch reference data from projects database.
    
    Returns:
        Tuple of (po_map, site_map, type_map, activity_map)
    """
    pos = projects_db.query(PurchaseOrder).filter(PurchaseOrder.po_number.in_(po_numbers)).all()
    po_map = {po.po_number: po.id for po in pos}

    sites = projects_db.query(Site).filter(Site.site_id.in_(site_ids)).all()
    site_map = {site.site_id: site.id for site in sites}

    types = projects_db.query(Type).filter(Type.name.in_(type_names)).all()
    type_map = {t.name: t.id for t in types}

    activities = projects_db.query(Activity).filter(Activity.name.in_(activity_names)).all()
    activity_map = {a.name: a.id for a in activities}

    return po_map, site_map, type_map, activity_map


def fetch_work_site_data(
    attendance_db: Session,
    po_ids: List[int],
    site_ids: List[int],
) -> Tuple[Dict, List[int], Dict]:
    """
    Fetch work sites and work site activities.
    
    Returns:
        Tuple of (work_site_map, work_site_ids, wsa_map)
    """
    work_sites = (
        attendance_db.query(WorkSite)
        .filter(
            WorkSite.purchase_order_id.in_(po_ids),
            WorkSite.site_id.in_(site_ids),
        )
        .all()
    )
    work_site_map = {(ws.purchase_order_id, ws.site_id): ws.id for ws in work_sites}
    work_site_ids = [ws.id for ws in work_sites]

    wsas = (
        attendance_db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.work_site_id.in_(work_site_ids))
        .all()
    )
    wsa_map = {(wsa.work_site_id, wsa.type_id, wsa.activity_id): wsa.id for wsa in wsas}

    return work_site_map, work_site_ids, wsa_map


def fetch_assignments_by_bundle(
    attendance_db: Session,
    work_site_ids: List[int],
    bundle_ids: List[int],
) -> Tuple[Dict, Dict]:
    """
    Fetch work assignments and their WCC submissions filtered by bundle IDs.
    
    Returns:
        Tuple of (assignment_map, wcc_submission_map)
        Keys are (work_site_id, wsa_id, bundle_id)
    """
    assignments = (
        attendance_db.query(AssignWork)
        .join(WCCSubmission, AssignWork.wcc_current_id == WCCSubmission.id)
        .filter(
            AssignWork.work_site_id.in_(work_site_ids),
            WCCSubmission.wcc_bundle_id.in_(bundle_ids),
        )
        .all()
    )
    
    assignment_map = {}
    wcc_submission_map = {}
    
    for assign in assignments:
        wcc_sub = (
            attendance_db.query(WCCSubmission)
            .filter(WCCSubmission.id == assign.wcc_current_id)
            .first()
        )
        if wcc_sub:
            key = (assign.work_site_id, assign.work_id, wcc_sub.wcc_bundle_id)
            assignment_map[key] = assign
            wcc_submission_map[key] = wcc_sub

    return assignment_map, wcc_submission_map
