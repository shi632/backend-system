from datetime import date as date_type, datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field, RootModel, field_validator
from pydantic_core import PydanticCustomError

from app.schemas.common import NumericFilterParams
from app.validators.common_validators import PaginationSchema


class WorkAssignmentItem(BaseModel):
    work_assignment_id: int = Field(..., gt=0, description="ID of the work assignment")


class WorkDoneSubmissionMoveRequest(RootModel[List[WorkAssignmentItem]]):
    root: List[WorkAssignmentItem] = Field(
        ..., min_length=1, description="List of work assignments to move to draft"
    )
    
    @field_validator("root", mode="before")
    @classmethod
    def validate_items_not_empty(cls, val):
        """Validate that items list is not empty"""
        if not val or len(val) == 0:
            raise PydanticCustomError(
                "custom", "Items list cannot be empty. At least one work assignment is required."
            )
        return val


class WorkDoneSubmissionMoveResponseData(BaseModel):
    work_site_id: int = Field(..., description="Work site ID")


# Shared schemas
class WorkAssignmentIdItem(BaseModel):
    id: int = Field(..., gt=0, description="Work assignment ID")


class WorkSiteAssignmentsItem(BaseModel):
    """Base schema for work site with assignments"""
    work_site_id: int = Field(..., gt=0, description="Work site ID")
    work_assignment_id: List[WorkAssignmentIdItem] = Field(
        ..., min_length=1, description="List of work assignment IDs"
    )
    # Optional submission date — used by /wd/submission/lock to back-date or
    # forward-date the submitted_at / decided_at columns on
    # WorkDoneSubmission. When absent, server-side `now()` is used (current
    # behaviour). Stored as UTC midnight of the supplied calendar date so
    # that report queries doing `cast(submitted_at, Date)` line up.
    date: Optional[date_type] = Field(
        None,
        description="Submission date (YYYY-MM-DD). Drives submitted_at / decided_at on WorkDoneSubmission. Defaults to server time when omitted.",
    )


# Revert schemas
class WorkDoneSubmissionRevertRequest(BaseModel):
    work_site_id: int = Field(..., gt=0, description="Work site ID")
    work_assignment_id: List[WorkAssignmentIdItem] = Field(
        ..., min_length=1, description="List of work assignment IDs to revert"
    )


class WorkDoneSubmissionRevertResponseData(BaseModel):
    work_site_id: int = Field(..., description="Work site ID")


# Lock/Submit schemas
class WorkDoneSubmissionLockRequest(RootModel[List[WorkSiteAssignmentsItem]]):
    root: List[WorkSiteAssignmentsItem] = Field(
        ..., min_length=1, description="List of work sites with assignments to submit"
    )
    
    @field_validator("root", mode="before")
    @classmethod
    def validate_items_not_empty(cls, val):
        """Validate that items list is not empty"""
        if not val or len(val) == 0:
            raise PydanticCustomError(
                "custom", "At least one work site with assignments is required."
            )
        return val


class WorkDoneSubmissionLockResponseData(BaseModel):
    work_site_id: int = Field(..., description="Work site ID")


# Work Done Records GET API Schemas

