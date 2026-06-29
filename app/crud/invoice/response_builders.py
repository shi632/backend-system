"""
Builder utilities for Invoice API responses
"""
from typing import Dict, List, Optional

from app.models.model import (
    Activity,
    Circle,
    Client,
    Employee,
    InvoiceSubmission,
    Project,
    PurchaseOrder,
    Site,
    Type,
    WorkSite,
)


# Invoice status labels
INVOICE_STATUS_LABELS = {
    1: "SUBMITTED",
    2: "ACCEPTED",
    3: "REJECTED",
    4: "PAID",
}

# WCC status labels
WCC_STATUS_LABELS = {
    0: "NOT_READY",
    1: "READY_FOR_SUBMISSION",
    2: "SUBMITTED",
    3: "ACCEPTED",
    4: "REJECTED",
    5: "REJECTED_WITH_AMENDMENT",
}


def build_invoice_status_obj(status_code: int) -> Dict:
    """Build invoice status object."""
    return {
        "code": status_code,
        "label": INVOICE_STATUS_LABELS.get(status_code, "UNKNOWN")
    }


def build_wcc_status_obj(status_code: int) -> Dict:
    """Build WCC status object."""
    return {
        "code": status_code,
        "label": WCC_STATUS_LABELS.get(status_code, "UNKNOWN")
    }


def build_project_obj(project: Optional[Project]) -> Dict:
    """Build project object."""
    if not project:
        return {
            "project_id": None,
            "project_name": None
        }
    
    return {
        "project_id": project.id,
        "project_name": project.name
    }


def build_site_obj(site: Optional[Site], work_site: Optional[WorkSite] = None) -> Dict:
    """Build site object."""
    if not site:
        return {
            "id": None,
            "site_id": None,
            "site_name": None
        }
    
    return {
        "id": site.id,
        "site_id": site.site_id,
        "site_name": site.name,
        "work_site_id": work_site.id if work_site else None
    }


def build_circle_obj(circle: Optional[Circle]) -> Optional[Dict]:
    """Build circle object."""
    if not circle:
        return None
    
    return {
        "circle_id": circle.id,
        "circle_code": circle.code,
        "circle_name": circle.name
    }


def build_pm_obj(pm: Optional[Employee]) -> Dict:
    """Build PM object."""
    if not pm:
        return {
            "pm_id": None,
            "pm_name": None
        }
    
    return {
        "pm_id": pm.employee_id,
        "pm_name": f"{pm.first_name} {pm.last_name or ''}".strip()
    }


def build_employee_obj(employee: Optional[Employee]) -> Dict:
    """Build employee object."""
    if not employee:
        return {
            "employee_id": None,
            "employee_name": "Unknown"
        }
    
    return {
        "employee_id": employee.employee_id,
        "employee_name": f"{employee.first_name} {employee.last_name or ''}".strip()
    }


def build_type_obj(type_obj: Optional[Type]) -> Dict:
    """Build type object."""
    if not type_obj:
        return {
            "type_id": None,
            "type_name": None
        }
    
    return {
        "type_id": type_obj.id,
        "type_name": type_obj.name
    }


def build_activity_obj(activity: Optional[Activity]) -> Dict:
    """Build activity object."""
    if not activity:
        return {
            "activity_id": None,
            "activity_name": None
        }
    
    return {
        "activity_id": activity.id,
        "activity_name": activity.name
    }


def build_po_obj(po: Optional[PurchaseOrder]) -> Dict:
    """Build PO details object."""
    if not po:
        return {
            "po_id": None,
            "po_number": None,
            "po_amount": None,
            "po_date": None,
            "valid_from": None,
            "valid_to": None,
            "location": None
        }
    
    return {
        "po_id": po.id,
        "po_number": po.po_number,
        "po_amount": po.quantity,
        "po_date": po.po_date,
        "valid_from": po.valid_from,
        "valid_to": po.valid_to,
        "location": po.location
    }


def build_invoice_summary_obj(invoice: InvoiceSubmission) -> Dict:
    """Build invoice summary object."""
    return {
        "invoice_id": invoice.id,
        "invoice_no": invoice.invoice_no,
        "invoice_date": invoice.invoice_date,
        "invoice_amount": invoice.invoice_amount,
        "invoice_status": build_invoice_status_obj(invoice.invoice_status),
        "remarks": invoice.remarks,
        "submitted_by": invoice.submitted_by,
        "submitted_role": invoice.submitted_role,
        "submitted_at": invoice.submitted_at
    }


def build_invoice_list_record(
    *,
    invoice: InvoiceSubmission,
    work_site: WorkSite,
    wcc_status: int,
    project: Optional[Project],
    site: Optional[Site],
    circle: Optional[Circle],
    pm: Optional[Employee],
    types_list: List[Dict],
    activities_list: List[Dict]
) -> Dict:
    """
    Build single invoice list record.
    
    Args:
        invoice: InvoiceSubmission object
        work_site: WorkSite object
        wcc_status: WCC status code
        project: Project object
        site: Site object
        circle: Circle object
        pm: PM Employee object
        types_list: List of type dicts with type_id and type_name
        activities_list: List of activity dicts with activity_id and activity_name
        
    Returns:
        Dict representing invoice list record
    """
    return {
        "invoice_id": invoice.id,
        "invoice_date": invoice.invoice_date,
        "invoice_no": invoice.invoice_no,
        "invoice_amount": invoice.invoice_amount,
        "project": build_project_obj(project),
        "site": {
            "id": site.id if site else None,
            "site_id": site.site_id if site else None,
            "site_name": site.name if site else None,
        },
        "circle": build_circle_obj(circle),
        "pm": build_pm_obj(pm),
        "types": types_list,
        "activities": activities_list,
        "no_of_types": len(types_list),
        "no_of_activities": len(activities_list),
        "wcc_status": build_wcc_status_obj(wcc_status),
        "invoice_status": build_invoice_status_obj(invoice.invoice_status),
        "work_site_id": work_site.id,
        "submitted_at": invoice.submitted_at,
    }


def build_wcc_details_obj(
    *,
    wcc_bundle_id: int,
    total_wcc: int,
    accepted_wcc: int,
    total_wcc_amount: float
) -> Dict:
    """Build WCC details object."""
    return {
        "wcc_bundle_id": wcc_bundle_id,
        "total_wcc": total_wcc,
        "accepted_wcc": accepted_wcc,
        "total_wcc_amount": total_wcc_amount
    }


def build_assignment_obj(
    *,
    assignment,
    type_activity_info: Dict,
    employee: Optional[Employee],
    work_done,
    wcc
) -> Dict:
    """Build assignment object for activity breakdown."""
    return {
        "activity_id": type_activity_info["activity_id"],
        "activity_name": type_activity_info["activity_name"],
        "work_assignment_id": assignment.id,
        "assignee_id": assignment.employee_id,
        "assignee_name": f"{employee.first_name} {employee.last_name or ''}".strip() if employee else "Unknown",
        "work_done_amount": work_done.amount if work_done else 0,
        "wcc_status": build_wcc_status_obj(assignment.wcc_status or 0),
        "invoice_status": build_invoice_status_obj(assignment.invoice_status or 0)
    }
