from datetime import datetime

from sqlalchemy import Date, cast, exists, func
from sqlalchemy.orm import Session

from app.crud.po.helpers import (
    assemble_po_response,
    build_po_response,
    format_line_item,
)
from app.models.model import (
    Activity,
    Circle,
    Client,
    POCircle,
    POLineItem,
    POType,
    POTypeActivity,
    Project,
    PurchaseOrder,
    Type,
)
from app.schemas.purchase_order import (
    AssignTypesActivitiesToPO,
    POApprovalRequest,
    POApprovalStatus,
    PurchaseOrderCreate,
    PurchaseOrderUpdate,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, generate_random_digit_id, search_filter


def create_purchase_order(
    *,
    payload: PurchaseOrderCreate,
    db: Session,
    employee_db: Session,
    current_user,
    attendance_db: Session = None,
):
    """
    Create a new purchase order in the database.

    Native PO creation is CLIENT-SIDE ONLY. Vendor POs always come from
    Zoho via POST /po/vendor/sync/zoho. Rejects payloads that try to
    sneak a vendor_id in via extra fields.
    """
    if getattr(payload, "vendor_id", None) is not None:
        return ErrorResponse(
            code=400,
            message=(
                "vendor_id is not allowed on native PO creation. Vendor POs "
                "are created in Zoho Books and synced via "
                "POST /po/vendor/sync/zoho."
            ),
            success=False,
        )

    # Validate project and client association
    project = (
        db.query(Project)
        .filter(
            Project.id == payload.project_id,
            Project.client_id == payload.client_id,
            Project.is_active == 1,
        )
        .first()
    )
    if not project:
        project_exists = (
            db.query(Project)
            .filter(Project.id == payload.project_id, Project.is_active == 1)
            .first()
        )
        if not project_exists:
            return ErrorResponse(code=400, message="Project not found.", success=False)
        return ErrorResponse(
            code=400,
            message="Project is not associated with the given client.",
            success=False,
        )

    # Duplicate PO check — only against active POs. A soft-deleted PO
    # frees its po_number for reuse.
    po_exists = db.query(
        exists().where(
            func.lower(PurchaseOrder.po_number) == payload.po_number.lower(),
            PurchaseOrder.is_active == 1,
        )
    ).scalar()
    if po_exists:
        return ErrorResponse(
            code=400, message="PO number already exists.", success=False
        )

    po_id = generate_random_digit_id(employee_db)
    po = PurchaseOrder(
        id=po_id,
        po_number=payload.po_number,
        work_order_number=payload.work_order_number,
        field_order=payload.field_order,
        po_date=payload.po_date,
        client_id=payload.client_id,
        project_id=payload.project_id,
        quantity=payload.quantity,
        valid_from=payload.valid_from,
        valid_to=payload.valid_to,
        location=payload.location,
        is_milestone_po=1 if payload.is_milestone_po else 0,
        created_by=(current_user or {}).get("employee_id"),
        is_active=1,
    )
    db.add(po)
    db.flush()

    # --- Link circles if provided (multiple) ---
    if getattr(payload, "circles", None):
        from app.models.model import POCircle

        circle_ids = [c.id for c in payload.circles if getattr(c, "id", None)]
        if len(circle_ids) != len(set(circle_ids)):
            db.rollback()
            return ErrorResponse(
                code=400,
                message="Duplicate circle IDs found in circles payload.",
                success=False,
            )
        valid_circle_ids = (
            db.query(Circle.id)
            .filter(Circle.id.in_(circle_ids), Circle.is_active == 1)
            .all()
        )
        valid_circle_ids = {cid for (cid,) in valid_circle_ids}
        invalid_ids = [cid for cid in circle_ids if cid not in valid_circle_ids]
        if invalid_ids:
            db.rollback()
            return ErrorResponse(
                code=400,
                message=f"Circle(s) not found: {', '.join(map(str, invalid_ids))}.",
                success=False,
            )
        for circle_id in circle_ids:
            po_circle_id = generate_random_digit_id(employee_db)
            db.add(
                POCircle(
                    id=po_circle_id,
                    purchase_order_id=po.id,
                    circle_id=circle_id,
                    is_active=1,
                )
            )

    po_types_to_add = []
    po_type_activities_to_add = []
    type_id_to_po_type_id = {}

    if payload.types:
        for t in payload.types:
            # Check type exists
            type_exists = db.query(Type.id).filter(Type.id == t.type_id).scalar()
            if not type_exists:
                db.rollback()
                return ErrorResponse(
                    code=400,
                    message=f"Type with id {t.type_id} does not exist.",
                    success=False,
                )
            po_type_id = generate_random_digit_id(employee_db)
            po_type = POType(
                id=po_type_id,
                purchase_order_id=po.id,
                type_id=t.type_id,
                is_active=1,
            )
            po_types_to_add.append(po_type)
            type_id_to_po_type_id[t.type_id] = po_type_id

    if po_types_to_add:
        db.add_all(po_types_to_add)
        db.flush()  # Ensure po_type IDs are available

    # Now add activities for each type
    if payload.types:
        for t in payload.types:
            po_type_id = type_id_to_po_type_id[t.type_id]
            if t.activities:
                for a in t.activities:
                    # Check activity exists
                    activity_exists = (
                        db.query(Activity.id)
                        .filter(Activity.id == a.activity_id)
                        .scalar()
                    )
                    if not activity_exists:
                        db.rollback()
                        return ErrorResponse(
                            code=400,
                            message=f"Activity with id {a.activity_id} does not exist.",
                            success=False,
                        )
                    po_type_activity_id = generate_random_digit_id(employee_db)
                    po_type_activities_to_add.append(
                        POTypeActivity(
                            id=po_type_activity_id,
                            po_type_id=po_type_id,
                            activity_id=a.activity_id,
                            amount=getattr(a, "amount", None),
                            is_active=1,
                        )
                    )
    if po_type_activities_to_add:
        db.add_all(po_type_activities_to_add)

    db.commit()
    db.refresh(po)

    # --- Assemble types/activities for response ---
    # You may want to update your response logic to use po_types and po_type_activities

    # ...existing response code (can use build_po_response or similar)...

    response = build_po_response(po, db, attendance_db)
    return SuccessResponse(
        code=201,
        message="Purchase Order created successfully.",
        data=response,
        success=True,
    )


def update_purchase_order(
    *,
    payload: PurchaseOrderUpdate,
    db: Session,
    employee_db: Session,
    attendance_db: Session,
    current_user,
    po_id: int,
    action: int = None,
):
    """
    Update an existing purchase order in the database.
    
    Args:
        action: Optional action to perform after update. Use 1 to approve.
                If 1 (APPROVED), will create an approval log after successful update.
                Only finance/admin users can use this feature.
    """
    # 1. Check if PO exists (and is not soft-deleted)
    po = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == po_id, PurchaseOrder.is_active == 1)
        .first()
    )
    if not po:
        return ErrorResponse(
            code=404,
            message="Purchase Order not found.",
            success=False,
        )

    # 1a. Zoho-synced rows are read-only on header fields and circles.
    #     Types/activities CAN still be edited from this endpoint (same
    #     behaviour as POST /po/{id}/assign-types-activities). The hard
    #     block below only fires if the caller actually changed a
    #     header/circle value — echoing back the existing values is fine.
    is_zoho_synced = bool(po.zoho_salesorder_id or po.zoho_purchaseorder_id)

    # 2. Validate client existence
    client_exists = (
        db.query(Client)
        .filter(Client.id == payload.client_id, Client.is_active == 1)
        .first()
    )
    if not client_exists:
        return ErrorResponse(
            code=400,
            message="Client not found.",
            success=False,
        )

    # 3. Validate project existence
    project_exists = (
        db.query(Project)
        .filter(Project.id == payload.project_id, Project.is_active == 1)
        .first()
    )
    if not project_exists:
        return ErrorResponse(
            code=400,
            message="Project not found.",
            success=False,
        )

    # 4. Validate project-client association
    project = (
        db.query(Project)
        .filter(
            Project.id == payload.project_id,
            Project.client_id == payload.client_id,
            Project.is_active == 1,
        )
        .first()
    )
    if not project:
        return ErrorResponse(
            code=400,
            message="Project is not associated with the given client.",
            success=False,
        )

    # 5. Check for duplicate PO number (case-insensitive, exclude current PO
    #    and ignore soft-deleted POs).
    if payload.po_number.lower() != po.po_number.lower():
        po_exists = (
            db.query(PurchaseOrder)
            .filter(
                func.lower(PurchaseOrder.po_number) == payload.po_number.lower(),
                PurchaseOrder.id != po_id,
                PurchaseOrder.is_active == 1,
            )
            .first()
        )
        if po_exists:
            return ErrorResponse(
                code=400,
                message="Another purchase order with the same PO number already exists.",
                success=False,
            )

    # 6. Detect no changes (basic fields)
    no_change = (
        payload.po_number == po.po_number
        and payload.work_order_number == po.work_order_number
        and payload.field_order == po.field_order
        and payload.po_date == po.po_date
        and payload.client_id == po.client_id
        and payload.project_id == po.project_id
        and payload.quantity == po.quantity
        and payload.valid_from == po.valid_from
        and payload.valid_to == po.valid_to
        and payload.location == po.location
    )

    # 7. Types/Activities: Build current and new mappings
    current_po_type_activities = (
        db.query(POTypeActivity, POType)
        .join(POType, POTypeActivity.po_type_id == POType.id)
        .filter(
            POType.purchase_order_id == po_id,
            POTypeActivity.is_active == 1,
            POType.is_active == 1,
        )
        .all()
    )
    current_type_activities = {}
    for pta, pt in current_po_type_activities:
        current_type_activities.setdefault(pt.type_id, set()).add(pta.activity_id)

    new_type_activities = {}
    if payload.types:
        # --- Duplicate type check in payload ---
        type_ids_list = [t.type_id for t in payload.types]
        if len(type_ids_list) != len(set(type_ids_list)):
            return ErrorResponse(
                code=400,
                message="Duplicate type IDs found in types payload.",
                success=False,
            )
        for t in payload.types:
            # --- Duplicate activity check in payload ---
            activity_ids = [a.activity_id for a in t.activities or []]
            if len(activity_ids) != len(set(activity_ids)):
                return ErrorResponse(
                    code=400,
                    message=f"Duplicate activity IDs found for type id {t.type_id}.",
                    success=False,
                )
            new_type_activities[t.type_id] = set(activity_ids)

    # 8. Detect no changes in types/activities and circle
    from app.models.model import POCircle

    current_po_circles = (
        db.query(POCircle)
        .filter(POCircle.purchase_order_id == po_id, POCircle.is_active == 1)
        .all()
    )
    current_circle_ids = {pc.circle_id for pc in current_po_circles}

    new_circle_ids = None
    if getattr(payload, "circles", None):
        new_circle_ids = {c.id for c in payload.circles if getattr(c, "id", None)}

    circle_change = False
    if new_circle_ids is not None and new_circle_ids != current_circle_ids:
        circle_change = True

    if (
        no_change
        and current_type_activities == new_type_activities
        and not circle_change
    ):
        return ErrorResponse(
            code=400,
            message="No changes detected.",
            success=False,
        )

    # 8a. Zoho-synced rows: header fields and circles are owned by Zoho and
    #     are silently ignored here. Only types/activities are applied. If
    #     the caller sent no type/activity changes, there is nothing to do.
    if is_zoho_synced and current_type_activities == new_type_activities:
        return ErrorResponse(
            code=400,
            message=(
                "No type/activity changes detected. Header fields and circles "
                "on Zoho-synced Purchase Orders must be edited in Zoho Books."
            ),
            success=False,
        )

    # 8b. Zoho-synced rows: sum(activity amount) * po.quantity must equal
    #     the Zoho document total captured at sync time. Activity amounts
    #     are per-unit; Zoho stores the line total.
    if (
        is_zoho_synced
        and po.zoho_total_amount is not None
        and current_type_activities != new_type_activities
    ):
        sum_amounts = sum(
            float(a.amount or 0)
            for t in (payload.types or [])
            for a in (t.activities or [])
        )
        qty = float(po.quantity or 0)
        line_total = sum_amounts * qty
        zoho_total = float(po.zoho_total_amount)
        if abs(line_total - zoho_total) > 0.01:
            expected_per_unit = (zoho_total / qty) if qty else 0
            return ErrorResponse(
                code=400,
                message=(
                    f"Activity amounts x quantity (Rs.{sum_amounts:,.2f} x {qty:g} = "
                    f"Rs.{line_total:,.2f}) does not match the Zoho document total "
                    f"(Rs.{zoho_total:,.2f}). Adjust the per-unit activity amounts "
                    f"so they sum to Rs.{expected_per_unit:,.2f}, or update the "
                    f"line-item amounts on Zoho and re-run sync."
                ),
                success=False,
            )

    # 9. Update PO fields (skip for Zoho-synced — header is read-only).
    if not is_zoho_synced:
        po.po_number = payload.po_number
        po.work_order_number = payload.work_order_number
        po.field_order = payload.field_order
        po.po_date = payload.po_date
        po.client_id = payload.client_id
        po.project_id = payload.project_id
        po.quantity = payload.quantity
        po.valid_from = payload.valid_from
        po.valid_to = payload.valid_to
        po.location = payload.location
        po.is_milestone_po = 1 if payload.is_milestone_po else 0

    # --- Update PO circles only if provided (skip for Zoho-synced) ---
    if new_circle_ids is not None and not is_zoho_synced:
        # validate circles
        valid_circle_ids = (
            db.query(Circle.id)
            .filter(Circle.id.in_(list(new_circle_ids)), Circle.is_active == 1)
            .all()
        )
        valid_circle_ids = {cid for (cid,) in valid_circle_ids}
        invalid_ids = [cid for cid in new_circle_ids if cid not in valid_circle_ids]
        if invalid_ids:
            return ErrorResponse(
                code=400,
                message=f"Circle(s) not found: {', '.join(map(str, invalid_ids))}.",
                success=False,
            )

        # deactivate existing
        if current_po_circles:
            db.query(POCircle).filter(
                POCircle.purchase_order_id == po_id, POCircle.is_active == 1
            ).update({"is_active": 0}, synchronize_session=False)

        # add new
        for circle_id in new_circle_ids:
            po_circle_id = generate_random_digit_id(employee_db)
            db.add(
                POCircle(
                    id=po_circle_id,
                    purchase_order_id=po_id,
                    circle_id=circle_id,
                    is_active=1,
                )
            )

    # Deactivate all POType and POTypeActivity records for this PO
    db.query(POTypeActivity).filter(
        POTypeActivity.po_type_id.in_(
            db.query(POType.id).filter(POType.purchase_order_id == po_id)
        )
    ).update({"is_active": 0}, synchronize_session=False)
    db.query(POType).filter(POType.purchase_order_id == po_id).update(
        {"is_active": 0}, synchronize_session=False
    )

    po_types_to_add = []
    po_type_activities_to_add = []
    type_id_to_po_type_id = {}

    if payload.types:
        for t in payload.types:
            # Check type exists
            type_exists = db.query(Type.id).filter(Type.id == t.type_id).scalar()
            if not type_exists:
                return ErrorResponse(
                    code=400,
                    message=f"Type with id {t.type_id} does not exist.",
                    success=False,
                )
            po_type_id = generate_random_digit_id(employee_db)
            po_type = POType(
                id=po_type_id,
                purchase_order_id=po.id,
                type_id=t.type_id,
                is_active=1,
            )
            po_types_to_add.append(po_type)
            type_id_to_po_type_id[t.type_id] = po_type_id

    if po_types_to_add:
        db.add_all(po_types_to_add)
        db.flush()

    if payload.types:
        for t in payload.types:
            po_type_id = type_id_to_po_type_id[t.type_id]
            if t.activities:
                for a in t.activities:
                    activity_exists = (
                        db.query(Activity.id)
                        .filter(Activity.id == a.activity_id)
                        .scalar()
                    )
                    if not activity_exists:
                        return ErrorResponse(
                            code=400,
                            message=f"Activity with id {a.activity_id} does not exist.",
                            success=False,
                        )
                    po_type_activity_id = generate_random_digit_id(employee_db)
                    po_type_activities_to_add.append(
                        POTypeActivity(
                            id=po_type_activity_id,
                            po_type_id=po_type_id,
                            activity_id=a.activity_id,
                            amount=getattr(a, "amount", None),
                            is_active=1,
                        )
                    )
    if po_type_activities_to_add:
        db.add_all(po_type_activities_to_add)

    db.commit()
    db.refresh(po)

    # Handle approve action if specified
    if action == POApprovalStatus.APPROVED.value:
        from app.crud.po.approvals import approve_po
        
        # Create approval payload
        approval_payload = POApprovalRequest(
            po_id=po_id,
            status=POApprovalStatus.APPROVED,
            remarks="Approved during edit"
        )
        
        # Call the existing approve_po function
        approval_result = approve_po(
            payload=approval_payload,
            db=db,
            employees_db=employee_db,
            attendance_db=attendance_db,
            current_user=current_user,
        )
        
        # If approval succeeded, update message
        response = build_po_response(po, db, attendance_db)
        if approval_result.success:
            return SuccessResponse(
                code=200,
                message="Purchase Order updated and approved successfully.",
                data=response,
                success=True,
            )
        else:
            # Update succeeded but approval failed
            return SuccessResponse(
                code=200,
                message=f"Purchase Order updated successfully. {approval_result.message}",
                data=response,
                success=True,
            )

    response = build_po_response(po, db, attendance_db)
    return SuccessResponse(
        code=200,
        message="Purchase Order updated successfully.",
        data=response,
        success=True,
    )