class WorkDoneRecordsFilters(PaginationSchema):
    """Filters for work done records API"""
    from_date: Optional[str] = Field(None, description="Start date filter (YYYY-MM-DD)")
    to_date: Optional[str] = Field(None, description="End date filter (YYYY-MM-DD)")
    date: Optional[str] = Field(None, description="Specific date filter (YYYY-MM-DD)")
    date_filter: Optional[str] = Field(None, description="Date range filter: 'today', 'last_7_days', 'this_month', 'previous_month', 'previous_quarter', 'previous_year'")
    start_date: Optional[str] = Field(None, description="Work site start date filter (YYYY-MM-DD)")
    end_date: Optional[str] = Field(None, description="Work site end date filter (YYYY-MM-DD)")
    employee_id: Optional[str] = Field(None, description="Comma-separated employee IDs")
    assigned_by: Optional[str] = Field(None, description="Comma-separated assigned by IDs")
    project_id: Optional[str] = Field(None, description="Comma-separated project IDs")
    site_id: Optional[str] = Field(None, description="Comma-separated site IDs")
    circle_id: Optional[str] = Field(None, description="Comma-separated circle IDs")
    po_id: Optional[str] = Field(None, description="Comma-separated purchase order IDs")
    visit_no: Optional[str] = Field(None, description="JSON string for visit number numeric filter. Example: {\"operator\": \"eq\", \"value\": 1}")
    status: Optional[str] = Field(None, description="Work done status filter")
    columns: Optional[str] = Field(None, description="Comma-separated column names")
    is_all: Optional[bool] = Field(False, description="Return all records without pagination")
    is_export: Optional[bool] = Field(False, description="Return all records for export without pagination")
    
    # View type filter
    view_type: Optional[str] = Field(
        "all", 
        description="View type: 'all' (default), 'completed', 'pending', 'unassigned'"
    )
    
    # Numeric filters
    work_done_filter: Optional[str] = Field(
        None, 
        description="JSON string for work done numeric filter. Example: {\"operator\": \"gte\", \"value\": 100.0}"
    )
    salary_filter: Optional[str] = Field(
        None, 
        description="JSON string for salary numeric filter. Example: {\"operator\": \"between\", \"value\": 10.0, \"value_max\": 100.0}"
    )
    total_cost_filter: Optional[str] = Field(
        None, 
        description="JSON string for total cost numeric filter. Example: {\"operator\": \"eq\", \"value\": 50.0}"
    )
    transport_filter: Optional[str] = Field(
        None,
        description="JSON string for transport numeric filter"
    )
    material_filter: Optional[str] = Field(
        None,
        description="JSON string for material numeric filter"
    )
    misc_filter: Optional[str] = Field(
        None,
        description="JSON string for misc numeric filter"
    )
    claims_filter: Optional[str] = Field(
        None,
        description="JSON string for claims (claimed_amount) numeric filter"
    )
    net_value_filter: Optional[str] = Field(
        None,
        description="JSON string for net value numeric filter"
    )


# New schemas for updated work done records structure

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


class UnassignedDetail(BaseModel):
    """Unassigned work details"""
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


class POInfo(BaseModel):
    """Purchase order information"""
    id: Optional[int] = Field(None, description="PO ID")
    po_number: Optional[str] = Field(None, description="PO number")


class ProjectInfo(BaseModel):
    """Project information"""
    id: Optional[int] = Field(None, description="Project ID")
    client: Optional[int] = Field(None, description="Client ID")
    name: Optional[str] = Field(None, description="Project name")


class CircleInfo(BaseModel):
    """Circle information"""
    id: Optional[int] = Field(None, description="Circle ID")
    name: Optional[str] = Field(None, description="Circle name")


class PMInfo(BaseModel):
    """Project Manager information"""
    id: Optional[int] = Field(None, description="PM employee ID")
    name: Optional[str] = Field(None, description="PM name")


class WorkDoneRecord(BaseModel):
    """Single work done record for a work site"""
    work_site_id: int = Field(..., description="Work site ID")
    site_uid: Optional[int] = Field(None, description="Site UID")
    site_id: Optional[str] = Field(None, description="Site ID")
    site_name: Optional[str] = Field(None, description="Site name")
    po: POInfo = Field(..., description="PO information")
    project: ProjectInfo = Field(..., description="Project information")
    circle: CircleInfo = Field(..., description="Circle information")
    pm: PMInfo = Field(..., description="PM information")
    start_date: Optional[date_type] = Field(None, description="Start date (YYYY-MM-DD), null if work not started")
    end_date: Optional[date_type] = Field(None, description="End date (YYYY-MM-DD), null if work not started")
    visit_no: int = Field(0, description="Visit number")
    created_at: Optional[datetime] = Field(None, description="Created at timestamp")
    updated_at: Optional[datetime] = Field(None, description="Updated at timestamp")
    work_done: float = Field(0.0, description="Total work done amount")
    vendor: Optional[float] = Field(None, description="Total vendor amount")
    claims: Optional[float] = Field(None, description="Total claimed amount")
    total_salary_cost: float = Field(0.0, description="Total salary cost")
    transport: Optional[float] = Field(None, description="Total transport amount")
    material: Optional[float] = Field(None, description="Total material amount")
    misc: float = Field(0.0, description="Total miscellaneous costs")
    total_cost: float = Field(0.0, description="Total cost")
    net_value: float = Field(0.0, description="Net value")
    status: StatusLabel = Field(..., description="Work site status")
    assignee: List[AssigneeDetail] = Field(default_factory=list, description="List of assignees")
    unassigned: List[UnassignedDetail] = Field(default_factory=list, description="List of unassigned work")


