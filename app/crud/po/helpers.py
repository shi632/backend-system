from sqlalchemy.orm import Session

from app.database.sqlalchemy_models import get_employees_db
from app.models.model import (
    Activity,
    Circle,
    Client,
    Employee,
    POCircle,
    POLineItem,
    POType,
    POTypeActivity,
    Project,
    PurchaseOrder,
    Type,
    WorkSite,
)


def format_line_item(li: POLineItem) -> dict:
    """Serialize one POLineItem (Zoho SO/PO line mirror) for API responses."""
    return {
        "id": li.id,
        "zoho_line_item_id": li.zoho_line_item_id,
        "zoho_item_id": li.zoho_item_id,
        "item_name": li.item_name,
        "description": li.description,
        "quantity": float(li.quantity) if li.quantity is not None else None,
        "rate": float(li.rate) if li.rate is not None else None,
        "amount": float(li.amount) if li.amount is not None else None,
    }


def _resolve_creator(employee_id):
    """
    Look up the employee who created the PO. Returns {id, name} or None.
    Uses a short-lived employees DB session — POs live in projects DB
    but the creator id references the employees DB.
    """
    if not employee_id:
        return None
    try:
        employees_db = next(get_employees_db())
        try:
            emp = (
                employees_db.query(Employee)
                .filter(Employee.employee_id == employee_id)
                .first()
            )
            if not emp:
                return {"id": employee_id, "name": None}
            return {
                "id": emp.employee_id,
                "name": getattr(emp, "short_name", None)
                or getattr(emp, "full_name", None),
            }
        finally:
            try:
                employees_db.close()
            except Exception:
                pass
    except Exception:
        return {"id": employee_id, "name": None}


def check_po_is_associated(po_id: int, attendance_db: Session) -> bool:
    """
    Check if a Purchase Order is associated with any work site.
    
    Args:
        po_id: Purchase Order ID
        attendance_db: Database session for attendance DB
        
    Returns:
        bool: True if PO is associated with at least one work site, False otherwise
    """
    if not attendance_db:
        return False
    
    try:
        work_site_exists = (
            attendance_db.query(WorkSite)
            .filter(WorkSite.purchase_order_id == po_id)
            .first()
        )
        return work_site_exists is not None
    except Exception as e:
        print(f"Error checking PO association for PO {po_id}: {str(e)}")
        return False


def build_po_response(po: PurchaseOrder, db: Session, attendance_db: Session = None):
    rows = (
        db.query(
            POType.id.label("po_type_id"),
            POType.type_id,
            Type.name.label("type_name"),
            POTypeActivity.id.label("po_activity_id"),
            POTypeActivity.activity_id,
            Activity.name.label("activity_name"),
            POTypeActivity.amount,
        )
        .join(POTypeActivity, POTypeActivity.po_type_id == POType.id)
        .join(Type, POType.type_id == Type.id)
        .join(Activity, POTypeActivity.activity_id == Activity.id)
        .filter(
            POType.purchase_order_id == po.id,
            POType.is_active == 1,
            POTypeActivity.is_active == 1,
            Type.is_active == 1,
            Activity.is_active == 1,
        )
        .all()
    )
    types_map = {}
    for row in rows:
        if row.type_id not in types_map:
            types_map[row.type_id] = {
                "id": row.type_id,
                "name": row.type_name,
                "activities": [],
            }
        types_map[row.type_id]["activities"].append(
            {
                "id": row.activity_id,
                "po_activity_id": row.po_activity_id,
                "name": row.activity_name,
                "amount": row.amount,
            }
        )
    types_list = list(types_map.values())

    po_circles = (
        db.query(POCircle)
        .filter(POCircle.purchase_order_id == po.id, POCircle.is_active == 1)
        .all()
    )
    circles = []  # always return list
    if po_circles:
        circle_ids = [pc.circle_id for pc in po_circles]
        circle_objs = (
            db.query(Circle)
            .filter(Circle.id.in_(circle_ids), Circle.is_active == 1)
            .all()
        )
        circles = [{"id": c.id, "name": c.name, "code": c.code} for c in circle_objs]

    project = db.query(Project).filter(Project.id == po.project_id).first()
    project_data = None
    if project:
        project_data = {
            "id": project.id,
            "name": project.name,
        }

    # Vendor POs carry no client_id (a Zoho PO has only a vendor). Fall back
    # to the client assigned on the PO's project so a vendor PO still shows
    # its end client. A real client_id on the row itself always wins.
    effective_client_id = po.client_id or (project.client_id if project else None)
    client = (
        db.query(Client).filter(Client.id == effective_client_id).first()
        if effective_client_id
        else None
    )
    client_data = None
    if client:
        client_data = {
            "id": client.id,
            "name": client.company_name,
            # True when the client was inferred from the project (vendor PO).
            "from_project": po.client_id is None,
        }

    # Zoho line items (item name / qty / rate / amount) mirrored at sync.
    # Same table for client SOs and vendor POs.
    line_item_rows = (
        db.query(POLineItem)
        .filter(POLineItem.purchase_order_id == po.id, POLineItem.is_active == 1)
        .order_by(POLineItem.id.asc())
        .all()
    )
    line_items = [format_line_item(li) for li in line_item_rows]

    po_data = {
        "id": po.id,
        "po_number": po.po_number,
        "work_order_number": po.work_order_number,
        "field_order": po.field_order,
        "po_date": po.po_date,
        "circle": circles,
        "client": client_data,
        "project": project_data,
        "quantity": po.quantity,
        "valid_from": po.valid_from,
        "valid_to": po.valid_to,
        "location": po.location,
        "created_at": po.created_at,
        "types": types_list,
        "line_items": line_items,
        "is_milestone_po": po.is_milestone_po,
        "is_associated": check_po_is_associated(po.id, attendance_db),
        "created_by": _resolve_creator(getattr(po, "created_by", None)),
        "is_active": bool(getattr(po, "is_active", 1)),
    }
    return po_data


