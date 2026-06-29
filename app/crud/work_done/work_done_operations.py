from datetime import datetime, time, timezone
from typing import List, Optional

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.crud.work.helpers import STATUSES as WORK_STATUSES
from app.crud.wcc.constants import WCCStatus
from app.crud.work_done.constants import EventAction, WorkDoneStatus
from app.database.sqlalchemy_models import attendance_engine
from app.models.model import (
    AssignWork,
    POType,
    POTypeActivity,
    WorkDoneSubmission,
    WorkDoneSubmissionEvent,
    WorkSite,
    WorkSiteActivity,
)
from app.schemas.work_done import (
    WorkDoneSubmissionLockRequest,
    WorkDoneSubmissionLockResponseData,
    WorkDoneSubmissionMoveRequest,
    WorkDoneSubmissionMoveResponseData,
    WorkDoneSubmissionRevertRequest,
    WorkDoneSubmissionRevertResponseData,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def move_to_draft(
    db: Session,
    employees_db: Session,
    projects_db: Session,
    request: WorkDoneSubmissionMoveRequest,
    current_user: dict,
):
    """
    Move work assignments to work-done draft status.
    
    Args:
        db: Database session (attendance)
        employees_db: Employees database session
        projects_db: Projects database session
        request: WorkDoneSubmissionMoveRequest with list of work assignments
        current_user: Current user data dict with employee_id and role
    
    Returns:
        SuccessResponse or ErrorResponse
    """
    
    submitted_by = current_user["employee_id"]
    submitted_role = current_user.get("role", "").upper()
    
    work_assignment_ids = [item.work_assignment_id for item in request.root]
    
    # Fetch all work assignments
    work_assignments = (
        db.query(AssignWork)
        .filter(AssignWork.id.in_(work_assignment_ids))
        .all()
    )
    
    if not work_assignments:
        return ErrorResponse(
            code=404,
            message="No valid work assignments found",
        )
    
    if len(work_assignments) != len(work_assignment_ids):
        found_ids = {wa.id for wa in work_assignments}
        missing_ids = set(work_assignment_ids) - found_ids
        return ErrorResponse(
            code=404,
            message=f"Work assignments not found: {', '.join(map(str, missing_ids))}",
        )
    
    # Validate: all assignments must belong to the same work_site
    work_site_ids = {wa.work_site_id for wa in work_assignments}
    if len(work_site_ids) > 1:
        return ErrorResponse(
            code=400,
            message="All work assignments must belong to the same work site",
        )
    
    # Extract the single work_site_id (we've already validated there's only one)
    work_site_id = work_site_ids.pop()
    
    # Validate: assignments must be in completed status
    incomplete_assignments = []
    for wa in work_assignments:
        if wa.status != WORK_STATUSES["COMPLETED"]:
            incomplete_assignments.append(wa.id)
    
    if incomplete_assignments:
        return ErrorResponse(
            code=400,
            message="Cannot submit incomplete work. All work assignments must be completed before moving to submission.",
        )
    
    # Optimize N+1: Batch fetch all existing submissions.
    # Use SELECT ... FOR UPDATE to serialize concurrent /mv calls for the same
    # work_assignment, preventing duplicate IN_DRAFT rows from a race.
    existing_submissions = (
        db.query(WorkDoneSubmission)
        .filter(
            and_(
                WorkDoneSubmission.work_assignment_id.in_(work_assignment_ids),
                WorkDoneSubmission.status == WorkDoneStatus.IN_DRAFT,
            )
        )
        .with_for_update()
        .all()
    )
    # Group all drafts per work_assignment_id; if duplicates already exist in
    # the DB (from a previous race), keep the most recent and revert the rest
    # so the assignment ends up pointing at exactly one draft.
    existing_submissions_by_wa: dict = {}
    for sub in existing_submissions:
        existing_submissions_by_wa.setdefault(sub.work_assignment_id, []).append(sub)
    existing_submission_map = {}
    for wa_id, subs in existing_submissions_by_wa.items():
        subs.sort(key=lambda s: s.id, reverse=True)
        keep = subs[0]
        existing_submission_map[wa_id] = keep
        # Heal any pre-existing duplicate drafts by marking them REVERTED.
        for dup in subs[1:]:
            dup.status = WorkDoneStatus.REVERTED
            dup.updated_at = func.now()
            db.add(WorkDoneSubmissionEvent(
                id=generate_random_digit_id(employees_db),
                submission_id=dup.id,
                action=EventAction.REVERTED,
                from_status=WorkDoneStatus.IN_DRAFT,
                to_status=WorkDoneStatus.REVERTED,
                actor_id=submitted_by,
                actor_role=submitted_role,
                comment="Auto-reverted duplicate draft on /mv self-heal",
            ))
    
    # Optimize N+1: Batch fetch all WorkSiteActivities
    work_ids = [wa.work_id for wa in work_assignments]
    work_site_activities = (
        db.query(WorkSiteActivity)
        .filter(WorkSiteActivity.id.in_(work_ids))
        .all()
    )
    work_site_activity_map = {wsa.id: wsa for wsa in work_site_activities}
    
    # Optimize N+1: Batch fetch WorkSite (should be single site per request)
    work_site = (
        db.query(WorkSite)
        .filter(WorkSite.id == work_site_id)
        .first()
    )
    
    if not work_site:
        return ErrorResponse(
            code=404,
            message="Work site not found",
        )
    
    # Optimize N+1: Batch fetch POTypes from projects DB
    # Collect unique type_ids from work_site_activities
    type_ids = list({wsa.type_id for wsa in work_site_activities})
    po_types = (
        projects_db.query(POType)
        .filter(
            and_(
                POType.purchase_order_id == work_site.purchase_order_id,
                POType.type_id.in_(type_ids),
            )
        )
        .all()
    )
    # Map by (purchase_order_id, type_id) -> POType
    po_type_map = {(pt.purchase_order_id, pt.type_id): pt for pt in po_types}
    
    # Optimize N+1: Batch fetch POTypeActivities from projects DB
    # Collect unique activity_ids and po_type_ids
    activity_ids = list({wsa.activity_id for wsa in work_site_activities})
    po_type_ids = [pt.id for pt in po_types]
    
    po_type_activities = []
    if po_type_ids:  # Only query if we have po_types
        po_type_activities = (
            projects_db.query(POTypeActivity)
            .filter(
                and_(
                    POTypeActivity.po_type_id.in_(po_type_ids),
                    POTypeActivity.activity_id.in_(activity_ids),
                )
            )
            .all()
        )
    # Map by (po_type_id, activity_id) -> POTypeActivity
    po_type_activity_map = {(pta.po_type_id, pta.activity_id): pta for pta in po_type_activities}
    
    # Process each work assignment with O(1) lookups
    for work_assignment in work_assignments:
        # If a draft submission already exists for this assignment, just make sure
        # the assignment row is in sync (self-heal) and skip creating a duplicate.
        existing_submission = existing_submission_map.get(work_assignment.id)
        if existing_submission is not None:
            if (
                work_assignment.wd_status != WorkDoneStatus.IN_DRAFT
                or work_assignment.wd_current_submission_id != existing_submission.id
            ):
                work_assignment.wd_status = WorkDoneStatus.IN_DRAFT
                work_assignment.wd_current_submission_id = existing_submission.id
                work_assignment.updated_at = func.now()
            continue
        
        # Initialize amount and po_type_activity_id
        amount = None
        po_type_activity_id = None
        
        # Lookup work_site_activity
        work_site_activity = work_site_activity_map.get(work_assignment.work_id)
        
        if work_site_activity:
            # Lookup POType
            po_type = po_type_map.get((work_site.purchase_order_id, work_site_activity.type_id))
            
            if po_type:
                # Lookup POTypeActivity
                po_type_activity = po_type_activity_map.get((po_type.id, work_site_activity.activity_id))
                
                if po_type_activity:
                    # Capture the rate snapshot at draft creation time
                    amount = po_type_activity.amount
                    po_type_activity_id = po_type_activity.id
        
        # Create new work done submission in DRAFT status
        new_submission = WorkDoneSubmission(
            id=generate_random_digit_id(employees_db),
            work_assignment_id=work_assignment.id,
            work_site_id=work_assignment.work_site_id,
            submitted_by=submitted_by,
            submitted_role=submitted_role,
            status=WorkDoneStatus.IN_DRAFT,
            amount=amount,
            po_type_activity_id=po_type_activity_id,
            remarks=None,
            submitted_at=None,
            decided_at=None,
            decided_by=None
        )
        
        db.add(new_submission)
        db.flush()  # Get the ID
        
        # Update work_assignment wd_status
        work_assignment.wd_status = WorkDoneStatus.IN_DRAFT
        work_assignment.wd_current_submission_id = new_submission.id
        work_assignment.updated_at = func.now()
        
        # Create event log
        event = WorkDoneSubmissionEvent(
            id=generate_random_digit_id(employees_db),
            submission_id=new_submission.id,
            action=EventAction.CREATED,
            from_status=WorkDoneStatus.NOT_ADDED,
            to_status=WorkDoneStatus.IN_DRAFT,
            actor_id=submitted_by,
            actor_role=submitted_role,
            comment="Moved to draft for work done submission"
        )
        
        db.add(event)
    
    db.commit()
    
    return SuccessResponse(
        code=200,
        message="Work assignments submitted successfully",
        data=WorkDoneSubmissionMoveResponseData(work_site_id=work_site_id),
    )


def revert_from_draft(
    db: Session,
    employees_db: Session,
    request: WorkDoneSubmissionRevertRequest,
    current_user: dict,
):
    """
    Revert work assignments from draft status back to not added.
    
    Args:
        db: Database session
        employees_db: Employees database session
        request: WorkDoneSubmissionRevertRequest with work_site and assignment IDs
        current_user: Current user data dict with employee_id and role
    
    Returns:
        SuccessResponse or ErrorResponse
    """
    
    actor_id = current_user["employee_id"]
    actor_role = current_user.get("role", "").upper()
    
    # Extract work_site_id and work_assignment_ids from request
    work_site_id = request.work_site_id
    work_assignment_ids = [item.id for item in request.work_assignment_id]
    
    # Fetch all work assignments in one query
    work_assignments = (
        db.query(AssignWork)
        .filter(AssignWork.id.in_(work_assignment_ids))
        .all()
    )
    
    if not work_assignments:
        return ErrorResponse(
            code=404,
            message="No valid work assignments found",
        )
    
    if len(work_assignments) != len(work_assignment_ids):
        found_ids = {wa.id for wa in work_assignments}
        missing_ids = set(work_assignment_ids) - found_ids
        return ErrorResponse(
            code=404,
            message=f"Work assignments not found: {', '.join(map(str, missing_ids))}",
        )
    
    # Validate: all assignments must belong to the specified work_site
    for wa in work_assignments:
        if wa.work_site_id != work_site_id:
            return ErrorResponse(
                code=400,
                message="Work assignments must belong to the specified work site",
            )
    
    # Validate: assignments must be in draft status
    not_in_draft = []
    for wa in work_assignments:
        if wa.wd_status != WorkDoneStatus.IN_DRAFT:
            not_in_draft.append(wa.id)
    
    if not_in_draft:
        return ErrorResponse(
            code=400,
            message="Cannot revert these work assignments. Only assignments submitted for work done can be reverted.",
        )
    
    # Optimize N+1: Batch fetch ALL draft submissions for these assignments.
    # There may be more than one per work_assignment if a previous race created
    # duplicates; revert every draft so we don't leave orphans behind.
    draft_submissions = (
        db.query(WorkDoneSubmission)
        .filter(
            and_(
                WorkDoneSubmission.work_assignment_id.in_(work_assignment_ids),
                WorkDoneSubmission.status == WorkDoneStatus.IN_DRAFT,
            )
        )
        .with_for_update()
        .all()
    )
    drafts_by_assignment: dict = {}
    for sub in draft_submissions:
        drafts_by_assignment.setdefault(sub.work_assignment_id, []).append(sub)
    
    # Process each work assignment
    for work_assignment in work_assignments:
        for draft_submission in drafts_by_assignment.get(work_assignment.id, []):
            # Update submission status to REVERTED
            draft_submission.status = WorkDoneStatus.REVERTED
            draft_submission.updated_at = func.now()
            
            # Create event log for revert action
            event = WorkDoneSubmissionEvent(
                id=generate_random_digit_id(employees_db),
                submission_id=draft_submission.id,
                action=EventAction.REVERTED,
                from_status=WorkDoneStatus.IN_DRAFT,
                to_status=WorkDoneStatus.REVERTED,
                actor_id=actor_id,
                actor_role=actor_role,
                comment="Submission reverted from draft",
            )
            db.add(event)
        
        # Update work_assignment wd_status back to NOT_ADDED
        work_assignment.wd_status = WorkDoneStatus.NOT_ADDED
        work_assignment.wd_current_submission_id = None
        work_assignment.updated_at = func.now()
    
    db.commit()
    
    return SuccessResponse(
        code=200,
        message="Work submissions reverted successfully",
        data=WorkDoneSubmissionRevertResponseData(work_site_id=work_site_id),
    )


def lock_submission(
    db: Session,
    employees_db: Session,
    request: WorkDoneSubmissionLockRequest,
    current_user: dict,
):
    """
    Lock work assignments by submitting them (final submission).
    Also marks them as ready for WCC submission.
    
    This function:
    1. Updates WorkDoneSubmission.status to SUBMITTED
    2. Updates AssignWork.wd_status to SUBMITTED
    3. Updates AssignWork.wcc_status to READY_FOR_SUBMISSION
    4. Creates event logs
    
    Args:
        db: Database session (attendance)
        employees_db: Employees database session
        request: WorkDoneSubmissionLockRequest with work_site and assignment IDs
        current_user: Current user data dict with employee_id and role
    
    Returns:
        SuccessResponse or ErrorResponse
    """
    
    actor_id = current_user["employee_id"]
    actor_role = current_user.get("role", "").upper()
    
    # Collect all work_site_ids and work_assignment_ids from all items
    all_work_site_ids = []
    work_site_to_assignments = {}  # Map work_site_id -> [assignment_ids]
    all_work_assignment_ids = []
    # Map work_assignment_id -> tz-aware datetime for submitted_at / decided_at.
    # When the FE supplies `date` on the lock item we honour it; otherwise we
    # leave the slot empty and fall back to func.now() at write time. UTC
    # midnight is used so the report queries that do cast(timestamp, Date)
    # bucket the row on the supplied calendar day regardless of server tz.
    assignment_submitted_at_map: dict = {}
    
    for lock_item in request.root:
        work_site_id = lock_item.work_site_id
        assignment_ids = [item.id for item in lock_item.work_assignment_id]
        
        all_work_site_ids.append(work_site_id)
        work_site_to_assignments[work_site_id] = assignment_ids
        all_work_assignment_ids.extend(assignment_ids)

        item_dt = None
        if getattr(lock_item, "date", None) is not None:
            item_dt = datetime.combine(
                lock_item.date, time.min, tzinfo=timezone.utc
            )
        for ai in assignment_ids:
            assignment_submitted_at_map[ai] = item_dt
    
    # Fetch all work assignments in one query
    work_assignments = (
        db.query(AssignWork)
        .filter(AssignWork.id.in_(all_work_assignment_ids))
        .all()
    )
    
    if not work_assignments:
        return ErrorResponse(
            code=404,
            message="No valid work assignments found",
        )
    
    if len(work_assignments) != len(all_work_assignment_ids):
        found_ids = {wa.id for wa in work_assignments}
        missing_ids = set(all_work_assignment_ids) - found_ids
        return ErrorResponse(
            code=404,
            message=f"Work assignments not found: {', '.join(map(str, missing_ids))}",
        )
    
    # Validate: each assignment belongs to its specified work_site
    for work_site_id, assignment_ids in work_site_to_assignments.items():
        for wa in work_assignments:
            if wa.id in assignment_ids and wa.work_site_id != work_site_id:
                return ErrorResponse(
                    code=400,
                    message=f"Work assignment {wa.id} does not belong to work site {work_site_id}",
                )
    
    # Validate: assignments must be in draft status
    not_in_draft = []
    for wa in work_assignments:
        if wa.wd_status != WorkDoneStatus.IN_DRAFT:
            not_in_draft.append(wa.id)
    
    if not_in_draft:
        return ErrorResponse(
            code=400,
            message="Cannot submit work assignments. Only assignments in draft status can be submitted.",
        )
    
    # Optimize N+1: Batch fetch all draft submissions
    draft_submissions = (
        db.query(WorkDoneSubmission)
        .filter(
            and_(
                WorkDoneSubmission.work_assignment_id.in_(all_work_assignment_ids),
                WorkDoneSubmission.status == WorkDoneStatus.IN_DRAFT,
            )
        )
        .all()
    )
    draft_submission_map = {sub.work_assignment_id: sub for sub in draft_submissions}
    
    # Process each work assignment with O(1) lookups
    for work_assignment in work_assignments:
        # Lookup draft submission
        draft_submission = draft_submission_map.get(work_assignment.id)
        
        if draft_submission:
            # Use the FE-supplied date when given, else server time.
            submission_dt = assignment_submitted_at_map.get(
                work_assignment.id
            ) or func.now()
            # Update submission status to SUBMITTED
            draft_submission.status = WorkDoneStatus.SUBMITTED
            draft_submission.submitted_at = submission_dt
            draft_submission.decided_by = actor_id
            draft_submission.decided_at = submission_dt
            draft_submission.updated_at = func.now()
            
            # Create event log for submit action
            event = WorkDoneSubmissionEvent(
                id=generate_random_digit_id(employees_db),
                submission_id=draft_submission.id,
                action=EventAction.SUBMITTED,
                from_status=WorkDoneStatus.IN_DRAFT,
                to_status=WorkDoneStatus.SUBMITTED,
                actor_id=actor_id,
                actor_role=actor_role,
                comment="Work done submitted and locked",
            )
            db.add(event)
        
        # Update work_assignment: wd_status to SUBMITTED and wcc_status to READY_FOR_SUBMISSION
        work_assignment.wd_status = WorkDoneStatus.SUBMITTED
        work_assignment.wcc_status = WCCStatus.READY_FOR_SUBMISSION
        work_assignment.updated_at = func.now()
    
    db.commit()
    
    return SuccessResponse(
        code=200,
        message="Work done submitted successfully",
        data=WorkDoneSubmissionLockResponseData(work_site_id=all_work_site_ids[0] if all_work_site_ids else 0),
    )


