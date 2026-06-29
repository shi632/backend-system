"""
Data fetching utilities for WCC API
"""
from typing import Dict, List, Optional, Set

from sqlalchemy.orm import Session

from app.models.model import (
    Activity,
    Client,
    Employee,
    Project,
    PurchaseOrder,
    Site,
    Type,
)


def fetch_po_data(
    *,
    projects_db: Session,
    po_id: int
) -> Dict:
    """
    Fetch purchase order with related data.
    
    Args:
        projects_db: Projects database session
        po_id: Purchase order ID
        
    Returns:
        Dict with PO and related reference data
    """
    # Fetch PO
    po = projects_db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    
    if not po:
        return {
            'po': None,
            'project': None,
            'circle': None,
            'client': None,
        }
    
    # Fetch related data
    project = None
    client = None
    
    if po.project_id:
        project = projects_db.query(Project).filter(Project.id == po.project_id).first()
        
        if project and project.client_id:
            client = projects_db.query(Client).filter(Client.id == project.client_id).first()
    
    # Note: Circle is tracked at WorkSite level, not at PO level
    # POs can have multiple circles via POCircle junction table
    
    return {
        'po': po,
        'project': project,
        'circle': None,  # Circle info is at work site level, not PO level
        'client': client,
    }


def fetch_sites_data(
    *,
    projects_db: Session,
    site_ids: Set[int]
) -> Dict[int, Site]:
    """
    Fetch sites data.
    
    Args:
        projects_db: Projects database session
        site_ids: Set of site IDs
        
    Returns:
        Dict mapping site_id -> Site object
    """
    if not site_ids:
        return {}
    
    sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    return {site.id: site for site in sites}
