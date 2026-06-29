"""Per-queue count queries for the Pending Approvals KPI.

Each helper returns an integer count of rows currently sitting in the
inbox the caller is allowed to act on, given their role and (where
relevant) PM reportee scope.

Design notes
------------
*  None of the existing approval workflows persist an explicit
   ``next_approver_id``. The "next step" is always derived from the
   *latest* row of the corresponding approval-history table, mirroring
   the gate logic in the action endpoints (so the inbox count and the
   approve button can never disagree).
*  PM scoping for attendance / claims / WD goes through the employees
   DB (``EmployeeJobDetail.reporting_manager``). All other DB hops are
   single-database to keep these counters cheap.
"""

from __future__ import annotations

from typing import List, NamedTuple, Optional

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.crud.vendors.bills.constants import VendorBillStatus
from app.crud.wcc.constants import WCCStatus
from app.crud.work_done.constants import WorkDoneStatus
from app.crud.dashboard.pending_wcc_ageing.queries import (
    fetch_pending_assignments,
)
from app.models.model import (
    AssignWork,
    Attendance,
    AttendanceApproval,
    ClaimApproval,
    ClaimExpense,
    Claims,
    EmployeeJobDetail,
    EmployeeRole,
    POApproval,
    PurchaseOrder,
    Role,
    VendorBill,
    VendorWorkAssignment,
    WCCSubmission,
    WorkDoneSubmission,
)
from app.schemas.attendance import AttendanceStatus


# Roles permitted to approve at each module. Mirrors the gate checks in
# the underlying action endpoints — kept here so the tile can never
# show a non-zero count for a role that would be rejected on click.
_ATTENDANCE_APPROVER_ROLES = {"pm", "ops", "hr", "admin"}
_CLAIM_APPROVER_ROLES = {"pm", "ops", "finance", "admin"}
_VENDOR_APPROVER_ROLES = {"pm", "ops", "finance", "admin"}
_WD_APPROVER_ROLES = {"pm", "ops", "admin", "hr"}

# Attendance step ordering used to map (latest_step -> next_step).
_ATTENDANCE_NEXT_STEP = {
    None: "PM",   # nothing approved yet -> PM acts first
    "PM": "OPS",  # PM approved -> OPS turn
    "OPS": "HR",  # OPS acted -> HR finalises
}

# Claim step ordering — same shape as attendance, different ladder.
_CLAIM_NEXT_STEP = {
    None: "PM",
    "PM": "OPS",
    "OPS": "FINANCE",
}


# ---------------------------------------------------------------------------
# Cross-DB helper
# ---------------------------------------------------------------------------


def _pm_reportee_ids(employees_db: Session, pm_employee_id: int) -> List[int]:
    """Return the employee_ids that report to ``pm_employee_id``.

    Used to scope PM inboxes; an empty list means the PM has no reports
    and therefore nothing to approve.
    """
    rows = (
        employees_db.query(EmployeeJobDetail.employee_id)
        .filter(EmployeeJobDetail.reporting_manager == pm_employee_id)
        .all()
    )
    return [r.employee_id for r in rows]


# ---------------------------------------------------------------------------
# Attendance queue
# ---------------------------------------------------------------------------