def get_all_purchase_orders(
    *,
    db: Session,
    attendance_db: Session,
    current_user: dict,
    filters: dict = None,
):
    filters = filters or {}
    po_number = filters.get("po_number")
    project_id = filters.get("project_id")
    client_id = filters.get("client_id")
    vendor_id = filters.get("vendor_id")
    circle_id = filters.get("circle_id")
    search = filters.get("search")
    po_date = filters.get("po_date")
    quantity = filters.get("quantity")
    columns = filters.get("columns")
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)
    action = filters.get("action")  # Filter by approval status
    po_kind = filters.get("po_kind")  # "client" / "vendor" / None=both

    from app.models.model import POApproval, POCircle

    # Hide soft-deleted POs from list responses by default.
    query = db.query(PurchaseOrder).filter(PurchaseOrder.is_active == 1)

    # po_kind discriminator — client POs have client_id set, vendor POs have vendor_id set.
    if po_kind == "client":
        query = query.filter(PurchaseOrder.client_id.isnot(None))
    elif po_kind == "vendor":
        query = query.filter(PurchaseOrder.vendor_id.isnot(None))

    # --- Apply CSV filters for all relevant fields ---
    query = csv_filter(query, PurchaseOrder.po_number, po_number, func_lower=True)
    query = csv_filter(query, PurchaseOrder.project_id, project_id, func_lower=False)
    query = csv_filter(query, PurchaseOrder.client_id, client_id, func_lower=False)
    query = csv_filter(query, PurchaseOrder.vendor_id, vendor_id, func_lower=False)
    query = csv_filter(query, PurchaseOrder.quantity, quantity, func_lower=False)
    # --- Search filter (partial match across multiple fields) ---
    query = search_filter(query, search, PurchaseOrder.po_number, PurchaseOrder.location)
    # For po_date, support CSV but treat as string date(s)
    if po_date:
        po_dates = [d.strip() for d in str(po_date).split(",") if d.strip()]
        if len(po_dates) == 1:
            query = query.filter(cast(PurchaseOrder.po_date, Date) == po_dates[0])
        else:
            query = query.filter(cast(PurchaseOrder.po_date, Date).in_(po_dates))
    # For circle_id, join POCircle and filter by CSV
    if circle_id:
        circle_ids = [int(x) for x in str(circle_id).split(",") if x.strip()]
        po_ids = [
            pc.purchase_order_id
            for pc in db.query(POCircle)
            .filter(POCircle.circle_id.in_(circle_ids), POCircle.is_active == 1)
            .all()
        ]
        if po_ids:
            query = query.filter(PurchaseOrder.id.in_(po_ids))
        else:
            query = query.filter(False)

    # Filter by approval action/status (latest record)
    if action is not None:
        # Subquery to get the latest approval record for each PO
        latest_approval_subquery = (
            db.query(
                POApproval.po_id,
                func.max(POApproval.approved_at).label("max_approved_at"),
            )
            .group_by(POApproval.po_id)
            .subquery()
        )

        # Get POs with latest approval status matching the filter
        po_ids_with_action = (
            db.query(POApproval.po_id)
            .join(
                latest_approval_subquery,
                (POApproval.po_id == latest_approval_subquery.c.po_id)
                & (POApproval.approved_at == latest_approval_subquery.c.max_approved_at),
            )
            .filter(POApproval.status == action)
            .distinct()
            .all()
        )

        po_ids_filtered = [po_id[0] for po_id in po_ids_with_action]

        # Special handling for PENDING: include POs with no approval records
        if action == POApprovalStatus.PENDING.value:
            # Get all PO IDs that exist in the query so far
            existing_po_ids_query = query.with_entities(PurchaseOrder.id)
            
            # Get PO IDs that have approval records
            po_ids_with_approvals = (
                db.query(POApproval.po_id).distinct().subquery()
            )

            # Get POs with no approvals using NOT IN
            po_ids_no_approvals = (
                existing_po_ids_query
                .filter(~PurchaseOrder.id.in_(db.query(po_ids_with_approvals)))
                .all()
            )

            po_ids_no_approvals_list = [po_id[0] for po_id in po_ids_no_approvals]

            # Combine: POs with status=0 + POs with no approvals
            po_ids_filtered = list(set(po_ids_filtered + po_ids_no_approvals_list))

        if po_ids_filtered:
            query = query.filter(PurchaseOrder.id.in_(po_ids_filtered))
        else:
            # No POs match the action filter
            query = query.filter(False)

    # Calculate total_records after all filters are applied
    total_records = query.count()
    
    # total_count should match total_records when filters are applied
    # This gives users the correct count of what they're viewing
    total_count = total_records

    # --- Pagination logic with is_all ---
    if is_all:
        pos = query.order_by(PurchaseOrder.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(pos)
    else:
        total_pages = (total_records + page_size - 1) // page_size
        offset = (page - 1) * page_size
        pos = (
            query.order_by(PurchaseOrder.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )

    # --- Column selection logic ---
    allowed_columns = {
        "po_number": "po_number",
        "work_order_number": "work_order_number",
        "field_order": "field_order",
        "po_date": "po_date",
        "client": "client",
        "project": "project",
        "circle": "circle",
        "quantity": "quantity",
        "valid_from": "valid_from",
        "valid_to": "valid_to",
        "location": "location",
        "line_items": "line_items",
    }
    columns_list = [
        "po_number",
        "work_order_number",
        "field_order",
        "project",
        "client",
        "circle",
        "po_date",
        "quantity",
        "valid_from",
        "valid_to",
        "location",
        "line_items",
    ]
    total_columns = len(columns_list)
    default_columns = [
        "po_number",
        "work_order_number",
        "field_order",
        "project",
        "client",
        "circle",
        "po_date",
        "quantity",
    ]

    columns_param = (
        filters.get("columns") if filters and "columns" in filters else columns
    )
    requested_columns = (
        [col.strip() for col in columns_param.split(",") if col.strip()]
        if columns_param
        else []
    )
    if requested_columns:
        if "id" not in requested_columns:
            requested_columns.insert(0, "id")
    else:
        requested_columns = []

    if requested_columns:
        user_requested = [col for col in requested_columns if col != "id"]
        invalid_columns = [col for col in user_requested if col not in allowed_columns]
        if invalid_columns:
            return ErrorResponse(
                code=400,
                message=f"Invalid columns requested: {', '.join(invalid_columns)}",
                success=False,
            )

    # --- Bulk fetch related objects for mapping (optimized) ---
    po_ids = [po.id for po in pos]
    # Pre-fetch all circles, projects, clients, types, activities for all POs in one go
    circle_map = {}
    project_map = {}
    client_map = {}

    if po_ids:
        # Circles
        from app.models.model import POCircle

        po_circles = (
            db.query(POCircle.purchase_order_id, POCircle.circle_id)
            .filter(POCircle.purchase_order_id.in_(po_ids), POCircle.is_active == 1)
            .all()
        )
        circle_ids = [pc.circle_id for pc in po_circles]
        from app.models.model import Circle

        circles = (
            db.query(Circle.id, Circle.name, Circle.code)
            .filter(Circle.id.in_(circle_ids))
            .all()
        )
        circle_obj_map = {
            c.id: {"id": c.id, "name": c.name, "code": c.code} for c in circles
        }
        for pc in po_circles:
            circle_map.setdefault(pc.purchase_order_id, []).append(
                circle_obj_map.get(pc.circle_id)
            )

        # Projects
        from app.models.model import Project

        project_ids = list({po.project_id for po in pos})
        projects = (
            db.query(Project.id, Project.name).filter(Project.id.in_(project_ids)).all()
        )
        project_map = {p.id: {"id": p.id, "name": p.name} for p in projects}

        # Clients
        from app.models.model import Client

        client_ids = list({po.client_id for po in pos})
        clients = (
            db.query(Client.id, Client.company_name)
            .filter(Client.id.in_(client_ids))
            .all()
        )
        client_map = {c.id: {"id": c.id, "name": c.company_name} for c in clients}

    po_types = (
        db.query(POType)
        .filter(POType.purchase_order_id.in_(po_ids), POType.is_active == 1)
        .all()
    )
    po_type_ids = [pt.id for pt in po_types]
    po_type_map = {pt.id: pt for pt in po_types}

    po_type_activities = (
        db.query(POTypeActivity)
        .filter(
            POTypeActivity.po_type_id.in_(po_type_ids), POTypeActivity.is_active == 1
        )
        .all()
    )

    type_ids = {pt.type_id for pt in po_types}
    activity_ids = {pta.activity_id for pta in po_type_activities}

    type_map = {
        t.id: t.name for t in db.query(Type).filter(Type.id.in_(type_ids)).all()
    }
    activity_map = {
        a.id: a.name
        for a in db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
    }

    # Group by PO for types/activities
    po_types_map = {}
    for pt in po_types:
        po_id = pt.purchase_order_id
        if po_id not in po_types_map:
            po_types_map[po_id] = {}
        po_types_map[po_id][pt.type_id] = {
            "id": pt.type_id,
            "name": type_map.get(pt.type_id, ""),
            "activities": [],
        }
    for pta in po_type_activities:
        pt = po_type_map.get(pta.po_type_id)
        if pt:
            po_id = pt.purchase_order_id
            if po_id in po_types_map and pt.type_id in po_types_map[po_id]:
                po_types_map[po_id][pt.type_id]["activities"].append(
                    {
                        "id": pta.activity_id,
                        "po_activity_id": pta.id,
                        "name": activity_map.get(pta.activity_id, ""),
                        "amount": pta.amount,
                    }
                )

    # Line items (Zoho SO/PO mirror) — bulk fetch + group by PO for speed.
    line_items_map = {}
    if po_ids:
        line_item_rows = (
            db.query(POLineItem)
            .filter(
                POLineItem.purchase_order_id.in_(po_ids),
                POLineItem.is_active == 1,
            )
            .order_by(POLineItem.id.asc())
            .all()
        )
        for li in line_item_rows:
            line_items_map.setdefault(li.purchase_order_id, []).append(
                format_line_item(li)
            )

    # --- Build response using assemble_po_response for each PO, but use pre-fetched data for speed ---
    response = []
    for po in pos:
        po_data = assemble_po_response(po, db, attendance_db)
        po_data["circle"] = circle_map.get(po.id, [])
        po_data["project"] = project_map.get(po.project_id)
        # client_map is keyed by po.client_id (NULL for vendor POs). When the
        # row has no client_id, keep the client assemble_po_response derived
        # from the project instead of clobbering it with None.
        po_data["client"] = client_map.get(po.client_id) or po_data.get("client")
        po_data["types"] = list(po_types_map.get(po.id, {}).values())
        po_data["line_items"] = line_items_map.get(po.id, [])
        if requested_columns:
            filtered_data = {}
            for col in requested_columns:
                key = allowed_columns.get(col)
                if key and key in po_data:
                    filtered_data[col] = po_data[key]
            response.append(filtered_data)
        else:
            response.append(po_data)

    return SuccessResponse(
        code=200,
        message="Purchase Orders fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": len(response),
            "total_pages": total_pages,
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "purchase_orders": response,
        },
        success=True,
    )


def get_purchase_order_by_id(
    *,
    po_id: int,
    db: Session,
    attendance_db: Session,
    current_user: dict,
):
    # Authentication check
    if not current_user:
        return current_user

    po = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == po_id, PurchaseOrder.is_active == 1)
        .first()
    )
    if not po:
        return ErrorResponse(
            code=404, message="Purchase Order not found.", success=False
        )

    response = build_po_response(po, db, attendance_db)
    return SuccessResponse(
        code=200,
        message="Purchase Order fetched successfully.",
        data=response,
        success=True,
    )