class WorkDoneBreakdown(BaseModel):
    """Breakdown of work done by site status"""
    wip_sites_work_done: float = Field(0.0, description="Work done for in-progress (WIP) sites")
    completed_sites_work_done: float = Field(0.0, description="Work done for completed sites")
    submitted_sites_work_done: float = Field(0.0, description="Work done for submitted sites")


class TotalCostBreakdown(BaseModel):
    """Breakdown of total cost by site status"""
    completed_sites_total_cost: float = Field(0.0, description="Total cost for completed sites")
    submitted_sites_total_cost: float = Field(0.0, description="Total cost for submitted sites")


class WorkDoneRecordsData(BaseModel):
    """Response data for work done records"""
    page: int = Field(..., description="Current page number")
    page_size: int = Field(..., description="Number of records per page")
    total_count: int = Field(..., description="Total number of records")
    total_records: int = Field(..., description="Total number of records (duplicate for compatibility)")
    total_pages: int = Field(..., description="Total number of pages")
    currency: str = Field("INR", description="Currency code")
    total_wd_this_month: WorkDoneBreakdown = Field(default_factory=WorkDoneBreakdown, description="Total work done this month breakdown")
    wd_today: WorkDoneBreakdown = Field(default_factory=WorkDoneBreakdown, description="Work done today breakdown")
    active_resources: int = Field(0, description="Number of active resources")
    active_site_today: int = Field(0, description="Number of active sites today")
    total_cost: TotalCostBreakdown = Field(default_factory=TotalCostBreakdown, description="Total cost breakdown")
    columns: List[str] = Field(default_factory=list, description="Available columns")
    total_columns: int = Field(0, description="Total number of columns")
    default_columns: List[str] = Field(default_factory=list, description="Default columns")
    wd_status_bucket: List[StatusLabel] = Field(default_factory=list, description="Available work done statuses")
    work_status_bucket: List[StatusLabel] = Field(default_factory=list, description="Available work statuses")
    records: List[WorkDoneRecord] = Field(default_factory=list, description="Work done records")


# Submission-specific schemas

class WorkDoneSubmissionRecordsFilters(PaginationSchema):
    """
    Filters for work done submissions API.
    Same structure as WorkDoneRecordsFilters but status represents WorkDoneStatus:
    - NOT_ADDED = 0
    - IN_DRAFT = 1
    - SUBMITTED = 2
    - REVERTED = 3
    """
    from_date: Optional[str] = Field(None, description="Start date filter (YYYY-MM-DD)")
    to_date: Optional[str] = Field(None, description="End date filter (YYYY-MM-DD)")
    date: Optional[str] = Field(None, description="Specific date filter (YYYY-MM-DD)")
    date_filter: Optional[str] = Field(None, description="Date range filter: 'today', 'last_7_days', 'this_month', 'previous_month', 'previous_quarter', 'previous_year'")
    start_date: Optional[str] = Field(None, description="Work site start date filter (YYYY-MM-DD)")
    end_date: Optional[str] = Field(None, description="Work site end date filter (YYYY-MM-DD)")
    employee_id: Optional[str] = Field(None, description="Comma-separated employee IDs")
    assigned_by: Optional[str] = Field(None, description="Comma-separated assigned by IDs")
    project_id: Optional[str] = Field(None, description="Comma-separated project IDs")
    site_id: Optional[str] = Field(None, description="Comma-separated site IDs")
    circle_id: Optional[str] = Field(None, description="Comma-separated circle IDs")
    po_id: Optional[str] = Field(None, description="Comma-separated purchase order IDs")
    visit_no: Optional[str] = Field(None, description="JSON string for visit number numeric filter. Example: {\"operator\": \"eq\", \"value\": 1}")
    status: Optional[str] = Field(
        None, 
        description="Work done submission status filter: NOT_ADDED=0, IN_DRAFT=1, SUBMITTED=2, REVERTED=3"
    )
    columns: Optional[str] = Field(None, description="Comma-separated column names")
    is_all: Optional[bool] = Field(False, description="Return all records without pagination")
    is_export: Optional[bool] = Field(False, description="Return all records for export without pagination")
    
    # View type filter
    view_type: Optional[str] = Field(
        "all", 
        description="View type: 'all' (default), 'completed', 'pending', 'unassigned'"
    )
    
    # Numeric filters
    work_done_filter: Optional[str] = Field(
        None, 
        description="JSON string for work done numeric filter. Example: {\"operator\": \"gte\", \"value\": 100.0}"
    )
    salary_filter: Optional[str] = Field(
        None, 
        description="JSON string for salary numeric filter. Example: {\"operator\": \"between\", \"value\": 10.0, \"value_max\": 100.0}"
    )
    total_cost_filter: Optional[str] = Field(
        None, 
        description="JSON string for total cost numeric filter. Example: {\"operator\": \"eq\", \"value\": 50.0}"
    )
    transport_filter: Optional[str] = Field(
        None,
        description="JSON string for transport numeric filter"
    )
    material_filter: Optional[str] = Field(
        None,
        description="JSON string for material numeric filter"
    )
    misc_filter: Optional[str] = Field(
        None,
        description="JSON string for misc numeric filter"
    )
    claims_filter: Optional[str] = Field(
        None,
        description="JSON string for claims (claimed_amount) numeric filter"
    )
    net_value_filter: Optional[str] = Field(
        None,
        description="JSON string for net value numeric filter"
    )


