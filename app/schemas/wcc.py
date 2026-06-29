"""
Pydantic schemas for WCC (Work Completion Certificate) API
"""
from datetime import date as date_type
from typing import List, Optional

from pydantic import BaseModel, Field, RootModel

from app.schemas.common import NumericFilterParams
from app.validators.common_validators import PaginationSchema


class WCCFilters(PaginationSchema):
    """Filters for WCC records API"""
    from_date: Optional[str] = Field(None, description="Start date filter for WCC submission date (YYYY-MM-DD)")
    to_date: Optional[str] = Field(None, description="End date filter for WCC submission date (YYYY-MM-DD)")
    date: Optional[str] = Field(None, description="Specific WCC submission date filter (YYYY-MM-DD)")
    date_filter: Optional[str] = Field(None, description="Date range filter for WCC submission date: 'today', 'last_7_days', 'this_month', 'previous_month', 'previous_quarter', 'previous_year'")
    site_id: Optional[str] = Field(None, description="Comma-separated site IDs")
    wcc_no: Optional[str] = Field(None, description="Comma-separated WCC numbers")
    sign_completion_date: Optional[str] = Field(None, description="Specific sign completion date filter (YYYY-MM-DD)")
    wcc_submit_date: Optional[str] = Field(None, description="Specific WCC submit date filter (YYYY-MM-DD)")
    wcc_recieve_date: Optional[str] = Field(None, description="Specific WCC receive date filter (YYYY-MM-DD)")
    wcc_status: Optional[str] = Field(
        None, 
        description="WCC status filter: 0=Not Ready, 1=Ready, 2=Submitted, 3=Accepted, 4=Rejected, 5=Rejected with Amendment"
    )
    columns: Optional[str] = Field(None, description="Comma-separated column names")
    is_all: Optional[bool] = Field(False, description="Return all records without pagination")
    
    # View type filter
    view_type: Optional[str] = Field(
        "all", 
        description="View type: 'all' (default), 'pending', 'completed'"
    )
    
    # Numeric filters
    work_done_filter: Optional[str] = Field(
        None, 
        description="JSON string for work done numeric filter. Example: {\"operator\": \"gte\", \"value\": 100.0}"
    )
    wcc_recieving_amt_filter: Optional[str] = Field(
        None,
        description="JSON string for WCC receiving amount numeric filter"
    )


class StatusLabel(BaseModel):
    """Status with code and label"""
    code: int = Field(..., description="Status code")
    label: str = Field(..., description="Status label")


class WorkDoneStatusInfo(BaseModel):
    """Work done status and amount"""
    amount: Optional[float] = Field(None, description="Amount from po_type_activities")
    status: StatusLabel = Field(..., description="Work done status")


class ActivityDetail(BaseModel):
    """Activity detail with work assignment info"""
    id: int = Field(..., description="Activity ID")
    work_assignment_id: Optional[int] = Field(None, description="Work assignment ID")
    name: str = Field(..., description="Activity name")
    status: Optional[StatusLabel] = Field(None, description="Assignment status")
    work_done: Optional[WorkDoneStatusInfo] = Field(None, description="Work done information")


class TypeDetail(BaseModel):
    """Type with activities"""
    id: int = Field(..., description="Type ID")
    name: str = Field(..., description="Type name")
    activities: List[ActivityDetail] = Field(default_factory=list, description="List of activities")


class VendorInfo(BaseModel):
    """Vendor information"""
    id: Optional[int] = Field(None, description="Vendor ID")
    name: Optional[str] = Field(None, description="Vendor name")
    total_cost: Optional[float] = Field(None, description="Total cost")


class ClaimsInfo(BaseModel):
    """Claims information"""
    id: Optional[int] = Field(None, description="Claim ID")
    claimed_amount: Optional[float] = Field(None, description="Claimed amount")
    disbursed_amount: Optional[float] = Field(None, description="Disbursed amount")


class AssignedByInfo(BaseModel):
    """Assigned by employee info"""
    id: Optional[int] = Field(None, description="Employee ID")
    name: Optional[str] = Field(None, description="Employee name")


class AssigneeDetail(BaseModel):
    """Assignee with work details"""
    id: int = Field(..., description="Employee ID")
    name: str = Field(..., description="Employee name")
    start_date: Optional[str] = Field(None, description="Start date")
    type: List[TypeDetail] = Field(default_factory=list, description="List of types")
    vendor: Optional[VendorInfo] = Field(None, description="Vendor information")
    claims: Optional[ClaimsInfo] = Field(None, description="Claims information")
    total_salary_cost: float = Field(0.0, description="Total salary cost")
    transport: Optional[ClaimsInfo] = Field(None, description="Transport information")
    material: Optional[ClaimsInfo] = Field(None, description="Material information")
    misc: float = Field(0.0, description="Miscellaneous costs")
    total_cost: float = Field(0.0, description="Total cost")
    net_value: float = Field(0.0, description="Net value")
    assigned_by: Optional[AssignedByInfo] = Field(None, description="Assigned by information")


class SiteInfo(BaseModel):
    """Site information"""
    work_site_id: int = Field(..., description="Work site ID")
    site_uid: Optional[int] = Field(None, description="Site UID")
    site_id: Optional[str] = Field(None, description="Site ID")
    site_name: Optional[str] = Field(None, description="Site name")
    assignees: List[AssigneeDetail] = Field(default_factory=list, description="Assignees with work done in draft or submitted status")