def _pending_attendance_query(
    attendance_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
):
    """Return the ORM query for *this user's* attendance inbox.

    Returns ``None`` when the role has no attendance inbox or PM has
    no reportees — both cases trivially yield zero rows.
    """
    if user_role not in _ATTENDANCE_APPROVER_ROLES:
        return None

    # Per-attendance latest approval step. Two-query subquery pattern
    # (max(approved_at) then join back) avoids window functions and
    # keeps the plan portable.
    latest_at_subq = (
        attendance_db.query(
            AttendanceApproval.attendance_id.label("attendance_id"),
            func.max(AttendanceApproval.approved_at).label("max_at"),
        )
        .group_by(AttendanceApproval.attendance_id)
        .subquery()
    )
    latest_step_subq = (
        attendance_db.query(
            AttendanceApproval.attendance_id.label("attendance_id"),
            AttendanceApproval.step.label("latest_step"),
        )
        .join(
            latest_at_subq,
            and_(
                AttendanceApproval.attendance_id == latest_at_subq.c.attendance_id,
                AttendanceApproval.approved_at == latest_at_subq.c.max_at,
            ),
        )
        .subquery()
    )

    # Map this user's role to the step they're expected to handle next.
    # Admin acts as a super-approver — see everything not yet past HR.
    role_to_step = {"pm": "PM", "ops": "OPS", "hr": "HR"}
    target_step: Optional[str] = role_to_step.get(user_role)

    q = attendance_db.query(Attendance).outerjoin(
        latest_step_subq,
        latest_step_subq.c.attendance_id == Attendance.id,
    )

    # ABSENT_NA rows are system-generated placeholders, not real
    # submissions awaiting approval — exclude them from every inbox.
    q = q.filter(Attendance.status != int(AttendanceStatus.ABSENT_NA))

    if user_role == "admin":
        # Admin is a super-approver: any record whose latest step is the
        # final HR sign-off OR an ADMIN override is already decided and
        # must not reappear in the inbox.
        q = q.filter(
            ~func.coalesce(latest_step_subq.c.latest_step, "").in_(("HR", "ADMIN"))
        )
    elif target_step == "PM":
        reportee_ids = _pm_reportee_ids(employees_db, user_employee_id)
        if not reportee_ids:
            return None
        q = q.filter(
            latest_step_subq.c.latest_step.is_(None),
            Attendance.employee_id.in_(reportee_ids),
        )
    elif target_step == "OPS":
        q = q.filter(latest_step_subq.c.latest_step == "PM")
    elif target_step == "HR":
        q = q.filter(latest_step_subq.c.latest_step == "OPS")
    else:
        return None

    return q


def count_pending_attendance(
    attendance_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
) -> int:
    """Count attendance rows awaiting *this user's* approval step."""
    q = _pending_attendance_query(
        attendance_db, employees_db, user_role, user_employee_id
    )
    if q is None:
        return 0
    return int(q.with_entities(func.count(Attendance.id)).scalar() or 0)


