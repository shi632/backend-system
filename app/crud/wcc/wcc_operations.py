"""
WCC Operations - Submit WCC for work sites
"""
from datetime import datetime
from typing import List

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.crud.wcc.constants import WCCStatus, WCCEventAction, WCC_STATUS_LABELS
from app.crud.work_done.constants import WorkDoneStatus
from app.models.model import (
    AssignWork,
    WCCEvent,
    WCCSubmission,
    WorkDoneSubmission,
    WorkSite,
)
from app.schemas.wcc import (
    WCCSubmitRequest,
    WCCSubmitResponseItem,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def submit_wcc(
    attendance_db: Session,
    employees_db: Session,
    request: WCCSubmitRequest,
    current_user: dict,
) -> SuccessResponse | ErrorResponse:
    """
    Submit or Update WCC for work sites.
    
    This function handles both NEW WCC submissions and UPDATES to existing WCC records:
    - NEW: Creates WCC submission when assignment has wcc_status = READY_FOR_SUBMISSION
    - UPDATE: Updates existing WCC submission when status or details change (e.g., SUBMITTED → ACCEPTED)
    
    Process:
    1. Validates that all work sites exist
    2. Validates that each work site belongs to the specified PO (prevents accidental updates)
    3. Fetches assignments with wcc_status >= READY_FOR_SUBMISSION (includes already submitted)
    4. Verifies each assignment has submitted work done
    5. For each assignment:
       - If wcc_bundle_id provided: Find and UPDATE WCC submission with that bundle_id
       - Else if wcc_current_id exists: UPDATE existing WCC submission by ID
       - Else: CREATE new WCC submission with new bundle_id
    6. Creates WCCEvent log for each operation (tracks status changes and updates)
    7. Updates AssignWork.wcc_status and wcc_current_id
    
    Request Fields:
        Required:
        - work_site_id: Work site ID
        - po_id: Purchase order ID
        - status: WCC status to set (1-5)
        
        Optional (for targeting updates):
        - wcc_bundle_id: Bundle ID to update specific submission batch
        
        Optional (for WCC details):
        - wcc_sign_completion_dt: Date when WCC was signed/completed (YYYY-MM-DD format)
        - wcc_recieve_date: Date when WCC was received (YYYY-MM-DD format)
        - wcc_no: WCC certificate number
        - wcc_recieving_amt: Amount received for WCC
        - remarks: Additional notes or comments
        
        For UPDATES: Only non-null values are updated (preserves existing values)
    
    Use Cases:
    
    Case 1 - Initial Submission:
        Request: {work_site_id: 123, po_id: 456, status: 2}
        → Creates new WCC submission with new bundle_id (e.g., 789)
        → Event: SUBMITTED with status change READY_FOR_SUBMISSION → SUBMITTED
        → Returns bundle_id 789 in response
    
    Case 2 - Status Update (Client Response):
        Request: {work_site_id: 123, po_id: 456, status: 3, wcc_bundle_id: 789}
        → Finds WCC submissions with bundle_id=789 for work_site=123
        → Updates status from SUBMITTED to ACCEPTED
        → Event: UPDATED with status change SUBMITTED → ACCEPTED
        → Tracks who made the update and when
    
    Case 3 - Details Update:
        Request: {work_site_id: 123, po_id: 456, status: 3, wcc_bundle_id: 789, wcc_no: "WCC-2024-001", wcc_recieving_amt: 50000}
        → Finds WCC submissions with bundle_id=789
        → Updates WCC details (preserves existing non-null values)
        → Event: UPDATED with status remaining same
    
    WCC Bundle ID:
        - For NEW submissions: Generated automatically, groups all WCC submissions created in same API call
        - For UPDATES: Provided in request to target specific submission batch
        - This prevents updating wrong records when work site has multiple submission batches
    
    Args:
        attendance_db: Attendance database session
        employees_db: Employees database session
        request: WCCSubmitRequest with list of work sites (work_site_id, po_id, status, optional wcc_bundle_id and WCC details)
        current_user: Current user data dict with employee_id and role
    
    Returns:
        SuccessResponse with list of WCC IDs or ErrorResponse
    """
    
    submitted_by = current_user["employee_id"]
    submitted_role = current_user.get("role", "").upper()
    
    # Extract all work_site_ids and their target statuses, expected PO IDs, and optional fields
    work_site_status_map = {}
    work_site_expected_po_map = {}
    work_site_optional_fields_map = {}
    work_site_bundle_id_map = {}  # Bundle ID for each work site (for updates)
    
    for item in request.root:
        work_site_status_map[item.work_site_id] = item.status
        work_site_expected_po_map[item.work_site_id] = item.po_id
        work_site_bundle_id_map[item.work_site_id] = item.wcc_bundle_id
        # Store optional fields for this work site
        work_site_optional_fields_map[item.work_site_id] = {
            'wcc_sign_completion_dt': item.wcc_sign_completion_dt,
            'wcc_recieve_date': item.wcc_recieve_date,
            'wcc_no': item.wcc_no,
            'wcc_recieving_amt': item.wcc_recieving_amt,
            'remarks': item.remarks,
        }
    
    work_site_ids = list(work_site_status_map.keys())
    
    # Fetch work sites to validate they exist and belong to the correct POs
    work_sites = (
        attendance_db.query(WorkSite)
        .filter(WorkSite.id.in_(work_site_ids))
        .all()
    )
    
    if not work_sites:
        return ErrorResponse(
            code=404,
            message="No valid work sites found",
        )
    
    if len(work_sites) != len(work_site_ids):
        found_ids = {ws.id for ws in work_sites}
        missing_ids = set(work_site_ids) - found_ids
        return ErrorResponse(
            code=404,
            message=f"Work sites not found: {', '.join(map(str, missing_ids))}",
        )
    
    # Validate each work site belongs to the PO specified in the request
    mismatched_sites = []
    for ws in work_sites:
        expected_po = work_site_expected_po_map.get(ws.id)
        if ws.purchase_order_id != expected_po:
            mismatched_sites.append(
                f"Work site {ws.id} belongs to PO {ws.purchase_order_id}, not PO {expected_po}"
            )
    
    if mismatched_sites:
        return ErrorResponse(
            code=400,
            message=f"Work site and PO mismatch: {'; '.join(mismatched_sites)}",
        )
    
    # Build work_site_po_map from validated data
    work_site_po_map = {ws.id: ws.purchase_order_id for ws in work_sites}
    
    # Fetch all work assignments for these sites that have WCC status (ready or already submitted)
    # This allows both creation of new WCC and updates to existing WCC
    work_assignments = (
        attendance_db.query(AssignWork)
        .filter(
            AssignWork.work_site_id.in_(work_site_ids),
            AssignWork.wcc_status >= WCCStatus.READY_FOR_SUBMISSION  # READY or higher (SUBMITTED, ACCEPTED, etc.)
        )
        .all()
    )
    
    if not work_assignments:
        return ErrorResponse(
            code=400,
            message="No work assignments found for WCC operations on the provided work sites",
        )
    
    # Fetch work done submissions to verify and get work_done amounts
    # Only include assignments that have SUBMITTED work done
    assignment_ids = [wa.id for wa in work_assignments]
    work_done_submissions = (
        attendance_db.query(WorkDoneSubmission)
        .filter(
            WorkDoneSubmission.work_assignment_id.in_(assignment_ids),
            WorkDoneSubmission.status == WorkDoneStatus.SUBMITTED,
        )
        .all()
    )
    
    if not work_done_submissions:
        return ErrorResponse(
            code=400,
            message="No submitted work done found for these work sites. Work must be submitted before WCC.",
        )
    
    work_done_map = {wds.work_assignment_id: wds for wds in work_done_submissions}
    
    # Filter work assignments to only those with submitted work done
    work_assignments_with_work_done = [
        wa for wa in work_assignments 
        if wa.id in work_done_map
    ]
    
    if not work_assignments_with_work_done:
        return ErrorResponse(
            code=400,
            message="Work assignments found but no submitted work done for them.",
        )
    
    work_assignments = work_assignments_with_work_done
    
    # Group assignments by work_site_id
    work_site_assignments_map = {}
    for wa in work_assignments:
        if wa.work_site_id not in work_site_assignments_map:
            work_site_assignments_map[wa.work_site_id] = []
        work_site_assignments_map[wa.work_site_id].append(wa)
    
    # Generate a unique bundle ID for this WCC submission batch
    # All WCC submissions created in this API call will share this bundle_id
    wcc_bundle_id = generate_random_digit_id(employees_db)
    
    # Create WCC submissions for each assignment
    response_items = []
    work_site_wcc_map = {}  # Track first WCC ID per work site for response
    
    for work_site_id, assignments in work_site_assignments_map.items():
        target_status = work_site_status_map[work_site_id]
        optional_fields = work_site_optional_fields_map[work_site_id]
        requested_bundle_id = work_site_bundle_id_map.get(work_site_id)
        
        # Parse date fields if provided (format: YYYY-MM-DD)
        wcc_sign_completion_dt = None
        if optional_fields['wcc_sign_completion_dt']:
            try:
                wcc_sign_completion_dt = datetime.strptime(optional_fields['wcc_sign_completion_dt'], '%Y-%m-%d').date()
            except (ValueError, AttributeError):
                pass
        
        wcc_recieve_date = None
        if optional_fields['wcc_recieve_date']:
            try:
                wcc_recieve_date = datetime.strptime(optional_fields['wcc_recieve_date'], '%Y-%m-%d').date()
            except (ValueError, AttributeError):
                pass
        
        for assignment in assignments:
            # Get work done amount from submission
            work_done_submission = work_done_map.get(assignment.id)
            work_done_amount = work_done_submission.amount if work_done_submission else None
            po_type_activity_id = work_done_submission.po_type_activity_id if work_done_submission else None
            
            # Check if WCC submission already exists for this assignment
            existing_wcc = None
            from_status = WCCStatus.READY_FOR_SUBMISSION  # Default for new submissions
            
            # If bundle_id is provided in request, use it to find the specific WCC submission
            if requested_bundle_id:
                existing_wcc = (
                    attendance_db.query(WCCSubmission)
                    .filter(
                        WCCSubmission.work_assignment_id == assignment.id,
                        WCCSubmission.wcc_bundle_id == requested_bundle_id
                    )
                    .first()
                )
                if existing_wcc:
                    from_status = existing_wcc.wcc_status  # Track old status for event
            # Fallback: If no bundle_id provided, check by wcc_current_id
            elif assignment.wcc_current_id:
                # Fetch existing WCC submission
                existing_wcc = (
                    attendance_db.query(WCCSubmission)
                    .filter(WCCSubmission.id == assignment.wcc_current_id)
                    .first()
                )
                if existing_wcc:
                    from_status = existing_wcc.wcc_status  # Track old status for event
            
            if existing_wcc:
                # UPDATE existing WCC submission
                existing_wcc.wcc_sign_completion_dt = wcc_sign_completion_dt or existing_wcc.wcc_sign_completion_dt
                existing_wcc.wcc_recieve_date = wcc_recieve_date or existing_wcc.wcc_recieve_date
                existing_wcc.wcc_status = target_status
                existing_wcc.wcc_no = optional_fields['wcc_no'] or existing_wcc.wcc_no
                existing_wcc.wcc_recieving_amt = optional_fields['wcc_recieving_amt'] or existing_wcc.wcc_recieving_amt
                existing_wcc.remarks = optional_fields['remarks'] or existing_wcc.remarks
                existing_wcc.updated_at = func.now()
                
                wcc_submission = existing_wcc
                wcc_id = existing_wcc.id
                action = WCCEventAction.UPDATED
            else:
                # CREATE new WCC submission
                wcc_submission = WCCSubmission(
                    id=generate_random_digit_id(employees_db),
                    wcc_bundle_id=wcc_bundle_id,
                    work_assignment_id=assignment.id,
                    work_site_id=assignment.work_site_id,
                    wcc_sign_completion_dt=wcc_sign_completion_dt,
                    work_done=work_done_amount,
                    po_type_activity_id=po_type_activity_id,
                    wcc_submit_date=func.now() if target_status >= WCCStatus.SUBMITTED else None,
                    wcc_recieve_date=wcc_recieve_date,
                    wcc_status=target_status,
                    wcc_no=optional_fields['wcc_no'],
                    wcc_recieving_amt=optional_fields['wcc_recieving_amt'],
                    remarks=optional_fields['remarks'],
                    invoice_no=None,
                    submitted_by=submitted_by,
                    submitted_role=submitted_role,
                    submitted_at=func.now(),
                    created_at=func.now(),
                    updated_at=func.now(),
                )
                
                attendance_db.add(wcc_submission)
                attendance_db.flush()  # Get the ID
                wcc_id = wcc_submission.id
                action = WCCEventAction.SUBMITTED if target_status >= WCCStatus.SUBMITTED else WCCEventAction.CREATED
            
            # Create WCC event log
            wcc_event = WCCEvent(
                id=generate_random_digit_id(employees_db),
                wcc_submission_id=wcc_id,
                action=action,
                from_status=from_status,
                to_status=target_status,
                actor_id=submitted_by,
                actor_role=submitted_role,
                comment=f"WCC {action.lower()} for work site {assignment.work_site_id} - status changed from {WCC_STATUS_LABELS.get(from_status, 'UNKNOWN')} to {WCC_STATUS_LABELS.get(target_status, 'UNKNOWN')}",
            )
            attendance_db.add(wcc_event)
            
            # Update work assignment
            assignment.wcc_status = target_status
            assignment.wcc_current_id = wcc_id
            assignment.updated_at = func.now()
            
            # Track first WCC ID for this work site for response
            if work_site_id not in work_site_wcc_map:
                work_site_wcc_map[work_site_id] = wcc_id
    
    # Build response items (one per work site)
    for work_site_id, wcc_id in work_site_wcc_map.items():
        target_status = work_site_status_map[work_site_id]
        po_id = work_site_po_map[work_site_id]
        response_items.append(
            WCCSubmitResponseItem(
                work_site_id=work_site_id,
                po_id=po_id,
                status=target_status
            )
        )
    
    attendance_db.commit()
    
    # Use the first status for the message (they might all be the same in typical usage)
    first_status = list(work_site_status_map.values())[0] if work_site_status_map else WCCStatus.SUBMITTED
    status_label = WCC_STATUS_LABELS.get(first_status, "UNKNOWN")
    
    return SuccessResponse(
        code=200,
        message=f"WCC status updated to {status_label} successfully",
        data=response_items,
        success=True,
    )
