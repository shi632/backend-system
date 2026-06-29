"""Invoice submission schemas."""

from __future__ import annotations

from typing import Dict, Optional

from pydantic import BaseModel


class InvoiceSubmitRequest(BaseModel):
    """Invoice submission request - site-wise invoicing."""
    # Targeting (REQUIRED)
    wcc_bundle_id: int  # WCC bundle ID (groups multiple assignments)
    work_site_id: int  # Work site ID (invoice is site-wise)

    # Invoice details from client (REQUIRED)
    invoice_no: str  # Invoice number from client
    invoice_date: str  # Invoice date (YYYY-MM-DD)
    invoice_amount: float  # Total invoice amount for this site
    invoice_status: int  # Invoice status (REQUIRED)
    
    # Optional invoice details
    remarks: Optional[str] = None


class InvoiceBulkPreview(BaseModel):
    """Bulk invoice preview request."""
    file_id: str
    mapped_columns: Dict[str, str]


class InvoiceBulkImport(BaseModel):
    """Bulk invoice import request."""
    file_id: str
    mapped_columns: Dict[str, str]