def list_pending_attendance(
    attendance_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
) -> List["PendingAttendanceRow"]:
    """List attendance rows for the drill-down view."""
    q = _pending_attendance_query(
        attendance_db, employees_db, user_role, user_employee_id
    )
    if q is None:
        return []
    rows = q.with_entities(
        Attendance.id,
        Attendance.employee_id,
        Attendance.checkin_time,
        Attendance.checkout_time,
        Attendance.status,
        Attendance.created_at,
    ).all()
    return [
        PendingAttendanceRow(
            attendance_id=r.id,
            employee_id=r.employee_id,
            checkin_time=r.checkin_time,
            checkout_time=r.checkout_time,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Reimbursement queue
# ---------------------------------------------------------------------------


def _pending_reimbursement_query(
    reimbursement_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
):
    """Return the ORM query for *this user's* claim inbox.

    Step ladder mirrors :mod:`app.crud.claims.claim_approvals`:
    none -> PM -> OPS -> FINANCE. Admin sees every claim not yet
    through FINANCE.
    """
    if user_role not in _CLAIM_APPROVER_ROLES:
        return None

    latest_at_subq = (
        reimbursement_db.query(
            ClaimApproval.claim_id.label("claim_id"),
            func.max(ClaimApproval.approved_at).label("max_at"),
        )
        .group_by(ClaimApproval.claim_id)
        .subquery()
    )
    latest_step_subq = (
        reimbursement_db.query(
            ClaimApproval.claim_id.label("claim_id"),
            ClaimApproval.step.label("latest_step"),
            ClaimApproval.status.label("latest_status"),
        )
        .join(
            latest_at_subq,
            and_(
                ClaimApproval.claim_id == latest_at_subq.c.claim_id,
                ClaimApproval.approved_at == latest_at_subq.c.max_at,
            ),
        )
        .subquery()
    )

    q = reimbursement_db.query(Claims).outerjoin(
        latest_step_subq, latest_step_subq.c.claim_id == Claims.id
    )

    role_to_step = {"pm": "PM", "ops": "OPS", "finance": "FINANCE"}
    target_step = role_to_step.get(user_role)

    if user_role == "admin":
        q = q.filter(
            func.coalesce(latest_step_subq.c.latest_step, "") != "FINANCE"
        )
    elif target_step == "PM":
        reportee_ids = _pm_reportee_ids(employees_db, user_employee_id)
        if not reportee_ids:
            return None
        q = q.filter(
            latest_step_subq.c.latest_step.is_(None),
            Claims.employee_id.in_(reportee_ids),
        )
    elif target_step == "OPS":
        q = q.filter(
            latest_step_subq.c.latest_step == "PM",
            latest_step_subq.c.latest_status == 1,
        )
    elif target_step == "FINANCE":
        q = q.filter(
            latest_step_subq.c.latest_step == "OPS",
            latest_step_subq.c.latest_status == 1,
        )
    else:
        return None

    return q


def count_pending_reimbursement(
    reimbursement_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
) -> int:
    """Count claims awaiting *this user's* approval step."""
    q = _pending_reimbursement_query(
        reimbursement_db, employees_db, user_role, user_employee_id
    )
    if q is None:
        return 0
    return int(q.with_entities(func.count(Claims.id)).scalar() or 0)


def list_pending_reimbursement(
    reimbursement_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
) -> List["PendingClaimRow"]:
    """List claims for the drill-down view, with per-claim total amount.

    Amount is the SUM of ``ClaimExpense.amount_of_expense`` joined on
    ``claim_id`` — the same expense breakdown the approve flow uses.
    """
    q = _pending_reimbursement_query(
        reimbursement_db, employees_db, user_role, user_employee_id
    )
    if q is None:
        return []

    # Pull claim ids first, then aggregate amount via a single grouped
    # subquery — keeps the query plan simple and avoids N+1.
    claim_ids = [r.id for r in q.with_entities(Claims.id).all()]
    if not claim_ids:
        return []

    amount_rows = (
        reimbursement_db.query(
            ClaimExpense.claim_id,
            func.coalesce(func.sum(ClaimExpense.amount_of_expense), 0).label("amount"),
        )
        .filter(ClaimExpense.claim_id.in_(claim_ids))
        .group_by(ClaimExpense.claim_id)
        .all()
    )
    amount_by_claim = {r.claim_id: float(r.amount or 0) for r in amount_rows}

    claim_rows = (
        reimbursement_db.query(
            Claims.id,
            Claims.claim_unique_id,
            Claims.employee_id,
            Claims.created_at,
        )
        .filter(Claims.id.in_(claim_ids))
        .all()
    )
    return [
        PendingClaimRow(
            claim_id=r.id,
            claim_unique_id=r.claim_unique_id,
            employee_id=r.employee_id,
            amount=amount_by_claim.get(r.id, 0.0),
            created_at=r.created_at,
        )
        for r in claim_rows
    ]


# ---------------------------------------------------------------------------
# Vendor queue
# ---------------------------------------------------------------------------


def _pending_vendor_query(
    attendance_db: Session,
    user_role: str,
    user_employee_id: int,
):
    """Return the ORM query for the vendor work-assignment inbox.

    Two stages share the inbox today (per
    :mod:`app.crud.vendors.work_operations.helpers`):
      * L1_REVIEW   — awaiting first-level approval
      * L1_APPROVED — awaiting L2 acceptance
    """
    if user_role not in _VENDOR_APPROVER_ROLES:
        return None

    pending_statuses = (
        VendorWorkStatus.L1_REVIEW,
        VendorWorkStatus.L1_APPROVED,
    )
    q = attendance_db.query(VendorWorkAssignment).filter(
        VendorWorkAssignment.status.in_(pending_statuses)
    )
    if user_role == "pm":
        # PM scoping matches get_vendor_work_assignments: only the
        # PM's own assignments are visible.
        q = q.filter(VendorWorkAssignment.assigned_by == user_employee_id)
    return q


def count_pending_vendor(
    attendance_db: Session,
    user_role: str,
    user_employee_id: int,
) -> int:
    """Count vendor work-assignments awaiting approval."""
    q = _pending_vendor_query(attendance_db, user_role, user_employee_id)
    if q is None:
        return 0
    return int(q.with_entities(func.count(VendorWorkAssignment.id)).scalar() or 0)


def list_pending_vendor(
    attendance_db: Session,
    user_role: str,
    user_employee_id: int,
) -> List["PendingVendorRow"]:
    """List vendor work-assignments for the drill-down view."""
    q = _pending_vendor_query(attendance_db, user_role, user_employee_id)
    if q is None:
        return []
    rows = q.with_entities(
        VendorWorkAssignment.id,
        VendorWorkAssignment.vendor_id,
        VendorWorkAssignment.work_site_id,
        VendorWorkAssignment.started_at,
        VendorWorkAssignment.completed_at,
    ).all()
    return [
        PendingVendorRow(
            assignment_id=r.id,
            vendor_id=r.vendor_id,
            work_site_id=r.work_site_id,
            started_at=r.started_at,
            completed_at=r.completed_at,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Work-Done queue
# ---------------------------------------------------------------------------

# WD inbox: IN_DRAFT submissions awaiting PM/OPS to lock them.
# In this module's lifecycle the LOCK action *is* the approval — see
# /work_done/submission/lock (gated by "Work Done":"approve"). Once
# locked the row flips to SUBMITTED, so SUBMITTED is "already
# approved" and must not appear in the inbox. NOT_ADDED (0) hasn't
# entered the submission flow; REVERTED (3) is admin-only and out of
# band. Codes mirror WorkDoneStatus in app.crud.work_done.constants.
_WD_PENDING_STATUSES = (WorkDoneStatus.IN_DRAFT,)


def _pending_wd_query(
    attendance_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
):
    """Return the ORM query for the WD inbox.

    Joins ``WorkDoneSubmission`` to its parent ``AssignWork`` so PM
    scoping (by employee reportee) and the site lookup share one row.
    """
    if user_role not in _WD_APPROVER_ROLES:
        return None

    q = (
        attendance_db.query(WorkDoneSubmission, AssignWork)
        .join(AssignWork, AssignWork.id == WorkDoneSubmission.work_assignment_id)
        .filter(WorkDoneSubmission.status.in_(_WD_PENDING_STATUSES))
    )

    if user_role == "pm":
        reportee_ids = _pm_reportee_ids(employees_db, user_employee_id)
        if not reportee_ids:
            return None
        q = q.filter(AssignWork.employee_id.in_(reportee_ids))

    return q


def count_pending_wd(
    attendance_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
) -> int:
    """Count Work-Done submissions awaiting PM/OPS lock.

    Counts ``WorkDoneSubmission`` rows in ``IN_DRAFT`` — the only
    state where an approver action (lock) is required.
    """
    q = _pending_wd_query(attendance_db, employees_db, user_role, user_employee_id)
    if q is None:
        return 0
    return int(q.with_entities(func.count(WorkDoneSubmission.id)).scalar() or 0)


def list_pending_wd(
    attendance_db: Session,
    employees_db: Session,
    user_role: str,
    user_employee_id: int,
) -> List["PendingWdRow"]:
    """List WD submissions for the drill-down view."""
    q = _pending_wd_query(attendance_db, employees_db, user_role, user_employee_id)
    if q is None:
        return []
    rows = q.with_entities(
        WorkDoneSubmission.id,
        WorkDoneSubmission.status,
        WorkDoneSubmission.amount,
        WorkDoneSubmission.submitted_at,
        WorkDoneSubmission.work_site_id,
        AssignWork.employee_id,
    ).all()
    return [
        PendingWdRow(
            submission_id=r.id,
            status=r.status,
            amount=float(r.amount) if r.amount is not None else None,
            submitted_at=r.submitted_at,
            work_site_id=r.work_site_id,
            employee_id=r.employee_id,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Row containers
# ---------------------------------------------------------------------------


class PendingAttendanceRow(NamedTuple):
    attendance_id: int
    employee_id: int
    checkin_time: Optional[object]
    checkout_time: Optional[object]
    status: Optional[int]
    created_at: Optional[object]


class PendingClaimRow(NamedTuple):
    claim_id: int
    claim_unique_id: Optional[str]
    employee_id: int
    amount: float
    created_at: Optional[object]


class PendingVendorRow(NamedTuple):
    assignment_id: int
    vendor_id: int
    work_site_id: int
    started_at: Optional[object]
    completed_at: Optional[object]


class PendingWdRow(NamedTuple):
    submission_id: int
    status: int
    amount: Optional[float]
    submitted_at: Optional[object]
    work_site_id: int
    employee_id: int


class PendingPoRow(NamedTuple):
    po_id: int
    po_number: Optional[str]
    project_id: Optional[int]
    client_id: Optional[int]
    po_date: Optional[object]
    created_by: Optional[int]
    created_at: Optional[object]
    latest_status: Optional[int]


class PendingVendorBillRow(NamedTuple):
    bill_id: int
    bill_number: Optional[str]
    vendor_id: int
    bill_type: Optional[str]
    bill_date: Optional[object]
    billed_amount: Optional[float]
    balance: Optional[float]
    status: Optional[int]
    created_at: Optional[object]


class PendingWccRow(NamedTuple):
    work_site_id: int
    pending_count: int
    wcc_bundle_ids: List[int]
    pending_at: Optional[object]


# ---------------------------------------------------------------------------
# PO queue (created-by-PM, awaiting first APPROVED record)
# ---------------------------------------------------------------------------


_PO_APPROVER_ROLES = {"finance", "admin"}
_VENDOR_BILL_VIEWER_ROLES = {"finance", "admin"}
_WCC_VIEWER_ROLES = {"finance", "admin"}

# POApproval.status: 0=PENDING, 1=APPROVED, 2=REJECTED.
_PO_STATUS_APPROVED = 1


def _pm_employee_ids(roles_db: Session) -> List[int]:
    """Return employee_ids that currently hold an active PM role.

    Role-name match is case-insensitive; used to scope the PO queue to
    "POs created by a PM" without leaking creator-name into the query.
    """
    rows = (
        roles_db.query(EmployeeRole.employee_id)
        .join(Role, EmployeeRole.role_id == Role.id)
        .filter(
            func.lower(Role.role_name) == "pm",
            EmployeeRole.is_active == 1,
            Role.is_active == 1,
        )
        .all()
    )
    return list({r.employee_id for r in rows if r.employee_id is not None})


def list_pending_pos(
    projects_db: Session,
    roles_db: Session,
    user_role: str,
) -> List[PendingPoRow]:
    """List active POs created by PMs that have no APPROVED record yet.

    "Pending" = the latest `po_approvals` row is *not* APPROVED, or no
    approval rows exist at all. Mirrors the gate in
    :mod:`app.crud.po.approvals` (finance / admin only).
    """
    if user_role not in _PO_APPROVER_ROLES:
        return []

    pm_ids = _pm_employee_ids(roles_db)
    if not pm_ids:
        return []

    # Latest po_approval per po (max(approved_at) join-back pattern,
    # same shape as the attendance/claim subqueries above).
    latest_at = (
        projects_db.query(
            POApproval.po_id.label("po_id"),
            func.max(POApproval.approved_at).label("max_at"),
        )
        .group_by(POApproval.po_id)
        .subquery()
    )
    latest_status_subq = (
        projects_db.query(
            POApproval.po_id.label("po_id"),
            POApproval.status.label("latest_status"),
        )
        .join(
            latest_at,
            and_(
                POApproval.po_id == latest_at.c.po_id,
                POApproval.approved_at == latest_at.c.max_at,
            ),
        )
        .subquery()
    )

    rows = (
        projects_db.query(
            PurchaseOrder.id.label("po_id"),
            PurchaseOrder.po_number,
            PurchaseOrder.project_id,
            PurchaseOrder.client_id,
            PurchaseOrder.po_date,
            PurchaseOrder.created_by,
            PurchaseOrder.created_at,
            latest_status_subq.c.latest_status,
        )
        .outerjoin(
            latest_status_subq,
            latest_status_subq.c.po_id == PurchaseOrder.id,
        )
        .filter(
            PurchaseOrder.is_active == 1,
            PurchaseOrder.created_by.in_(pm_ids),
            # Pending = no APPROVED record yet. NULL (no approvals) is
            # included; latest=APPROVED is excluded.
            func.coalesce(latest_status_subq.c.latest_status, 0)
            != _PO_STATUS_APPROVED,
        )
        .all()
    )
    return [
        PendingPoRow(
            po_id=r.po_id,
            po_number=r.po_number,
            project_id=r.project_id,
            client_id=r.client_id,
            po_date=r.po_date,
            created_by=r.created_by,
            created_at=r.created_at,
            latest_status=r.latest_status,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Vendor-bill queue (service + transport, unpaid or partially-paid)
# ---------------------------------------------------------------------------


def list_pending_vendor_bills(
    reimbursement_db: Session,
    user_role: str,
    bill_type: str,
) -> List[PendingVendorBillRow]:
    """List active vendor bills of the requested ``bill_type`` still owing.

    "Pending" = ``status IN (UNPAID, PARTIALLY_PAID)`` AND ``is_active = 1``.
    Voided bills are soft-deleted (is_active=0) and filtered out by the
    base predicate. Finance / admin only.
    """
    if user_role not in _VENDOR_BILL_VIEWER_ROLES:
        return []

    rows = (
        reimbursement_db.query(
            VendorBill.id.label("bill_id"),
            VendorBill.bill_number,
            VendorBill.vendor_id,
            VendorBill.bill_type,
            VendorBill.bill_date,
            VendorBill.billed_amount,
            VendorBill.balance,
            VendorBill.status,
            VendorBill.created_at,
        )
        .filter(
            VendorBill.is_active == 1,
            VendorBill.bill_type == bill_type,
            VendorBill.status.in_(
                (VendorBillStatus.UNPAID, VendorBillStatus.PARTIALLY_PAID)
            ),
        )
        .order_by(VendorBill.bill_date.desc().nullslast())
        .all()
    )
    return [
        PendingVendorBillRow(
            bill_id=r.bill_id,
            bill_number=r.bill_number,
            vendor_id=r.vendor_id,
            bill_type=r.bill_type,
            bill_date=r.bill_date,
            billed_amount=r.billed_amount,
            balance=r.balance,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Pending-WCC queue (READY_FOR_SUBMISSION, PM scoped to assigned_by)
# ---------------------------------------------------------------------------


def list_pending_wcc(
    attendance_db: Session,
    user_role: str,
    user_employee_id: int,
) -> List[PendingWccRow]:
    """List work-sites that have at least one assignment whose WCC is
    ready for submission.

    Aggregates per ``work_site_id`` rather than per assignment so the
    queue mirrors how WCCs are actually submitted (one bundle per site).
    Bundle IDs are pulled from any existing ``WCCSubmission`` rows
    pointed to by ``AssignWork.wcc_current_id`` for the site. Visible to
    finance / admin only.
    """
    if user_role not in _WCC_VIEWER_ROLES:
        return []

    base = fetch_pending_assignments(attendance_db)
    if not base:
        return []

    pending_at_by_id = {b.work_assignment_id: b.pending_at for b in base}
    ids = list(pending_at_by_id.keys())

    rows = (
        attendance_db.query(
            AssignWork.id.label("work_assignment_id"),
            AssignWork.work_site_id,
            AssignWork.wcc_current_id,
        )
        .filter(
            AssignWork.id.in_(ids),
            AssignWork.wcc_status == WCCStatus.READY_FOR_SUBMISSION,
        )
        .all()
    )
    if not rows:
        return []

    submission_ids = {r.wcc_current_id for r in rows if r.wcc_current_id is not None}
    bundle_by_submission: dict = {}
    if submission_ids:
        sub_rows = (
            attendance_db.query(
                WCCSubmission.id, WCCSubmission.wcc_bundle_id
            )
            .filter(WCCSubmission.id.in_(submission_ids))
            .all()
        )
        bundle_by_submission = {s.id: s.wcc_bundle_id for s in sub_rows}

    # Aggregate per work_site_id
    per_site: dict = {}
    for r in rows:
        bucket = per_site.setdefault(
            r.work_site_id,
            {"count": 0, "bundles": set(), "pending_at": None},
        )
        bucket["count"] += 1
        bundle_id = bundle_by_submission.get(r.wcc_current_id)
        if bundle_id is not None:
            bucket["bundles"].add(bundle_id)
        pa = pending_at_by_id.get(r.work_assignment_id)
        if pa is not None and (
            bucket["pending_at"] is None or pa < bucket["pending_at"]
        ):
            bucket["pending_at"] = pa

    return [
        PendingWccRow(
            work_site_id=site_id,
            pending_count=info["count"],
            wcc_bundle_ids=sorted(info["bundles"]),
            pending_at=info["pending_at"],
        )
        for site_id, info in per_site.items()
    ]
