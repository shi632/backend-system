"""
Invoice Operations - Store invoice details received from client.

This module handles site-wise invoice submission operations.

Flow:
    1. Work Done → WCC Submitted → WCC Accepted
    2. Client sends invoice for specific work site
    3. System stores invoice for all assignments at that site in the WCC bundle

Key Concepts:
    - Invoice is SITE-WISE within a WCC bundle
    - Same WCC bundle can have multiple invoices for different sites
    - Only assignments with ACCEPTED WCC status can be invoiced
    - Prevents duplicate invoices for same assignment

Author: WFMS Backend Team
Last Updated: 2024
"""
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

import os
from uuid import uuid4

from fastapi import UploadFile

from app.crud.invoice.constants import (
    InvoiceEventAction,
    InvoiceStatus,
)
from app.crud.wcc.constants import WCCStatus
from app.models.model import (
    AssignWork,
    InvoiceEvent,
    InvoiceFile,
    InvoiceSubmission,
    WCCSubmission,
)
from app.schemas.invoice import InvoiceSubmitRequest
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def submit_invoice(
    attendance_db: Session,
    employees_db: Session,
    request: InvoiceSubmitRequest,
    current_user: dict,
    files: list[UploadFile] = None,
) -> SuccessResponse | ErrorResponse:
    """
    Store invoice details received from client - SITE-WISE INVOICING.

    This function processes invoice submission for a specific work site within a WCC bundle.
    It creates invoice records for all assignments at the specified site that have accepted WCC status.

    Flow:
        1. Validate input fields (wcc_bundle_id, work_site_id, invoice details)
        2. Query WCC submissions for the bundle + site with ACCEPTED status
        3. Get all assignments from these WCC submissions
        4. For each assignment:
           - Check if WCC is ACCEPTED
           - Check if invoice already exists (prevent duplicates)
           - Create invoice record if valid
           - Update work_assignment table
           - Create audit event
        5. Commit transaction and return results

    Args:
        attendance_db (Session): Attendance database session
        employees_db (Session): Employees database session
        request (InvoiceSubmitRequest): Invoice submission request containing:
            - wcc_bundle_id (int): WCC bundle ID (REQUIRED)
            - work_site_id (int): Work site ID (REQUIRED)
            - invoice_no (str): Invoice number from client (REQUIRED)
            - invoice_date (str): Invoice date YYYY-MM-DD (REQUIRED)
            - invoice_amount (float): Total invoice amount (REQUIRED)
            - invoice_status (int): Optional, default 2 (SUBMITTED)
            - remarks (str): Optional notes
        current_user (dict): Current authenticated user with employee_id and role

    Returns:
        SuccessResponse: On success with processed assignments data
        ErrorResponse: On validation failure, no assignments found, or other errors

    Raises:
        No direct exceptions - returns ErrorResponse for all error cases

    Example:
        >>> request = InvoiceSubmitRequest(
        ...     wcc_bundle_id=692500896996,
        ...     work_site_id=937030211732,
        ...     invoice_no="INV-001",
        ...     invoice_date="2024-01-15",
        ...     invoice_amount=1310.50
        ... )
        >>> result = submit_invoice(db, emp_db, request, user)

    Database Updates:
        1. invoice_submissions: Creates one record per assignment
        2. work_assignments: Updates invoice_status and invoice_current_id
        3. invoice_events: Creates audit log entry for each invoice
    
    Business Rules:
        - Only processes assignments with WCC status >= ACCEPTED (3)
        - Skips assignments that already have invoices
        - All assignments in one API call get same invoice_bundle_id
        - Returns error if no assignments can be processed
        - Returns partial error if some assignments skipped
    """
    
    submitted_by = current_user["employee_id"]
    submitted_role = current_user.get("role", "").upper()

    # Validate required fields
    if not request.wcc_bundle_id or not request.work_site_id:
        return ErrorResponse(
            code=400,
            message="wcc_bundle_id and work_site_id are required"
        )
    
    if not request.invoice_no or not request.invoice_date:
        return ErrorResponse(
            code=400,
            message="invoice_no and invoice_date are required"
        )
    
    if not request.invoice_amount:
        return ErrorResponse(
            code=400,
            message="invoice_amount is required"
        )
    
    # Get all WCC submissions for this bundle and site with ACCEPTED status
    wcc_submissions = attendance_db.query(WCCSubmission).filter(
        WCCSubmission.wcc_bundle_id == request.wcc_bundle_id,
        WCCSubmission.work_site_id == request.work_site_id,
        WCCSubmission.wcc_status >= WCCStatus.ACCEPTED
    ).all()
    
    if not wcc_submissions:
        return ErrorResponse(
            code=404,
            message=f"No accepted WCC submissions found for bundle {request.wcc_bundle_id} at site {request.work_site_id}"
        )
    
    # Get all assignment IDs from these WCC submissions
    assignment_ids = [wcc.work_assignment_id for wcc in wcc_submissions]
    
    # Fetch all assignments
    target_assignments = attendance_db.query(AssignWork).filter(
        AssignWork.id.in_(assignment_ids)
    ).all()
    
    if not target_assignments:
        return ErrorResponse(
            code=404,
            message=f"No assignments found for bundle {request.wcc_bundle_id} at site {request.work_site_id}"
        )
    
    
    # Parse invoice_date
    invoice_date = None
    if request.invoice_date:
        try:
            invoice_date = datetime.strptime(request.invoice_date, "%Y-%m-%d").date()
        except (ValueError, AttributeError):
            return ErrorResponse(
                code=400,
                message="Invalid invoice_date format. Use YYYY-MM-DD"
            )
    
    # Get invoice status
    invoice_status = request.invoice_status
    
    # Check if invoice already exists for this work_site + bundle
    existing_invoice = attendance_db.query(InvoiceSubmission).filter(
        InvoiceSubmission.work_site_id == request.work_site_id,
        InvoiceSubmission.wcc_bundle_id == request.wcc_bundle_id
    ).first()
    
    if existing_invoice:
        return ErrorResponse(
            code=400,
            message=f"Invoice already exists for work site {request.work_site_id} in bundle {request.wcc_bundle_id}",
            data={
                "existing_invoice_id": existing_invoice.id,
                "existing_invoice_no": existing_invoice.invoice_no
            }
        )
    
    # Generate ONE invoice ID for all assignments
    invoice_id = generate_random_digit_id(employees_db)
    
    # CREATE ONE invoice for all assignments
    new_invoice = InvoiceSubmission(
        id=invoice_id,
        wcc_bundle_id=request.wcc_bundle_id,
        work_site_id=request.work_site_id,
        invoice_date=invoice_date,
        invoice_no=request.invoice_no,
        invoice_amount=request.invoice_amount,
        invoice_status=invoice_status,
        remarks=request.remarks,
        submitted_by=submitted_by,
        submitted_role=submitted_role,
        submitted_at=func.now(),
        created_at=func.now(),
        updated_at=func.now(),
    )
    attendance_db.add(new_invoice)
    attendance_db.flush()
    
    # Create invoice event
    invoice_event = InvoiceEvent(
        id=generate_random_digit_id(employees_db),
        invoice_submission_id=invoice_id,
        action=InvoiceEventAction.SUBMITTED,
        from_status=None,
        to_status=invoice_status,
        actor_id=submitted_by,
        actor_role=submitted_role,
        comment=f"Invoice {request.invoice_no} submitted for work site {request.work_site_id}"
    )
    attendance_db.add(invoice_event)
    
    # ========================================
    # Step 5: Update All Assignments with this Invoice ID
    # ========================================
    # Process each assignment
    processed_assignments = []
    skipped_not_accepted = []  # Track assignments where WCC is not accepted
    
    for assignment in target_assignments:
        # Get WCC submission for this assignment
        wcc_submission = attendance_db.query(WCCSubmission).filter(
            WCCSubmission.work_assignment_id == assignment.id,
            WCCSubmission.wcc_bundle_id == request.wcc_bundle_id
        ).first()
        
        if not wcc_submission:
            skipped_not_accepted.append({
                "assignment_id": assignment.id,
                "reason": "No WCC submission found for this assignment in the bundle"
            })
            continue
        
        if wcc_submission.wcc_status < WCCStatus.ACCEPTED:
            skipped_not_accepted.append({
                "assignment_id": assignment.id,
                "wcc_id": wcc_submission.id,
                "wcc_status": wcc_submission.wcc_status,
                "reason": f"WCC {wcc_submission.id} is not ACCEPTED yet (status: {wcc_submission.wcc_status})"
            })
            continue  # Skip if WCC not accepted
        
        # Update work assignment with the invoice reference
        assignment.invoice_status = invoice_status
        assignment.invoice_current_id = invoice_id
        assignment.updated_at = func.now()
        
        processed_assignments.append({
            "assignment_id": assignment.id,
            "work_site_id": assignment.work_site_id,
            "invoice_id": invoice_id,
            "invoice_no": request.invoice_no,
            "invoice_amount": request.invoice_amount,
            "remarks": request.remarks
        })
    
    # ========================================
    # Step 6: Handle Skipped Assignments
    # ========================================
    # If all assignments were skipped, return error
    if not processed_assignments:
        return ErrorResponse(
            code=400,
            message=f"No assignments processed. {len(skipped_not_accepted)} WCC not accepted.",
            data={"skipped_not_accepted": skipped_not_accepted}
        )
    
    # ========================================
    # Step 7: Save Invoice Files
    # ========================================
    saved_file_paths = []
    if files and len(files) > 0:
        # Create directory for invoice files
        upload_base_dir = os.path.join("static", "invoice_files", str(invoice_id))
        os.makedirs(upload_base_dir, exist_ok=True)
        
        for file in files:
            if not file or not file.filename:
                continue
            
            # Generate unique filename
            ext = os.path.splitext(file.filename)[1]
            filename = f"invoice_{invoice_id}_{uuid4().hex}{ext}"
            file_path = os.path.join(upload_base_dir, filename)
            
            # Save file
            file.file.seek(0)
            with open(file_path, "wb") as f:
                f.write(file.file.read())
            
            # Create invoice file record
            invoice_file = InvoiceFile(
                id=generate_random_digit_id(employees_db),
                invoice_id=invoice_id,
                file_path=file_path,
                created_at=func.now(),
                updated_at=func.now(),
            )
            attendance_db.add(invoice_file)
            saved_file_paths.append(file_path)
    
    # ========================================
    # Step 8: Commit and Return Success
    # ========================================
    attendance_db.commit()
    
    # Build response message and data
    response_data = {
        "wcc_bundle_id": request.wcc_bundle_id,
        "work_site_id": request.work_site_id,
        "invoice_no": request.invoice_no,
        "invoice_amount": request.invoice_amount,
        "processed_assignments": processed_assignments,
        "total_assignments": len(processed_assignments),
        "uploaded_files": saved_file_paths,
        "total_files": len(saved_file_paths)
    }
    
    message = f"Invoice {request.invoice_no} stored successfully for {len(processed_assignments)} assignments at site {request.work_site_id}"
    if saved_file_paths:
        message += f" with {len(saved_file_paths)} file(s)"
    
    return SuccessResponse(
        code=200,
        message=message,
        data=response_data,
        success=True,
    )
    