def get_purchase_orders_by_project_id(
    *,
    db: Session,
    attendance_db: Session,
    project_id: int,
    current_user: dict,
    search: str = None,
    kind: str = None,
    client_id: int = None,
):


    query = db.query(PurchaseOrder).filter(
        PurchaseOrder.project_id == project_id,
        PurchaseOrder.is_active == 1,
    )
    if kind == "client":
        query = query.filter(PurchaseOrder.client_id.isnot(None))
    elif kind == "vendor":
        query = query.filter(PurchaseOrder.vendor_id.isnot(None))
    if client_id is not None:
        query = query.filter(PurchaseOrder.client_id == client_id)
    if search:
        query = search_filter(query, search, PurchaseOrder.po_number)
    po_list = query.order_by(PurchaseOrder.created_at.desc()).all()
    if not po_list:
        return SuccessResponse(
            code=200,
            message="No purchase orders found for this project.",
            data=[],
            success=True,
        )

    result = [build_po_response(po, db, attendance_db) for po in po_list]
    return SuccessResponse(
        code=200,
        message="Purchase orders fetched successfully.",
        data=result,
        success=True,
    )


def delete_purchase_order(
    *,
    po_id: int,
    db: Session,
    attendance_db: Session,
    current_user: dict,
):
    """
    Soft-delete a Purchase Order.

    A PO can be deleted ONLY if it is "empty":
      - it has NO active POType rows (and therefore no active activities), AND
      - it is NOT referenced by any WorkSite (cross-DB check, attendance DB)

    On success:
      - purchase_orders.is_active = 0
      - all POCircle rows for this PO are deactivated (housekeeping)

    Already-soft-deleted POs return 404.
    """
    po = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == po_id, PurchaseOrder.is_active == 1)
        .first()
    )
    if not po:
        return ErrorResponse(
            code=404,
            message="Purchase Order not found.",
            success=False,
        )

    # Block delete on Zoho-synced rows. Delete in Zoho, then run sync.
    if po.zoho_salesorder_id or po.zoho_purchaseorder_id:
        kind = "Sales Order" if po.zoho_salesorder_id else "Purchase Order"
        return ErrorResponse(
            code=400,
            message=(
                f"This row is synced from a Zoho {kind}. Delete it in Zoho Books, "
                f"then run sync."
            ),
            success=False,
        )

    # Block delete if any active types/activities exist on this PO.
    active_types_count = (
        db.query(func.count(POType.id))
        .filter(POType.purchase_order_id == po_id, POType.is_active == 1)
        .scalar()
        or 0
    )
    if active_types_count > 0:
        active_activities_count = (
            db.query(func.count(POTypeActivity.id))
            .join(POType, POTypeActivity.po_type_id == POType.id)
            .filter(
                POType.purchase_order_id == po_id,
                POType.is_active == 1,
                POTypeActivity.is_active == 1,
            )
            .scalar()
            or 0
        )
        return ErrorResponse(
            code=400,
            message=(
                "Cannot delete this Purchase Order — it still has "
                f"{active_types_count} active type(s) and "
                f"{active_activities_count} active activity record(s). "
                "Remove them first."
            ),
            success=False,
        )

    # Block delete if any WorkSite references this PO (cross-DB).
    if attendance_db is not None:
        try:
            from app.models.model import WorkSite

            site_count = (
                attendance_db.query(func.count(WorkSite.id))
                .filter(WorkSite.purchase_order_id == po_id)
                .scalar()
                or 0
            )
        except Exception:
            site_count = 0
        if site_count > 0:
            return ErrorResponse(
                code=400,
                message=(
                    f"Cannot delete this Purchase Order — it is in use "
                    f"on {site_count} work site(s)."
                ),
                success=False,
            )

    # All clear — soft-delete.
    po.is_active = 0

    # Housekeeping: deactivate any POCircle rows so they don't dangle
    # against a deleted PO.
    db.query(POCircle).filter(
        POCircle.purchase_order_id == po_id, POCircle.is_active == 1
    ).update({"is_active": 0}, synchronize_session=False)

    db.commit()

    return SuccessResponse(
        code=200,
        message="Purchase Order deleted successfully.",
        data={"id": po_id, "po_number": po.po_number},
        success=True,
    )


