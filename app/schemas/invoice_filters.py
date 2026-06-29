from datetime import date
from typing import Optional

from pydantic import BaseModel



class InvoiceActivityWiseFilters(BaseModel):
    """
    Filters for activity-wise invoice details endpoint.
    """
    page: int = 1
    page_size: int = 10
    project_id: Optional[int] = None
    circle_id: Optional[int] = None
    site_id: Optional[str] = None
    pm_name: Optional[str] = None
    type_id: Optional[str] = None
    search: Optional[str] = None
    activity_id: Optional[str] = None
    status: Optional[int] = None
    is_export: bool = False

class InvoiceListFilters(BaseModel):
    """Filters for invoice listing endpoint."""

    page: int = 1
    page_size: int = 10
    project_id: Optional[int] = None
    circle_id: Optional[int] = None
    site_id: Optional[str] = None
    pm_name: Optional[str] = None
    wcc_status: Optional[str] = None
    search: Optional[str] = None
    invoice_status: Optional[str] = None
    type_id: Optional[str] = None
    activity_id: Optional[str] = None
    is_export: bool = False


class InvoiceSummaryFilters(BaseModel):
    """Query parameters for invoice summary endpoint."""

    from_date: Optional[date] = None
    to_date: Optional[date] = None
    date_filter: Optional[str] = None
    page: int = 1
    page_size: int = 10
    is_all: bool = False
    is_export: bool = False