class InvoiceInfo(BaseModel):
    """Invoice information"""
    invoice_no: Optional[str] = Field(None, description="Invoice number")


class WCCRecord(BaseModel):
    """Single WCC record"""
    wcc_id: int = Field(..., description="WCC ID")
    wcc_bundle_id: Optional[int] = Field(None, description="WCC bundle ID - groups submissions created in same batch")
    wcc_sign_completion_dt: Optional[date_type] = Field(None, description="Sign-off completion date (YYYY-MM-DD)")
    work_done: float = Field(0.0, description="Total work done amount")
    wcc_submit_date: Optional[date_type] = Field(None, description="WCC submit date (YYYY-MM-DD)")
    wcc_recieve_date: Optional[date_type] = Field(None, description="WCC receive date (YYYY-MM-DD)")
    wcc_status: StatusLabel = Field(..., description="WCC status")
    wcc_no: Optional[str] = Field(None, description="WCC number/reference")
    wcc_recieving_amt: Optional[float] = Field(None, description="WCC receiving amount")
    date: Optional[date_type] = Field(None, description="Date (YYYY-MM-DD)")
    site: SiteInfo = Field(..., description="Site information")
    remarks: Optional[str] = Field(None, description="Remarks")
    invoice: InvoiceInfo = Field(..., description="Invoice information")


class ClientInfo(BaseModel):
    """Client information"""
    id: str = Field(..., description="Client ID")
    name: str = Field(..., description="Client name")


class ProjectInfo(BaseModel):
    """Project information"""
    id: int = Field(..., description="Project ID")
    name: str = Field(..., description="Project name")


class CircleInfo(BaseModel):
    """Circle information"""
    id: int = Field(..., description="Circle ID")
    name: str = Field(..., description="Circle name")


class POInfo(BaseModel):
    """Purchase Order information"""
    po_id: int = Field(..., description="PO ID")
    po_number: str = Field(..., description="PO number")
    po_date: Optional[date_type] = Field(None, description="PO date (YYYY-MM-DD)")
    quantity: Optional[int] = Field(None, description="PO quantity")
    remaining_qty: Optional[int] = Field(None, description="Remaining quantity")
    used_qty: Optional[int] = Field(None, description="Used quantity")
    location: Optional[str] = Field(None, description="PO location")
    valid_from: Optional[date_type] = Field(None, description="Valid from date (YYYY-MM-DD)")
    valid_to: Optional[date_type] = Field(None, description="Valid to date (YYYY-MM-DD)")
    client_id: ClientInfo = Field(..., description="Client information")
    project: ProjectInfo = Field(..., description="Project information")
    circle: CircleInfo = Field(..., description="Circle information")


class WCCRecordsData(BaseModel):
    """Response data for WCC records"""
    page: int = Field(..., description="Current page number")
    page_size: int = Field(..., description="Number of records per page")
    total_count: int = Field(..., description="Total number of records")
    total_records: int = Field(..., description="Total number of records (duplicate for compatibility)")
    total_pages: int = Field(..., description="Total number of pages")
    columns: List[str] = Field(default_factory=list, description="Available columns")
    total_columns: int = Field(0, description="Total number of columns")
    default_columns: List[str] = Field(default_factory=list, description="Default columns")
    wcc_status_bucket: List[StatusLabel] = Field(default_factory=list, description="Available WCC statuses")
    po: POInfo = Field(..., description="Purchase Order information")
    records: List[WCCRecord] = Field(default_factory=list, description="WCC records")


# WCC Submission API Schemas
class WCCSubmitItem(BaseModel):
    """Single WCC submission item"""
    work_site_id: int = Field(..., description="Work site ID", gt=0)
    po_id: int = Field(..., description="Purchase order ID", gt=0)
    status: int = Field(..., description="WCC status to set (2=SUBMITTED)", ge=1, le=5)
    wcc_bundle_id: Optional[int] = Field(None, description="WCC bundle ID for updating specific submission batch")
    # Optional fields to update WCC details
    wcc_sign_completion_dt: Optional[str] = Field(None, description="WCC sign-off completion date (YYYY-MM-DD)")
    wcc_recieve_date: Optional[str] = Field(None, description="WCC receive date (YYYY-MM-DD)")
    wcc_no: Optional[str] = Field(None, description="WCC number/reference")
    wcc_recieving_amt: Optional[float] = Field(None, description="WCC receiving amount")
    remarks: Optional[str] = Field(None, description="WCC remarks/notes")


class WCCSubmitRequest(RootModel[List[WCCSubmitItem]]):
    """Request body for WCC submission - list of work sites to submit WCC for"""
    pass


class WCCSubmitResponseItem(BaseModel):
    """Single WCC submission response item"""
    work_site_id: int = Field(..., description="Work site ID")
    po_id: int = Field(..., description="Purchase order ID")
    status: int = Field(..., description="WCC status")


# --- Bulk WCC Update Schemas ---

class WCCBulkPreview(BaseModel):
    """Request schema for bulk WCC update preview"""
    file_id: str = Field(..., description="Uploaded file ID from /bulk/upload")
    mapped_columns: dict = Field(..., description="Mapping of required columns to file columns")


class WCCBulkImport(BaseModel):
    """Request schema for bulk WCC update import"""
    file_id: str = Field(..., description="Uploaded file ID from /bulk/upload")
    mapped_columns: dict = Field(..., description="Mapping of required columns to file columns")
