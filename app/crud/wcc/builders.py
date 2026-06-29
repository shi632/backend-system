"""
Builder utilities for WCC API responses
"""
from datetime import date as date_type
from typing import Optional

from app.crud.wcc.constants import get_wcc_status_label
from app.models.model import (
    AssignWork,
    Circle,
    Client,
    Employee,
    Project,
    PurchaseOrder,
    Site,
    WCCSubmission,
    WorkSite,
)
from app.schemas.wcc import (
    AssigneeDetail,
    CircleInfo,
    ClientInfo,
    InvoiceInfo,
    POInfo,
    ProjectInfo,
    SiteInfo,
    StatusLabel,
    WCCRecord,
)


def build_po_info(
    po: Optional[PurchaseOrder],
    project: Optional[Project],
    circle: Optional[Circle],
    client: Optional[Client],
) -> POInfo:
    """Build PO information"""
    if not po:
        return POInfo(
            po_id=0,
            po_number="",
            po_date=None,
            quantity=None,
            remaining_qty=None,
            used_qty=None,
            location=None,
            valid_from=None,
            valid_to=None,
            client_id=ClientInfo(id="", name=""),
            project=ProjectInfo(id=0, name=""),
            circle=CircleInfo(id=0, name=""),
        )
    
    return POInfo(
        po_id=po.id,
        po_number=po.po_number or "",
        po_date=po.po_date,
        quantity=po.quantity,
        remaining_qty=None,  # Not tracked at PO level
        used_qty=None,  # Not tracked at PO level
        location=po.location,
        valid_from=po.valid_from,
        valid_to=po.valid_to,
        client_id=ClientInfo(
            id=str(client.id) if client else "",
            name=client.company_name if client else ""
        ),
        project=ProjectInfo(
            id=project.id if project else 0,
            name=project.name if project else ""
        ),
        circle=CircleInfo(
            id=circle.id if circle else 0,
            name=circle.name if circle else ""
        ),
    )


def build_site_info(
    site: Optional[Site], 
    work_site: WorkSite,
    assignees: list = None
) -> SiteInfo:
    """Build site information with assignees"""
    if assignees is None:
        assignees = []
    
    return SiteInfo(
        work_site_id=work_site.id,
        site_uid=site.id if site else None,
        site_id=site.site_id if site else None,
        site_name=site.name if site else None,
        assignees=assignees,
    )


def build_wcc_record(
    work_assignment: AssignWork,
    wcc_submission: Optional[WCCSubmission],
    site: Optional[Site],
    work_site: WorkSite,
    assignees: list = None,
    wcc_status_override: int = None,
    work_done_total: float = None,
) -> WCCRecord:
    """
    Build a complete WCC record from work assignment and optional WCC submission.
    Uses WCCSubmission data if available, otherwise falls back to AssignWork data.
    """
    if assignees is None:
        assignees = []
    
    # WCC status: use override if provided, otherwise from AssignWork
    if wcc_status_override is not None:
        wcc_status_code = wcc_status_override
    else:
        wcc_status_code = work_assignment.wcc_status if work_assignment.wcc_status is not None else 0
    
    wcc_status_label = get_wcc_status_label(wcc_status_code)
    
    # Use WCCSubmission data if it exists, otherwise use defaults/None
    if wcc_submission:
        wcc_id = wcc_submission.id
        wcc_bundle_id = wcc_submission.wcc_bundle_id
        wcc_sign_completion_dt = wcc_submission.wcc_sign_completion_dt
        work_done = work_done_total if work_done_total is not None else (wcc_submission.work_done or 0.0)
        wcc_submit_date = wcc_submission.wcc_submit_date
        wcc_recieve_date = wcc_submission.wcc_recieve_date
        wcc_no = wcc_submission.wcc_no
        wcc_recieving_amt = wcc_submission.wcc_recieving_amt
        remarks = wcc_submission.remarks
        invoice_no = wcc_submission.invoice_no
    else:
        # No WCC submission yet - use work_site ID as placeholder
        wcc_id = work_site.id
        wcc_bundle_id = None
        wcc_sign_completion_dt = None
        work_done = work_done_total if work_done_total is not None else 0.0
        wcc_submit_date = None
        wcc_recieve_date = None
        wcc_no = None
        wcc_recieving_amt = None
        remarks = None
        invoice_no = None
    
    return WCCRecord(
        wcc_id=wcc_id,
        wcc_bundle_id=wcc_bundle_id,
        wcc_sign_completion_dt=wcc_sign_completion_dt,
        work_done=work_done,
        wcc_submit_date=wcc_submit_date,
        wcc_recieve_date=wcc_recieve_date,
        wcc_status=StatusLabel(code=wcc_status_code, label=wcc_status_label),
        wcc_no=wcc_no,
        wcc_recieving_amt=wcc_recieving_amt,
        date=wcc_sign_completion_dt,
        site=build_site_info(site, work_site, assignees),
        remarks=remarks,
        invoice=InvoiceInfo(invoice_no=invoice_no),
    )
