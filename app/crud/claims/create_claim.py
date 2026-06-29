"""
CRUD for creating a claim with form-data (JSON + files).
Follows the same structure and ID generation as employee CRUD.
"""

import os
from datetime import datetime
from typing import Dict
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.models.model import (
    AssignWork,
    Circle,
    ClaimExpense,
    ClaimFile,
    Claims,
    ClaimSite,
    Employee,
    ExpenseTravelCompanion,
    Project,
    ProjectSite,
    PurchaseOrder,
    Site,
    WorkSite,
)
from app.schemas.claims import ClaimFormPayload, ClaimSiteType
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def create_claim(
    *,
    payload: ClaimFormPayload,
    files_by_key: Dict[str, UploadFile],
    reimbursement_db: Session,
    employees_db: Session,
    projects_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    employee_id = current_user["employee_id"]
    employee = (
        employees_db.query(Employee)
        .filter(Employee.employee_id == employee_id, Employee.is_active == 1)
        .first()
    )
    if not employee:
        return ErrorResponse(code=404, message="Employee not found or inactive.")

    project = (
        projects_db.query(Project)
        .filter(Project.id == payload.project_id, Project.is_active == 1)
        .first()
    )
    if not project:
        return ErrorResponse(code=404, message="Project not found.")

    circle = (
        projects_db.query(Circle)
        .filter(Circle.id == payload.circle_id, Circle.is_active == 1)
        .first()
    )
    if not circle:
        return ErrorResponse(code=404, message="Circle not found.")

    # Project and circle validations are based on site mappings
    # For GENERAL type, sites are optional
    site_ids = [s.id for s in payload.site_id]
    
    if site_ids:
        sites = (
            projects_db.query(Site)
            .join(ProjectSite, ProjectSite.site_id == Site.id)
            .filter(
                Site.id.in_(site_ids),
                Site.is_active == 1,
                Site.circle_id == payload.circle_id,
                ProjectSite.project_id == payload.project_id,
                ProjectSite.is_active == 1,
            )
            .all()
        )
        if len(sites) != len(site_ids):
            return ErrorResponse(
                code=400,
                message="One or more sites are invalid or not linked to the specified project/circle.",
            )
    else:
        # For GENERAL type with no sites
        if payload.type != ClaimSiteType.GENERAL:
            return ErrorResponse(
                code=400,
                message="Sites are required for non-general claim types.",
            )

    if len(site_ids) == 1 and not getattr(payload, "date", None):
        return ErrorResponse(
            code=400, message="date is required for single-site claims."
        )

    for travel in payload.expense_type.travel:
        for companion in travel.travelling_with or []:
            if companion.id == employee_id:
                return ErrorResponse(
                    code=400, message="You cannot claim travelling with yourself."
                )
            existing_travel = (
                reimbursement_db.query(ExpenseTravelCompanion)
                .join(
                    ClaimExpense, ClaimExpense.id == ExpenseTravelCompanion.expense_id
                )
                .join(Claims, Claims.id == ClaimExpense.claim_id)
                .filter(
                    ExpenseTravelCompanion.employee_id == companion.id,
                    ClaimExpense.expense_type.ilike("travel"),
                )
                .first()
            )
            if existing_travel:
                return ErrorResponse(
                    code=400, message="Travel companion already has a travel claim"
                )

    referenced_keys = payload.referenced_file_keys()
    missing_keys = referenced_keys - set(files_by_key.keys())
    if missing_keys:
        return ErrorResponse(
            code=400,
            message="Missing files for provided file keys.",
            data={
                "missing_file_keys": sorted(missing_keys),
                "received_file_keys": sorted(files_by_key.keys()),
            },
        )
    if not (
        payload.expense_type.travel
        or payload.expense_type.da
        or payload.expense_type.hotel
        or payload.expense_type.other
    ):
        return ErrorResponse(
            code=400, message="At least one expense entry is required."
        )

    claim_id = generate_random_digit_id(employees_db)
    date_str = datetime.utcnow().strftime("%Y%m%d")
    claim_unique_id = f"CLM-{date_str}-{uuid4().hex[:8].upper()}"
    claim = Claims(
        id=claim_id,
        claim_unique_id=claim_unique_id,
        employee_id=current_user["employee_id"],
        claim_purpose=payload.purpose,
        claim_category=payload.expense_category.value,
        claim_type=payload.type.value,
        claim_date=getattr(payload, "date", None),
        remarks=payload.remarks,
        status="Submitted",
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    reimbursement_db.add(claim)
    reimbursement_db.flush()

    unique_site_ids = []
    seen_sites = set()

    # SINGLE-SITE: work_site_id is mandatory; validate it belongs to employee assignment for that date/site
    if payload.type == ClaimSiteType.SINGLE:
        site_sel = payload.site_id[0]
        site_id = site_sel.id
        unique_site_ids = [site_id]

        claim_date = getattr(payload, "date", None)
        if not claim_date:
            return ErrorResponse(code=400, message="date is required for single-site claims.")

        requested_ws_id = getattr(site_sel, "work_site_id", None)
        if requested_ws_id is None:
            return ErrorResponse(
                code=400,
                message="work_site_id is required for single-site claims.",
                data={"site_id": site_id},
            )

        start_dt = datetime.combine(claim_date, datetime.min.time())
        end_dt = datetime.combine(claim_date, datetime.max.time())

        work_sites = (
            attendance_db.query(WorkSite)
            .join(AssignWork, AssignWork.work_site_id == WorkSite.id)
            .filter(
                AssignWork.employee_id == employee_id,
                WorkSite.project_id == payload.project_id,
                WorkSite.circle_id == payload.circle_id,
                WorkSite.site_id == site_id,
                AssignWork.created_at >= start_dt,
                AssignWork.created_at <= end_dt,
            )
            .all()
        )

        if not work_sites:
            return ErrorResponse(
                code=400,
                message="No assigned work-site found for the selected date/site.",
                data={"site_id": site_id},
            )

        chosen_ws = next((ws for ws in work_sites if ws.id == requested_ws_id), None)
        if not chosen_ws:
            return ErrorResponse(
                code=400,
                message="Invalid work_site_id for the selected date/site.",
                data={
                    "site_id": site_id,
                    "requested_work_site_id": requested_ws_id,
                    "available_work_sites": [
                        {
                            "work_site_id": ws.id,
                            "purchase_order_id": ws.purchase_order_id,
                        }
                        for ws in work_sites
                    ],
                },
            )

        reimbursement_db.add(
            ClaimSite(
                id=generate_random_digit_id(employees_db),
                claim_id=claim.id,
                site_id=site_id,
                project_id=payload.project_id,
                purchase_order_id=chosen_ws.purchase_order_id,
                work_site_id=chosen_ws.id,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
        )

    elif payload.type == ClaimSiteType.MULTIPLE:
        # MULTIPLE-SITE: keep the PO flow (one row per (site, PO))
        site_selected_po_ids: dict[int, list[int]] = {}
        all_selected_po_ids: set[int] = set()

        for s in payload.site_id:
            po_ids = list(getattr(s, "purchase_order_ids", None) or [])
            # de-dup while preserving order
            seen_po = set()
            po_ids = [pid for pid in po_ids if not (pid in seen_po or seen_po.add(pid))]
            site_selected_po_ids[s.id] = po_ids
            all_selected_po_ids.update(po_ids)

        if not all_selected_po_ids:
            return ErrorResponse(
                code=400,
                message="purchase_order_ids is required for multiple-site claims.",
            )

        # Assigned POs from attendance.work_sites (one site can have multiple POs)
        assigned_work_sites = (
            attendance_db.query(WorkSite.site_id, WorkSite.purchase_order_id)
            .filter(
                WorkSite.site_id.in_(site_ids),
                WorkSite.project_id == payload.project_id,
            )
            .all()
        )
        assigned_site_pos: dict[int, set[int]] = {}
        for s_id, po_id in assigned_work_sites:
            assigned_site_pos.setdefault(s_id, set()).add(po_id)

        # Validate POs per site
        for s_id, po_ids in site_selected_po_ids.items():
            if not po_ids:
                return ErrorResponse(
                    code=400,
                    message="purchase_order_ids is required for each selected site.",
                    data={"site_id": s_id},
                )

            if s_id in assigned_site_pos:
                # Allow assigned POs, and if user selects a PO not assigned, allow it only if it belongs to project
                valid_assigned_pos = assigned_site_pos[s_id]
                non_assigned_po_ids = [pid for pid in po_ids if pid not in valid_assigned_pos]

                if non_assigned_po_ids:
                    po_rows = (
                        projects_db.query(PurchaseOrder.id, PurchaseOrder.project_id)
                        .filter(PurchaseOrder.id.in_(non_assigned_po_ids))
                        .all()
                    )
                    valid_project_po_ids = {
                        pid for (pid, proj_id) in po_rows if proj_id == payload.project_id
                    }
                    invalid_po_ids = sorted(list(set(non_assigned_po_ids) - valid_project_po_ids))
                    if invalid_po_ids:
                        return ErrorResponse(
                            code=400,
                            message=f"One or more PO IDs for site {s_id} are invalid. They must be either assigned to this site or belong to the project.",
                            data={
                                "site_id": s_id,
                                "invalid_po_ids": invalid_po_ids,
                                "valid_assigned_po_ids": sorted(list(valid_assigned_pos)),
                            },
                        )
            else:
                # Site not assigned: validate all selected POs belong to project
                po_rows = (
                    projects_db.query(PurchaseOrder.id, PurchaseOrder.project_id)
                    .filter(PurchaseOrder.id.in_(po_ids))
                    .all()
                )
                valid_project_po_ids = {
                    pid for (pid, proj_id) in po_rows if proj_id == payload.project_id
                }
                invalid_po_ids = sorted(list(set(po_ids) - valid_project_po_ids))
                if invalid_po_ids:
                    return ErrorResponse(
                        code=400,
                        message=f"One or more PO IDs for site {s_id} are invalid for the selected project.",
                        data={"site_id": s_id, "invalid_purchase_order_ids": invalid_po_ids},
                    )

        # Store one row per (site, PO)
        for site in payload.site_id:
            if site.id in seen_sites:
                continue
            seen_sites.add(site.id)
            unique_site_ids.append(site.id)

            po_ids_to_store = site_selected_po_ids.get(site.id) or []
            for po_id in po_ids_to_store:
                reimbursement_db.add(
                    ClaimSite(
                        id=generate_random_digit_id(employees_db),
                        claim_id=claim.id,
                        site_id=site.id,
                        project_id=payload.project_id,
                        purchase_order_id=po_id,
                        work_site_id=None,
                        created_at=datetime.utcnow(),
                        updated_at=datetime.utcnow(),
                    )
                )

    elif payload.type == ClaimSiteType.GENERAL:
        # GENERAL: sites are optional and can be multiple
        unique_site_ids = []
        if site_ids:
            # Process all provided sites
            seen_sites = set()
            for site_sel in payload.site_id:
                if site_sel.id in seen_sites:
                    continue
                seen_sites.add(site_sel.id)
                unique_site_ids.append(site_sel.id)
                
                # For general claims, we don't require work_site_id or purchase_order_id
                # We create a claim site entry without them
                reimbursement_db.add(
                    ClaimSite(
                        id=generate_random_digit_id(employees_db),
                        claim_id=claim.id,
                        site_id=site_sel.id,
                        project_id=payload.project_id,
                        purchase_order_id=None,
                        work_site_id=None,
                        created_at=datetime.utcnow(),
                        updated_at=datetime.utcnow(),
                    )
                )
        # If no site is provided, we skip creating ClaimSite entry

    else:
        return ErrorResponse(code=400, message="Invalid claim type.")

    upload_base_dir = os.path.join("static", "claim_receipts", str(claim.id))
    os.makedirs(upload_base_dir, exist_ok=True)

    def save_attachments(expense_id: int, attachments):
        saved_paths = []
        for attachment in attachments:
            upload = files_by_key.get(attachment.fileKey)
            if not upload:
                continue
            ext = os.path.splitext(upload.filename or "")[1]
            filename = f"claim_{claim.id}_expense_{expense_id}_{attachment.fileKey}_{uuid4().hex}{ext}"
            file_path = os.path.join(upload_base_dir, filename)
            upload.file.seek(0)
            with open(file_path, "wb") as f:
                f.write(upload.file.read())
            cf = ClaimFile(
                id=generate_random_digit_id(employees_db),
                expense_id=expense_id,
                file_path=file_path,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            reimbursement_db.add(cf)
            saved_paths.append(file_path)
        return saved_paths

    expenses_data = []

    for travel in payload.expense_type.travel:
        expense_id = generate_random_digit_id(employees_db)
        claim_expense = ClaimExpense(
            id=expense_id,
            claim_id=claim.id,
            expense_type="travel",
            amount_of_expense=travel.amount,
            travelling_from=travel.start_location,
            travelling_to=travel.end_location,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        reimbursement_db.add(claim_expense)
        reimbursement_db.flush()
        attachment_paths = save_attachments(claim_expense.id, travel.attachments)
        for companion in travel.travelling_with or []:
            reimbursement_db.add(
                ExpenseTravelCompanion(
                    id=generate_random_digit_id(employees_db),
                    expense_id=claim_expense.id,
                    employee_id=companion.id,
                    created_at=datetime.utcnow(),
                    updated_at=datetime.utcnow(),
                )
            )
        expenses_data.append(
            {
                "expense_id": claim_expense.id,
                "expense_type": "travel",
                "amount": travel.amount,
                "attachments": attachment_paths,
            }
        )

    for da_item in payload.expense_type.da:
        expense_id = generate_random_digit_id(employees_db)
        claim_expense = ClaimExpense(
            id=expense_id,
            claim_id=claim.id,
            expense_type="DA",
            amount_of_expense=da_item.amount,
            travelling_from=None,
            travelling_to=None,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        reimbursement_db.add(claim_expense)
        reimbursement_db.flush()
        attachment_paths = save_attachments(claim_expense.id, da_item.attachments)
        expenses_data.append(
            {
                "expense_id": claim_expense.id,
                "expense_type": "DA",
                "amount": da_item.amount,
                "attachments": attachment_paths,
            }
        )

    for other_item in payload.expense_type.other:
        expense_id = generate_random_digit_id(employees_db)
        expense_type_value = "other"
        claim_expense = ClaimExpense(
            id=expense_id,
            claim_id=claim.id,
            expense_type=expense_type_value,
            amount_of_expense=other_item.amount,
            travelling_from=None,
            travelling_to=None,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        reimbursement_db.add(claim_expense)
        reimbursement_db.flush()
        attachment_paths = save_attachments(claim_expense.id, other_item.attachments)
        expenses_data.append(
            {
                "expense_id": claim_expense.id,
                "expense_type": expense_type_value,
                "amount": other_item.amount,
                "attachments": attachment_paths,
            }
        )

    for hotel_item in payload.expense_type.hotel:
        expense_id = generate_random_digit_id(employees_db)
        expense_type_value = "hotel"
        claim_expense = ClaimExpense(
            id=expense_id,
            claim_id=claim.id,
            expense_type=expense_type_value,
            amount_of_expense=hotel_item.amount,
            travelling_from=None,
            travelling_to=None,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        reimbursement_db.add(claim_expense)
        reimbursement_db.flush()
        attachment_paths = save_attachments(claim_expense.id, hotel_item.attachments)
        expenses_data.append(
            {
                "expense_id": claim_expense.id,
                "expense_type": expense_type_value,
                "amount": hotel_item.amount,
                "attachments": attachment_paths,
            }
        )

    reimbursement_db.commit()
    response_data = {
        "claim_id": claim.id,
        "employee_id": claim.employee_id,
        "claim_purpose": claim.claim_purpose,
        "claim_category": claim.claim_category,
        "remarks": claim.remarks,
        "status": claim.status,
        "created_at": claim.created_at,
        "updated_at": claim.updated_at,
        "sites": unique_site_ids,
        "expenses": expenses_data,
    }
    return SuccessResponse(
        code=201,
        message="Claim created successfully.",
        data=response_data,
        success=True,
    )


def get_assigned_sites_by_date(
    *, date, attendance_db: Session, projects_db: Session, current_user: dict
):
    if not date:
        return ErrorResponse(code=400, message="date is required.")
    employee_id = current_user["employee_id"]
    start_dt = datetime.combine(date, datetime.min.time())
    end_dt = datetime.combine(date, datetime.max.time())
    assignments = (
        attendance_db.query(AssignWork, WorkSite)
        .join(WorkSite, AssignWork.work_site_id == WorkSite.id)
        .filter(
            AssignWork.employee_id == employee_id,
            AssignWork.created_at >= start_dt,
            AssignWork.created_at <= end_dt,
        )
        .all()
    )
    if not assignments:
        return SuccessResponse(
            code=200,
            message="No sites found for the selected date.",
            data={"sites": []},
            success=True,
        )
    site_ids = {ws.site_id for _, ws in assignments if ws.site_id}
    project_ids = {ws.project_id for _, ws in assignments if ws.project_id}
    circle_ids = {ws.circle_id for _, ws in assignments if ws.circle_id}

    site_map = (
        {
            site.id: site
            for site in projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
        }
        if site_ids
        else {}
    )
    project_map = (
        {
            proj.id: proj
            for proj in projects_db.query(Project)
            .filter(Project.id.in_(project_ids))
            .all()
        }
        if project_ids
        else {}
    )
    circle_map = (
        {
            cir.id: cir
            for cir in projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
        }
        if circle_ids
        else {}
    )

    sites_seen = {}
    for _, work_site in assignments:
        site_obj = site_map.get(work_site.site_id)
        project_obj = project_map.get(work_site.project_id)
        circle_obj = circle_map.get(work_site.circle_id)
        if work_site.site_id not in sites_seen:
            sites_seen[work_site.site_id] = {
                "site_id": work_site.site_id,
                "site_name": site_obj.name if site_obj else None,
                "site_address": site_obj.address if site_obj else None,
                "project_id": work_site.project_id,
                "project_name": project_obj.name if project_obj else None,
                "circle_id": work_site.circle_id,
                "circle_code": circle_obj.code if circle_obj else None,
                "circle_name": circle_obj.name if circle_obj else None,
                "work_site_id": work_site.id,
            }
    sites_data = list(sites_seen.values())
    return SuccessResponse(
        code=200,
        message="Sites fetched successfully.",
        data={"date": date, "sites": sites_data},
        success=True,
    )
