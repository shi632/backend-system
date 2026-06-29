"""
Bulk Invoice Helper Functions
Data fetching and mapping utilities for bulk invoice operations
"""
from typing import Dict, List, Tuple

from sqlalchemy.orm import Session

from app.models.model import (
    PurchaseOrder,
    Site,
    WCCSubmission,
    WorkSite,
)


def fetch_invoice_reference_data(
    projects_db: Session,
    po_numbers: List[str],
    site_ids: List[str],
) -> Tuple[Dict, Dict]:
    """
    Fetch reference data from projects database for invoice bulk upload.
    
    Returns:
        Tuple of (po_map, site_map)
    """
    pos = projects_db.query(PurchaseOrder).filter(PurchaseOrder.po_number.in_(po_numbers)).all()
    po_map = {po.po_number: po.id for po in pos}

    sites = projects_db.query(Site).filter(Site.site_id.in_(site_ids)).all()
    site_map = {site.site_id: site.id for site in sites}

    return po_map, site_map


def fetch_invoice_work_site_data(
    attendance_db: Session,
    po_ids: List[int],
    site_ids: List[int],
) -> Dict:
    """
    Fetch work sites for invoice processing.
    
    Returns:
        work_site_map: (PO ID, Site ID) -> Work Site ID mapping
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

    return work_site_map


def fetch_wcc_bundles(
    attendance_db: Session,
    bundle_ids: List[int],
    work_site_ids: List[int],
) -> Dict:
    """
    Fetch WCC submissions by bundle and work site.
    
    Returns:
        wcc_bundle_map: (bundle_id, work_site_id) -> List of WCC submissions
    """
    wcc_submissions = (
        attendance_db.query(WCCSubmission)
        .filter(
            WCCSubmission.wcc_bundle_id.in_(bundle_ids),
            WCCSubmission.work_site_id.in_(work_site_ids),
            WCCSubmission.wcc_status >= 3  # ACCEPTED
        )
        .all()
    )
    
    wcc_bundle_map = {}
    for wcc in wcc_submissions:
        key = (wcc.wcc_bundle_id, wcc.work_site_id)
        if key not in wcc_bundle_map:
            wcc_bundle_map[key] = []
        wcc_bundle_map[key].append(wcc)
    
    return wcc_bundle_map