class WorkDoneSubmissionRecord(BaseModel):
    """
    Single work done submission record for a work site.
    Same structure as WorkDoneRecord but status represents WorkDoneStatus:
    - NOT_ADDED = 0
    - IN_DRAFT = 1
    - SUBMITTED = 2
    - REVERTED = 3
    """
    work_site_id: int = Field(..., description="Work site ID")
    site_uid: Optional[int] = Field(None, description="Site UID")
    site_id: Optional[str] = Field(None, description="Site ID")
    site_name: Optional[str] = Field(None, description="Site name")
    po: POInfo = Field(..., description="PO information")
    project: ProjectInfo = Field(..., description="Project information")
    circle: CircleInfo = Field(..., description="Circle information")
    pm: PMInfo = Field(..., description="PM information")
    start_date: Optional[date_type] = Field(None, description="Start date (YYYY-MM-DD)")
    end_date: Optional[date_type] = Field(None, description="End date (YYYY-MM-DD)")
    visit_no: int = Field(0, description="Visit number")
    created_at: Optional[datetime] = Field(None, description="Created at timestamp")
    updated_at: Optional[datetime] = Field(None, description="Updated at timestamp")
    work_done: float = Field(0.0, description="Total work done amount")
    vendor: Optional[float] = Field(None, description="Total vendor amount")
    claims: Optional[float] = Field(None, description="Total claimed amount")
    total_salary_cost: float = Field(0.0, description="Total salary cost")
    transport: Optional[float] = Field(None, description="Total transport amount")
    material: Optional[float] = Field(None, description="Total material amount")
    misc: float = Field(0.0, description="Total miscellaneous costs")
    total_cost: float = Field(0.0, description="Total cost")
    net_value: float = Field(0.0, description="Net value")
    status: StatusLabel = Field(
        ..., 
        description="Work done submission status (NOT_ADDED=0, IN_DRAFT=1, SUBMITTED=2, REVERTED=3)"
    )
    assignee: List[AssigneeDetail] = Field(default_factory=list, description="List of assignees")
    unassigned: List[UnassignedDetail] = Field(default_factory=list, description="List of unassigned work")


class WorkDoneSubmissionRecordsData(BaseModel):
    """Response data for work done submission records"""
    page: int = Field(..., description="Current page number")
    page_size: int = Field(..., description="Number of records per page")
    total_count: int = Field(..., description="Total number of records")
    total_records: int = Field(..., description="Total number of records (duplicate for compatibility)")
    total_pages: int = Field(..., description="Total number of pages")
    currency: str = Field("INR", description="Currency code")
    total_wd_this_month: WorkDoneBreakdown = Field(default_factory=WorkDoneBreakdown, description="Total work done this month breakdown (from WorkDoneSubmission table)")
    wd_today: WorkDoneBreakdown = Field(default_factory=WorkDoneBreakdown, description="Work done today breakdown (from WorkDoneSubmission table)")
    active_resources: int = Field(0, description="Number of active resources")
    active_site_today: int = Field(0, description="Number of active sites today")
    total_cost: TotalCostBreakdown = Field(default_factory=TotalCostBreakdown, description="Total cost breakdown")
    columns: List[str] = Field(default_factory=list, description="Available columns")
    total_columns: int = Field(0, description="Total number of columns")
    default_columns: List[str] = Field(default_factory=list, description="Default columns")
    wd_status_bucket: List[StatusLabel] = Field(default_factory=list, description="Available work done statuses")
    work_status_bucket: List[StatusLabel] = Field(default_factory=list, description="Available work statuses")
    records: List[WorkDoneSubmissionRecord] = Field(default_factory=list, description="Work done submission records")
    