def assign_types_activities_to_po(
    *,
    payload: AssignTypesActivitiesToPO,
    db: Session,
    employee_db: Session,
    attendance_db: Session,
    current_user: dict,
    po_id: int,
):
    """
    Assign / replace the type-activity tree on a PO.

    Mirrors the types/activities portion of update_purchase_order exactly:
    - Validates types/activities exist and have no duplicates within the payload.
    - Soft-deactivates existing POType + POTypeActivity rows for this PO.
    - Inserts fresh POType + POTypeActivity rows from the payload.
    - Single commit at the end.

    Allowed on BOTH Zoho-synced and WFMS-native POs (types/activities are
    always WFMS-managed; Zoho has no equivalent concept).
    """
    po = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == po_id, PurchaseOrder.is_active == 1)
        .first()
    )
    if not po:
        return ErrorResponse(
            code=404, message="Purchase Order not found.", success=False
        )

    # Duplicate type check
    type_ids_list = [t.type_id for t in payload.types]
    if len(type_ids_list) != len(set(type_ids_list)):
        return ErrorResponse(
            code=400,
            message="Duplicate type IDs found in types payload.",
            success=False,
        )

    # Per-type duplicate activity check + existence check
    for t in payload.types:
        activity_ids = [a.activity_id for a in (t.activities or [])]
        if len(activity_ids) != len(set(activity_ids)):
            return ErrorResponse(
                code=400,
                message=f"Duplicate activity IDs found for type id {t.type_id}.",
                success=False,
            )
        type_exists = db.query(Type.id).filter(Type.id == t.type_id).scalar()
        if not type_exists:
            return ErrorResponse(
                code=400,
                message=f"Type with id {t.type_id} does not exist.",
                success=False,
            )
        for a in t.activities or []:
            activity_exists = (
                db.query(Activity.id).filter(Activity.id == a.activity_id).scalar()
            )
            if not activity_exists:
                return ErrorResponse(
                    code=400,
                    message=f"Activity with id {a.activity_id} does not exist.",
                    success=False,
                )

    # For Zoho-synced POs: sum(activity amount) * po.quantity must equal
    # the Zoho document total (salesorder.sub_total / purchaseorder.sub_total)
    # captured at sync time. Activity amounts are per-unit; Zoho stores the
    # line total. WFMS-native POs have NULL zoho_total_amount and skip this.
    if po.zoho_total_amount is not None:
        sum_amounts = sum(
            float(a.amount or 0) for t in payload.types for a in (t.activities or [])
        )
        qty = float(po.quantity or 0)
        line_total = sum_amounts * qty
        zoho_total = float(po.zoho_total_amount)
        # 1-paisa tolerance handles float rounding (Zoho sometimes returns
        # 199.999999 for what was entered as 200).
        if abs(line_total - zoho_total) > 0.01:
            expected_per_unit = (zoho_total / qty) if qty else 0
            return ErrorResponse(
                code=400,
                message=(
                    f"Activity amounts x quantity (Rs.{sum_amounts:,.2f} x {qty:g} = "
                    f"Rs.{line_total:,.2f}) does not match the Zoho document total "
                    f"(Rs.{zoho_total:,.2f}). Adjust the per-unit activity amounts "
                    f"so they sum to Rs.{expected_per_unit:,.2f}, or update the "
                    f"line-item amounts on Zoho and re-run sync."
                ),
                success=False,
            )

    # Soft-deactivate existing rows for this PO — same as update_po does today.
    db.query(POTypeActivity).filter(
        POTypeActivity.po_type_id.in_(
            db.query(POType.id).filter(POType.purchase_order_id == po_id)
        )
    ).update({"is_active": 0}, synchronize_session=False)
    db.query(POType).filter(POType.purchase_order_id == po_id).update(
        {"is_active": 0}, synchronize_session=False
    )

    po_types_to_add = []
    po_type_activities_to_add = []
    type_id_to_po_type_id = {}

    for t in payload.types:
        po_type_id = generate_random_digit_id(employee_db)
        po_types_to_add.append(
            POType(
                id=po_type_id,
                purchase_order_id=po.id,
                type_id=t.type_id,
                is_active=1,
            )
        )
        type_id_to_po_type_id[t.type_id] = po_type_id

    if po_types_to_add:
        db.add_all(po_types_to_add)
        db.flush()

    for t in payload.types:
        po_type_id = type_id_to_po_type_id[t.type_id]
        for a in t.activities or []:
            po_type_activities_to_add.append(
                POTypeActivity(
                    id=generate_random_digit_id(employee_db),
                    po_type_id=po_type_id,
                    activity_id=a.activity_id,
                    amount=a.amount,
                    is_active=1,
                )
            )
    if po_type_activities_to_add:
        db.add_all(po_type_activities_to_add)

    db.commit()
    db.refresh(po)

    response = build_po_response(po, db, attendance_db)
    return SuccessResponse(
        code=200,
        message="Types and activities assigned successfully.",
        data=response,
        success=True,
    )
