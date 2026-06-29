"""Orchestrator for the Pending Approvals dashboard tile.

Reads the four per-queue counts from :mod:`.queries`, packages them
into the response schema. Role/employee_id are taken from
``current_user`` (the JWT payload dict stored in
``SuccessResponse.data`` by :func:`app.utils.authentication.verify_token`).
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.crud.dashboard.pending_approvals.queries import (
    count_pending_attendance,
    count_pending_reimbursement,
    count_pending_vendor,
    count_pending_wd,
    list_pending_attendance,
    list_pending_pos,
    list_pending_reimbursement,
    list_pending_vendor,
    list_pending_vendor_bills,
    list_pending_wcc,
    list_pending_wd,
)
from app.crud.vendors.bills.constants import VendorBillStatus
from app.models.model import (
    Employee,
    Site,
    Vendor,
    WorkSite,
)
from app.schemas.attendance import AttendanceStatus
from app.utils.permissions import get_user_feature_codes
from app.schemas.dashboard import (
    AttendanceApprovalLog,
    AttendanceApprovalQueue,
    ExpenseLogItem,
    PendingApprovalsDetailsResponse,
    PendingApprovalsResponse,
    PendingQueueCount,
    PoApprovalLog,
    PoApprovalQueue,
    ReimbursementApprovalLog,
    ReimbursementApprovalQueue,
    SiteLogItem,
    StatusCodeLabel,
    VendorApprovalLog,
    VendorApprovalQueue,
    VendorBillApprovalLog,
    VendorBillApprovalQueue,
    WccApprovalLog,
    WccApprovalQueue,
    WdApprovalLog,
    WdApprovalQueue,
)

# PO approval step codes (mirrors app/crud/po/approvals.py): 0/2 = open
# for action; 1 = APPROVED. None means no one acted yet.
_PO_STATUS_LABELS = {0: "PENDING", 1: "APPROVED", 2: "REJECTED"}

# Queue key -> feature_code seeded under the ``dashboard`` parent
# feature (see alembic_roles migration ``d2b3c4e5f6a7``). Visibility
# for each queue is now driven by ``role_permissions`` rows, not by a
# hard-coded role set — add/revoke a grant in the admin UI to change
# what a role sees, no code deploy required.
_SECTION_CODE: Dict[str, str] = {
    "attendance_approval": "dashboard.pending_approvals.attendance",
    "reimbursement_approval": "dashboard.pending_approvals.reimbursement",
    "vendor_approval": "dashboard.pending_approvals.vendor",
    "wd_approval": "dashboard.pending_approvals.work_done",
    "po_approval": "dashboard.pending_approvals.po",
    "vendor_bill_approval": "dashboard.pending_approvals.vendor_bill",
    "transport_bill_approval": "dashboard.pending_approvals.transport_bill",
    "wcc_approval": "dashboard.pending_approvals.wcc",
}


def _can_see(queue_key: str, user_codes: set[str]) -> bool:
    code = _SECTION_CODE.get(queue_key)
    return bool(code and code in user_codes)


def _attendance_status_obj(code: int | None) -> StatusCodeLabel | None:
    """Wrap an Attendance.status code into the standard {code,label} pair."""
    if code is None:
        return None
    try:
        label = AttendanceStatus(code).name
    except ValueError:
        label = str(code)
    return StatusCodeLabel(code=code, label=label)


def compute_pending_approvals(
    current_user: dict,
    attendance_db: Session,
    reimbursement_db: Session,
    employees_db: Session,
    roles_db: Session,
) -> PendingApprovalsResponse:
    """Return the four approval-queue counts for ``current_user``.

    A user only sees queues they're allowed to act on; otherwise the
    count is zero. PM-scoped queues are restricted to the PM's direct
    reportees (resolved via ``EmployeeJobDetail`` in ``employees_db``).
    """
    # Defensive normalisation — every approval gate in the codebase
    # lower-cases the role string before comparing.
    user_role = str(current_user.get("role", "")).strip().lower()
    user_employee_id = current_user.get("employee_id")
    user_codes = get_user_feature_codes(roles_db, current_user)

    # No employee_id means the caller is a vendor or a malformed token
    # — no inbox applies to them.
    if not user_employee_id:
        return PendingApprovalsResponse(
            attendance_approval=PendingQueueCount(count=0, show=_can_see("attendance_approval", user_codes)),
            reimbursement_approval=PendingQueueCount(count=0, show=_can_see("reimbursement_approval", user_codes)),
            vendor_approval=PendingQueueCount(count=0, show=_can_see("vendor_approval", user_codes)),
            wd_approval=PendingQueueCount(count=0, show=_can_see("wd_approval", user_codes)),
        )

    attendance_count = count_pending_attendance(
        attendance_db=attendance_db,
        employees_db=employees_db,
        user_role=user_role,
        user_employee_id=user_employee_id,
    )
    reimbursement_count = count_pending_reimbursement(
        reimbursement_db=reimbursement_db,
        employees_db=employees_db,
        user_role=user_role,
        user_employee_id=user_employee_id,
    )
    vendor_count = count_pending_vendor(
        attendance_db=attendance_db,
        user_role=user_role,
        user_employee_id=user_employee_id,
    )
    wd_count = count_pending_wd(
        attendance_db=attendance_db,
        employees_db=employees_db,
        user_role=user_role,
        user_employee_id=user_employee_id,
    )

    return PendingApprovalsResponse(
        attendance_approval=PendingQueueCount(count=attendance_count, show=_can_see("attendance_approval", user_codes)),
        reimbursement_approval=PendingQueueCount(count=reimbursement_count, show=_can_see("reimbursement_approval", user_codes)),
        vendor_approval=PendingQueueCount(count=vendor_count, show=_can_see("vendor_approval", user_codes)),
        wd_approval=PendingQueueCount(count=wd_count, show=_can_see("wd_approval", user_codes)),
    )


# ---------------------------------------------------------------------------
# Drill-down (details) builder
# ---------------------------------------------------------------------------


def _empty_details() -> PendingApprovalsDetailsResponse:
    """Zero-row response used when caller has no inbox access."""
    return PendingApprovalsDetailsResponse(
        attendance_approval=AttendanceApprovalQueue(count=0, logs=[]),
        reimbursement_approval=ReimbursementApprovalQueue(count=0, logs=[]),
        vendor_approval=VendorApprovalQueue(count=0, logs=[]),
        wd_approval=WdApprovalQueue(count=0, logs=[]),
        po_approval=PoApprovalQueue(count=0, logs=[]),
        vendor_bill_approval=VendorBillApprovalQueue(count=0, logs=[]),
        transport_bill_approval=VendorBillApprovalQueue(count=0, logs=[]),
        wcc_approval=WccApprovalQueue(count=0, logs=[]),
    )


def _po_status_obj(code: Optional[int]) -> Optional[StatusCodeLabel]:
    if code is None:
        return StatusCodeLabel(code=None, label="NO_ACTION")
    return StatusCodeLabel(
        code=code, label=_PO_STATUS_LABELS.get(code, str(code))
    )


def _vendor_bill_status_obj(code: Optional[int]) -> Optional[StatusCodeLabel]:
    if code is None:
        return None
    label = VendorBillStatus.LABELS.get(code, str(code))
    return StatusCodeLabel(code=code, label=label)


def _age_days(pending_at, now) -> Optional[int]:
    """Whole days between ``pending_at`` and ``now``; tz-safe."""
    if pending_at is None or now is None:
        return None
    pa = pending_at
    if getattr(pa, "tzinfo", None) is None:
        from datetime import timezone
        pa = pa.replace(tzinfo=timezone.utc)
    return (now - pa).days


def _resolve_employee_names(
    employees_db: Session, employee_ids: Iterable[int]
) -> Dict[int, str]:
    """Batch-fetch ``employee_id -> display name`` from employees DB.

    Uses ``short_name`` when present, otherwise falls back to
    ``first_name + last_name`` so the dashboard never shows blanks.
    """
    ids = list({eid for eid in employee_ids if eid is not None})
    if not ids:
        return {}
    rows = (
        employees_db.query(
            Employee.employee_id,
            Employee.first_name,
            Employee.last_name,
            Employee.short_name,
        )
        .filter(Employee.employee_id.in_(ids))
        .all()
    )
    out: Dict[int, str] = {}
    for r in rows:
        name = r.short_name or " ".join(
            p for p in (r.first_name, r.last_name) if p
        ).strip()
        out[r.employee_id] = name or ""
    return out


def _resolve_vendors(
    employees_db: Session, vendor_ids: Iterable[int]
) -> Dict[int, Vendor]:
    """Batch-fetch vendor rows keyed by ``Vendor.id``."""
    ids = list({vid for vid in vendor_ids if vid is not None})
    if not ids:
        return {}
    rows = employees_db.query(Vendor).filter(Vendor.id.in_(ids)).all()
    return {v.id: v for v in rows}


def _resolve_work_sites(
    attendance_db: Session, projects_db: Session, work_site_ids: Iterable[int]
) -> Dict[int, Tuple[Optional[str], Optional[str], Optional[object], Optional[object]]]:
    """Return ``work_site_id -> (site_code, site_name, started_at, completed_at)``.

    Two-hop cross-DB lookup:
      1. ``WorkSite`` rows (attendance DB) give us the projects-side
         ``site_id`` PK plus the WorkSite's own started/completed dates.
      2. ``Site`` rows (projects DB) give us the human-friendly site
         code (``Site.site_id``) and name.
    """
    ids = list({wid for wid in work_site_ids if wid is not None})
    if not ids:
        return {}
    ws_rows = (
        attendance_db.query(
            WorkSite.id,
            WorkSite.site_id,
            WorkSite.started_at,
            WorkSite.completed_at,
        )
        .filter(WorkSite.id.in_(ids))
        .all()
    )
    projects_site_ids = list({r.site_id for r in ws_rows if r.site_id is not None})

    site_lookup: Dict[int, Tuple[Optional[str], Optional[str]]] = {}
    if projects_site_ids:
        site_rows = (
            projects_db.query(Site.id, Site.site_id, Site.name)
            .filter(Site.id.in_(projects_site_ids))
            .all()
        )
        site_lookup = {r.id: (r.site_id, r.name) for r in site_rows}

    out: Dict[int, Tuple[Optional[str], Optional[str], Optional[object], Optional[object]]] = {}
    for r in ws_rows:
        code, name = site_lookup.get(r.site_id, (None, None))
        out[r.id] = (code, name, r.started_at, r.completed_at)
    return out


def compute_pending_approvals_details(
    current_user: dict,
    attendance_db: Session,
    reimbursement_db: Session,
    employees_db: Session,
    projects_db: Session,
    roles_db: Session,
) -> PendingApprovalsDetailsResponse:
    """Return per-queue drill-down lists for ``current_user``.

    Role gating is identical to :func:`compute_pending_approvals` —
    the count totals here match the counts surfaced on the tile.
    Cross-DB lookups (names, sites) are batched per queue to avoid
    N+1 fan-out.
    """
    user_role = str(current_user.get("role", "")).strip().lower()
    user_employee_id = current_user.get("employee_id")
    user_codes = get_user_feature_codes(roles_db, current_user)
    if not user_employee_id:
        return _empty_details()

    # ---- pull raw rows ----
    att_rows = list_pending_attendance(
        attendance_db, employees_db, user_role, user_employee_id
    )
    reimb_rows = list_pending_reimbursement(
        reimbursement_db, employees_db, user_role, user_employee_id
    )
    vendor_rows = list_pending_vendor(attendance_db, user_role, user_employee_id)
    wd_rows = list_pending_wd(
        attendance_db, employees_db, user_role, user_employee_id
    )

    # ---- shared cross-DB lookups ----
    employee_ids = (
        {r.employee_id for r in att_rows}
        | {r.employee_id for r in reimb_rows}
        | {r.employee_id for r in wd_rows}
    )
    employee_name_map = _resolve_employee_names(employees_db, employee_ids)

    # Site lookups are only needed by vendor + WD queues. Attendance
    # is intentionally flat (one row per pending day) and carries no
    # site context.
    work_site_ids = (
        {r.work_site_id for r in vendor_rows}
        | {r.work_site_id for r in wd_rows}
    )
    site_info_map = _resolve_work_sites(
        attendance_db, projects_db, work_site_ids
    )

    # ---- attendance logs (one row per pending attendance) ----
    attendance_logs = [
        AttendanceApprovalLog(
            attendance_id=row.attendance_id,
            employee_id=row.employee_id,
            employee_name=employee_name_map.get(row.employee_id),
            date=row.checkin_time or row.created_at,
            checkin_time=row.checkin_time,
            checkout_time=row.checkout_time,
            status=_attendance_status_obj(row.status),
        )
        for row in att_rows
    ]
    attendance_queue = AttendanceApprovalQueue(
        count=len(attendance_logs),
        show=_can_see("attendance_approval", user_codes),
        logs=attendance_logs,
    )

    # ---- reimbursement logs (group by employee, expense per claim) ----
    reimb_by_emp: Dict[int, ReimbursementApprovalLog] = {}
    for row in reimb_rows:
        log = reimb_by_emp.get(row.employee_id)
        if log is None:
            log = ReimbursementApprovalLog(
                employee_id=row.employee_id,
                employee_name=employee_name_map.get(row.employee_id),
                expense=[],
            )
            reimb_by_emp[row.employee_id] = log
        log.expense.append(
            ExpenseLogItem(
                claim_id=row.claim_id,
                claim_unique_id=row.claim_unique_id,
                amount=row.amount,
                created_at=row.created_at,
            )
        )
    reimbursement_queue = ReimbursementApprovalQueue(
        count=len(reimb_rows),
        show=_can_see("reimbursement_approval", user_codes),
        logs=list(reimb_by_emp.values()),
    )

    # ---- vendor logs (group by vendor, site per assignment) ----
    vendor_map = _resolve_vendors(
        employees_db, {r.vendor_id for r in vendor_rows}
    )
    vendor_by_id: Dict[int, VendorApprovalLog] = {}
    for row in vendor_rows:
        v = vendor_map.get(row.vendor_id)
        log = vendor_by_id.get(row.vendor_id)
        if log is None:
            log = VendorApprovalLog(
                vendor_id=row.vendor_id,
                vendor_name=(
                    " ".join(
                        p for p in (
                            getattr(v, "first_name", None),
                            getattr(v, "last_name", None),
                        ) if p
                    ).strip() or None
                ) if v else None,
                vendor_code=getattr(v, "vendor_code", None) if v else None,
                display_name=getattr(v, "display_name", None) if v else None,
                company_name=getattr(v, "company_name", None) if v else None,
                site=[],
            )
            vendor_by_id[row.vendor_id] = log
        code, name, _started, _completed = site_info_map.get(
            row.work_site_id, (None, None, None, None)
        )
        # Prefer the assignment-level dates (per-vendor lifecycle) over
        # the work-site rollup dates — they reflect *this* vendor's
        # engagement window.
        log.site.append(
            SiteLogItem(
                site_id=code,
                site_name=name,
                started_at=row.started_at,
                completed_at=row.completed_at,
                amount=None,  # vendor amount lives in a future submissions table
            )
        )
    vendor_queue = VendorApprovalQueue(
        count=len(vendor_rows),
        show=_can_see("vendor_approval", user_codes),
        logs=list(vendor_by_id.values()),
    )

    # ---- WD logs (group by employee, one site row per submission) ----
    wd_by_emp: Dict[int, WdApprovalLog] = {}
    for row in wd_rows:
        log = wd_by_emp.get(row.employee_id)
        if log is None:
            log = WdApprovalLog(
                employee_id=row.employee_id,
                employee_name=employee_name_map.get(row.employee_id),
                site=[],
            )
            wd_by_emp[row.employee_id] = log
        code, name, started, completed = site_info_map.get(
            row.work_site_id, (None, None, None, None)
        )
        log.site.append(
            SiteLogItem(
                site_id=code,
                site_name=name,
                started_at=started,
                completed_at=completed,
                amount=row.amount,
            )
        )
    wd_queue = WdApprovalQueue(
        count=len(wd_rows),
        show=_can_see("wd_approval", user_codes),
        logs=list(wd_by_emp.values()),
    )

    # ---- PO logs (created by PM, not yet APPROVED) ----
    po_rows = list_pending_pos(projects_db, roles_db, user_role)
    creator_ids = {r.created_by for r in po_rows if r.created_by is not None}
    creator_name_map = _resolve_employee_names(employees_db, creator_ids)
    po_logs = [
        PoApprovalLog(
            po_id=r.po_id,
            po_number=r.po_number,
            project_id=r.project_id,
            client_id=r.client_id,
            po_date=r.po_date,
            created_by=r.created_by,
            created_by_name=creator_name_map.get(r.created_by) if r.created_by else None,
            created_at=r.created_at,
            latest_action=_po_status_obj(r.latest_status),
        )
        for r in po_rows
    ]
    po_queue = PoApprovalQueue(
        count=len(po_logs),
        show=_can_see("po_approval", user_codes),
        logs=po_logs,
    )

    # ---- Vendor-bill + Transport-bill logs (unpaid / partially-paid) ----
    bill_rows_service = list_pending_vendor_bills(
        reimbursement_db, user_role, bill_type="service"
    )
    bill_rows_transport = list_pending_vendor_bills(
        reimbursement_db, user_role, bill_type="transport"
    )
    bill_vendor_ids = (
        {r.vendor_id for r in bill_rows_service}
        | {r.vendor_id for r in bill_rows_transport}
    )
    bill_vendor_map = _resolve_vendors(employees_db, bill_vendor_ids)

    def _bill_log(r) -> VendorBillApprovalLog:
        v = bill_vendor_map.get(r.vendor_id)
        vendor_name = None
        if v is not None:
            vendor_name = (
                getattr(v, "display_name", None)
                or getattr(v, "company_name", None)
                or " ".join(
                    p for p in (
                        getattr(v, "first_name", None),
                        getattr(v, "last_name", None),
                    ) if p
                ).strip()
                or None
            )
        return VendorBillApprovalLog(
            bill_id=r.bill_id,
            bill_number=r.bill_number,
            vendor_id=r.vendor_id,
            vendor_name=vendor_name,
            bill_type=r.bill_type,
            bill_date=r.bill_date,
            billed_amount=r.billed_amount,
            balance=r.balance,
            status=_vendor_bill_status_obj(r.status),
            created_at=r.created_at,
        )

    vendor_bill_queue = VendorBillApprovalQueue(
        count=len(bill_rows_service),
        show=_can_see("vendor_bill_approval", user_codes),
        logs=[_bill_log(r) for r in bill_rows_service],
    )
    transport_bill_queue = VendorBillApprovalQueue(
        count=len(bill_rows_transport),
        show=_can_see("transport_bill_approval", user_codes),
        logs=[_bill_log(r) for r in bill_rows_transport],
    )

    # ---- WCC logs (READY_FOR_SUBMISSION, aggregated per work-site) ----
    wcc_rows = list_pending_wcc(attendance_db, user_role, user_employee_id)
    wcc_site_ids = {r.work_site_id for r in wcc_rows if r.work_site_id is not None}
    wcc_site_info = _resolve_work_sites(attendance_db, projects_db, wcc_site_ids)
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    wcc_logs = []
    for r in wcc_rows:
        site_code, site_name, _started, _completed = wcc_site_info.get(
            r.work_site_id, (None, None, None, None)
        )
        wcc_logs.append(
            WccApprovalLog(
                work_site_id=r.work_site_id,
                site_id=site_code,
                site_name=site_name,
                pending_count=r.pending_count,
                wcc_bundle_ids=r.wcc_bundle_ids,
                pending_at=r.pending_at,
                age_days=_age_days(r.pending_at, now),
            )
        )
    wcc_queue = WccApprovalQueue(
        count=len(wcc_logs),
        show=_can_see("wcc_approval", user_codes),
        logs=wcc_logs,
    )

    return PendingApprovalsDetailsResponse(
        attendance_approval=attendance_queue,
        reimbursement_approval=reimbursement_queue,
        vendor_approval=vendor_queue,
        wd_approval=wd_queue,
        po_approval=po_queue,
        vendor_bill_approval=vendor_bill_queue,
        transport_bill_approval=transport_bill_queue,
        wcc_approval=wcc_queue,
    )