def assemble_po_response(po: PurchaseOrder, db: Session, attendance_db: Session = None):
    rows = (
        db.query(
            POType.id.label("po_type_id"),
            POType.type_id,
            Type.name.label("type_name"),
            POTypeActivity.id.label("po_activity_id"),
            POTypeActivity.activity_id,
            Activity.name.label("activity_name"),
            POTypeActivity.amount,
        )
        .join(POTypeActivity, POTypeActivity.po_type_id == POType.id)
        .join(Type, POType.type_id == Type.id)
        .join(Activity, POTypeActivity.activity_id == Activity.id)
        .filter(
            POType.purchase_order_id == po.id,
            POType.is_active == 1,
            POTypeActivity.is_active == 1,
            Type.is_active == 1,
            Activity.is_active == 1,
        )
        .all()
    )
    types_map = {}
    for row in rows:
        if row.type_id not in types_map:
            types_map[row.type_id] = {
                "id": row.type_id,
                "name": row.type_name,
                "activities": [],
            }
        types_map[row.type_id]["activities"].append(
            {
                "id": row.activity_id,
                "po_activity_id": row.po_activity_id,
                "name": row.activity_name,
                "amount": row.amount,
            }
        )
    types_list = list(types_map.values())

    po_circles = (
        db.query(POCircle)
        .filter(POCircle.purchase_order_id == po.id, POCircle.is_active == 1)
        .all()
    )
    circles = []  # always return list
    if po_circles:
        circle_ids = [pc.circle_id for pc in po_circles]
        circle_objs = (
            db.query(Circle)
            .filter(Circle.id.in_(circle_ids), Circle.is_active == 1)
            .all()
        )
        circles = [{"id": c.id, "name": c.name, "code": c.code} for c in circle_objs]

    project = db.query(Project).filter(Project.id == po.project_id).first()
    project_data = None
    if project:
        project_data = {
            "id": project.id,
            "name": project.name,
        }

    # Vendor POs carry no client_id (a Zoho PO has only a vendor). Fall back
    # to the client assigned on the PO's project so a vendor PO still shows
    # its end client. A real client_id on the row itself always wins.
    effective_client_id = po.client_id or (project.client_id if project else None)
    client = (
        db.query(Client).filter(Client.id == effective_client_id).first()
        if effective_client_id
        else None
    )
    client_data = None
    if client:
        client_data = {
            "id": client.id,
            "name": client.company_name,
            # True when the client was inferred from the project (vendor PO).
            "from_project": po.client_id is None,
        }

    # Zoho line items (item name / qty / rate / amount) mirrored at sync.
    # Same table for client SOs and vendor POs.
    line_item_rows = (
        db.query(POLineItem)
        .filter(POLineItem.purchase_order_id == po.id, POLineItem.is_active == 1)
        .order_by(POLineItem.id.asc())
        .all()
    )
    line_items = [format_line_item(li) for li in line_item_rows]

    po_data = {
        "id": po.id,
        "po_number": po.po_number,
        "work_order_number": po.work_order_number,
        "field_order": po.field_order,
        "po_date": po.po_date,
        "circle": circles,
        "client": client_data,
        "project": project_data,
        "quantity": po.quantity,
        "valid_from": po.valid_from,
        "valid_to": po.valid_to,
        "location": po.location,
        "created_at": po.created_at,
        "types": types_list,
        "line_items": line_items,
        "is_milestone_po": po.is_milestone_po,
        "is_associated": check_po_is_associated(po.id, attendance_db),
        "created_by": _resolve_creator(getattr(po, "created_by", None)),
        "is_active": bool(getattr(po, "is_active", 1)),
    }
    return po_data
