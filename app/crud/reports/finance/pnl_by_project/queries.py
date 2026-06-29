"""Database queries for the P&L by Project report.

Three physical databases participate (and are never ORM-joined; see
``docs/cross_db_manual_join_pattern.md``):

* **projects DB** — :class:`Project` joined to :class:`Client` for the
  paginated master list and the ``region`` / ``customer`` filters.
* **attendance DB** — :class:`WorkSite` for project↔site mapping,
  :class:`InvoiceSubmission` for revenue, and
  :class:`VendorWorkAssignment` to allocate service-bill cost back to a
  project.
* **reimbursement DB** — :class:`VendorBill` +
  :class:`VendorBillAssignment` for direct cost.

The direct-cost figure currently aggregates **service-type vendor
bills** only (those with one or more ``vendor_bill_assignments``
rows). Transport-trip bills are not yet allocated to projects — a
trip can span multiple sites and the project attribution rules need
business sign-off.
"""

from datetime import date
from typing import Iterable, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Query, Session

from app.models.model import (
    Circle,
    Client,
    InvoiceSubmission,
    Project,
    ProjectCircle,
    VendorBill,
    VendorBillAssignment,
    VendorWorkAssignment,
    WorkSite,
)


# Project status values used by ``get_project_status_map`` for the
# response's per-row display field. No longer drives filtering — the
# schema's ``project_status`` filter is hidden for now.
PROJECT_STATUS_ACTIVE = "active"
PROJECT_STATUS_ON_HOLD = "on_hold"
PROJECT_STATUS_COMPLETED = "completed"
PROJECT_STATUS_CANCELLED = "cancelled"


# ---------------------------------------------------------------------------
# projects DB
# ---------------------------------------------------------------------------


def build_project_query(
    projects_db: Session,
    circle: Optional[str] = None,
    customer: Optional[str] = None,
) -> Query:
    """Project master query joined to :class:`Client`.

    Active projects only (``projects.is_active = 1``).

    ``circle`` matches ``circles.code`` or ``circles.name``
    (case-insensitive substring) via the ``project_circles`` link
    table. Projects linked to multiple circles are kept once via
    ``DISTINCT``.

    ``customer`` matches ``clients.company_name`` or
    ``clients.display_name`` (case-insensitive substring).
    """
    q = (
        projects_db.query(Project, Client)
        .outerjoin(Client, Client.id == Project.client_id)
        .filter(Project.is_active == 1)
    )
    if circle:
        pattern = f"%{circle.strip()}%"
        q = (
            q.join(ProjectCircle, ProjectCircle.project_id == Project.id)
            .join(Circle, Circle.id == ProjectCircle.circle_id)
            .filter(
                ProjectCircle.is_active == 1,
                Circle.is_active == 1,
                or_(
                    Circle.code.ilike(pattern),
                    Circle.name.ilike(pattern),
                ),
            )
            .distinct()
        )
    if customer:
        pattern = f"%{customer.strip()}%"
        q = q.filter(
            or_(
                Client.company_name.ilike(pattern),
                Client.display_name.ilike(pattern),
            )
        )
    return q


def get_circles_by_project(
    projects_db: Session,
    project_ids: Iterable[int],
) -> dict[int, list[Circle]]:
    """Return ``{project_id: [Circle, ...]}`` for the requested projects.

    Only active link rows and active circles are included. Projects
    without any active link appear with an empty list (added by the
    caller).
    """
    ids = list(project_ids)
    if not ids:
        return {}

    rows = (
        projects_db.query(ProjectCircle.project_id, Circle)
        .join(Circle, Circle.id == ProjectCircle.circle_id)
        .filter(
            ProjectCircle.project_id.in_(ids),
            ProjectCircle.is_active == 1,
            Circle.is_active == 1,
        )
        .order_by(Circle.code.asc(), Circle.id.asc())
        .all()
    )

    out: dict[int, list[Circle]] = {pid: [] for pid in ids}
    for project_id, circle in rows:
        out[int(project_id)].append(circle)
    return out


# ---------------------------------------------------------------------------
# attendance DB — status, revenue
# ---------------------------------------------------------------------------


def get_project_status_map(
    attendance_db: Session,
    project_ids: Iterable[int],
) -> dict[int, str]:
    """Return ``{project_id: derived_status}`` for active projects.

    Derived from each project's ``work_sites`` rows:

    * **completed** — every work_site has ``completed_at IS NOT NULL``.
    * **on_hold** — no work_sites, or every work_site has
      ``started_at IS NULL``.
    * **active** — otherwise.

    Cancelled projects are not represented here; the caller maps
    ``projects.is_active = 0`` to ``"cancelled"`` directly.
    """
    ids = list(project_ids)
    if not ids:
        return {}

    rows = (
        attendance_db.query(
            WorkSite.project_id,
            func.count(WorkSite.id),
            func.count(WorkSite.started_at),
            func.count(WorkSite.completed_at),
        )
        .filter(WorkSite.project_id.in_(ids))
        .group_by(WorkSite.project_id)
        .all()
    )

    status_map: dict[int, str] = {pid: PROJECT_STATUS_ON_HOLD for pid in ids}
    for project_id, total, started_count, completed_count in rows:
        if total == 0 or started_count == 0:
            status_map[int(project_id)] = PROJECT_STATUS_ON_HOLD
        elif completed_count == total:
            status_map[int(project_id)] = PROJECT_STATUS_COMPLETED
        else:
            status_map[int(project_id)] = PROJECT_STATUS_ACTIVE
    return status_map


def get_revenue_by_project(
    attendance_db: Session,
    project_ids: Iterable[int],
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
) -> dict[int, float]:
    """Return ``{project_id: revenue}`` summed from invoice submissions.

    Revenue = ``SUM(invoice_submissions.invoice_amount)`` joined to
    ``work_sites`` for the project linkage. Rejected invoices
    (``invoice_status = 3``) are excluded so cancelled billing does
    not inflate revenue.
    """
    ids = list(project_ids)
    if not ids:
        return {}

    q = (
        attendance_db.query(
            WorkSite.project_id,
            func.coalesce(func.sum(InvoiceSubmission.invoice_amount), 0.0),
        )
        .join(WorkSite, WorkSite.id == InvoiceSubmission.work_site_id)
        .filter(
            WorkSite.project_id.in_(ids),
            InvoiceSubmission.invoice_status != 3,
        )
        .group_by(WorkSite.project_id)
    )
    if from_date is not None:
        q = q.filter(InvoiceSubmission.invoice_date >= from_date)
    if to_date is not None:
        q = q.filter(InvoiceSubmission.invoice_date <= to_date)

    return {int(pid): float(total or 0.0) for pid, total in q.all()}


# ---------------------------------------------------------------------------
# reimbursement DB → attendance DB — direct cost (service bills)
# ---------------------------------------------------------------------------


def get_billed_assignment_amounts(
    reimbursement_db: Session,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
) -> dict[int, float]:
    """Return ``{vendor_work_assignment_id: expected_amount}``.

    Pulls every active vendor-bill-assignment line whose parent bill's
    ``bill_date`` falls inside the requested window. The amount is the
    snapshot recorded at bill-generation time (``expected_amount``),
    which is what should be attributed to the project's direct cost.
    """
    q = (
        reimbursement_db.query(
            VendorBillAssignment.vendor_work_assignment_id,
            VendorBillAssignment.expected_amount,
        )
        .join(VendorBill, VendorBill.id == VendorBillAssignment.vendor_bill_id)
        .filter(VendorBill.is_active == 1)
    )
    if from_date is not None:
        q = q.filter(VendorBill.bill_date >= from_date)
    if to_date is not None:
        q = q.filter(VendorBill.bill_date <= to_date)

    out: dict[int, float] = {}
    for assignment_id, amount in q.all():
        out[int(assignment_id)] = float(amount or 0.0)
    return out


def get_project_id_for_assignments(
    attendance_db: Session,
    assignment_ids: Iterable[int],
) -> dict[int, int]:
    """Return ``{vendor_work_assignment_id: project_id}``.

    Resolves the project linkage via
    ``vendor_work_assignments.work_site_id → work_sites.project_id``.
    """
    ids = list(assignment_ids)
    if not ids:
        return {}

    rows = (
        attendance_db.query(
            VendorWorkAssignment.id,
            WorkSite.project_id,
        )
        .join(WorkSite, WorkSite.id == VendorWorkAssignment.work_site_id)
        .filter(VendorWorkAssignment.id.in_(ids))
        .all()
    )
    return {int(aid): int(pid) for aid, pid in rows}


def get_direct_cost_by_project(
    reimbursement_db: Session,
    attendance_db: Session,
    project_ids: Iterable[int],
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
) -> dict[int, float]:
    """Return ``{project_id: direct_cost}`` for the supplied projects.

    Composes :func:`get_billed_assignment_amounts` with
    :func:`get_project_id_for_assignments` and restricts the result
    to the requested ``project_ids``. Assignments whose project is not
    in the input set are ignored.
    """
    ids_set = {int(pid) for pid in project_ids}
    if not ids_set:
        return {}

    assignment_amounts = get_billed_assignment_amounts(
        reimbursement_db, from_date=from_date, to_date=to_date
    )
    if not assignment_amounts:
        return {pid: 0.0 for pid in ids_set}

    assignment_to_project = get_project_id_for_assignments(
        attendance_db, assignment_amounts.keys()
    )

    totals: dict[int, float] = {pid: 0.0 for pid in ids_set}
    for assignment_id, amount in assignment_amounts.items():
        project_id = assignment_to_project.get(assignment_id)
        if project_id is None or project_id not in ids_set:
            continue
        totals[project_id] += amount
    return totals


# ===========================================================================
# Plan vs Actual report helpers
# ===========================================================================
#
# The helpers above were written for the original "P&L" shape (invoice
# revenue, direct cost). The Plan vs Actual rebuild keeps those that
# still apply (`get_direct_cost_by_project`, `get_circles_by_project`)
# and adds budget + work-done + PM lookups below. The legacy helpers
# are retained for backwards compatibility but the active service
# (`compute_pnl_by_project`) only calls the new ones plus
# `get_direct_cost_by_project`.


from app.crud.budget.constants import BudgetStatus  # noqa: E402
from app.crud.work_done.constants import WorkDoneStatus  # noqa: E402
from app.models.budget import ProjectBudget  # noqa: E402
from app.models.model import (  # noqa: E402
    AssignWork,
    Employee,
    WorkDoneSubmission,
)


def _resolve_status_filter(status: Optional[str]) -> Optional[int]:
    """Map a user-supplied status label to a `BudgetStatus` code.

    Accepts case-insensitive variants of: draft, submitted,
    l1_approved (also "l1 approved"), approved, rejected.
    Returns ``None`` when the input is blank. Raises ``ValueError``
    for an unknown label so the fetcher can surface a 400.
    """
    if not status:
        return None
    normalized = status.strip().upper().replace(" ", "_").replace("-", "_")
    allowed = {label: code for code, label in BudgetStatus.LABELS.items()}
    if normalized not in allowed:
        raise ValueError(
            "status must be one of: "
            + ", ".join(sorted(allowed.keys()))
        )
    return allowed[normalized]


def get_latest_budgets_by_project(
    projects_db: Session,
    status_code: Optional[int] = None,
    search: Optional[str] = None,
    pm_project_ids: Optional[Iterable[int]] = None,
) -> list[tuple[ProjectBudget, "Project", "Client"]]:
    """Return one ``(budget, project, client)`` tuple per project.

    Picks the highest-version active budget per project. When
    ``status_code`` is supplied, only budgets currently in that
    status are considered (so projects whose latest budget is in a
    different state are excluded).

    The result is filtered to projects with ``is_active = 1`` so the
    report does not surface soft-deleted projects.

    When ``search`` is supplied, the project list is reduced to rows
    matching (case-insensitive substring) ``Project.name`` /
    ``Client.company_name`` / ``Client.display_name`` OR whose
    ``Project.id`` is contained in ``pm_project_ids`` (caller
    pre-resolves these from the employees + attendance DBs since the
    project manager lives outside this DB).
    """
    budgets = (
        projects_db.query(ProjectBudget)
        .filter(ProjectBudget.is_active == 1)
        .order_by(
            ProjectBudget.project_id.asc(),
            ProjectBudget.version.desc(),
            ProjectBudget.id.desc(),
        )
        .all()
    )

    # Reduce to latest budget per project (first row wins thanks to the
    # ORDER BY above), then apply the status filter on the *latest*
    # version only — so a project surfaces under `status=draft` only
    # when its current budget is in DRAFT.
    latest: dict[int, ProjectBudget] = {}
    for b in budgets:
        if b.project_id not in latest:
            latest[b.project_id] = b
    if status_code is not None:
        latest = {pid: b for pid, b in latest.items() if b.status == status_code}
    if not latest:
        return []

    project_query = (
        projects_db.query(Project, Client)
        .outerjoin(Client, Client.id == Project.client_id)
        .filter(
            Project.id.in_(latest.keys()),
            Project.is_active == 1,
        )
    )

    if search and search.strip():
        # Resolve project ids matching the search across project /
        # client text columns via the shared ``search_filter`` helper,
        # then union with the pre-resolved PM-matched project ids and
        # restrict the main query to that set.
        from app.utils.utils import search_filter

        matching_q = (
            projects_db.query(Project.id)
            .outerjoin(Client, Client.id == Project.client_id)
            .filter(Project.id.in_(latest.keys()))
        )
        matching_q = search_filter(
            matching_q,
            search,
            Project.name,
            Client.company_name,
            Client.display_name,
        )
        matching_ids = {row.id for row in matching_q.all()}
        matching_ids.update(int(pid) for pid in (pm_project_ids or []))
        project_query = project_query.filter(Project.id.in_(matching_ids))

    project_rows = project_query.all()
    project_by_id = {p.id: (p, c) for p, c in project_rows}

    out: list[tuple[ProjectBudget, Project, Client]] = []
    for pid, budget in latest.items():
        if pid not in project_by_id:
            continue
        project, client = project_by_id[pid]
        out.append((budget, project, client))
    return out


def get_work_done_revenue_by_project(
    attendance_db: Session,
    project_ids: Iterable[int],
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
) -> dict[int, float]:
    """Return ``{project_id: Sigma work_done_submissions.amount}``.

    Only APPROVED submissions count (status=2). The date window is
    applied to ``decided_at`` (when the approval happened) so the
    period reflects when the revenue was earned/recognised, not when
    it was first drafted.
    """
    ids = list(project_ids)
    if not ids:
        return {}

    q = (
        attendance_db.query(
            WorkSite.project_id,
            func.coalesce(func.sum(WorkDoneSubmission.amount), 0.0),
        )
        .join(WorkSite, WorkSite.id == WorkDoneSubmission.work_site_id)
        .filter(
            WorkSite.project_id.in_(ids),
            WorkDoneSubmission.status == WorkDoneStatus.SUBMITTED,
        )
        .group_by(WorkSite.project_id)
    )
    if from_date is not None:
        q = q.filter(WorkDoneSubmission.decided_at >= from_date)
    if to_date is not None:
        q = q.filter(WorkDoneSubmission.decided_at <= to_date)

    out: dict[int, float] = {pid: 0.0 for pid in ids}
    for pid, total in q.all():
        out[int(pid)] = float(total or 0.0)
    return out


def get_pm_employee_id_by_project(
    attendance_db: Session,
    project_ids: Iterable[int],
) -> dict[int, int]:
    """Return ``{project_id: most_recent_assigner_employee_id}``.

    There is no first-class PM column on `projects`; the closest
    proxy is "whoever assigns work for the project". This helper
    picks the most recent ``work_assignments.assigned_by`` per
    project as the de-facto PM.
    """
    ids = list(project_ids)
    if not ids:
        return {}

    rows = (
        attendance_db.query(
            WorkSite.project_id,
            AssignWork.assigned_by,
            AssignWork.created_at,
        )
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .filter(WorkSite.project_id.in_(ids))
        .order_by(WorkSite.project_id.asc(), AssignWork.created_at.desc())
        .all()
    )

    out: dict[int, int] = {}
    for pid, emp_id, _ in rows:
        if pid in out:
            continue
        out[int(pid)] = int(emp_id)
    return out


def get_project_ids_for_pm_employees(
    attendance_db: Session,
    employee_ids: Iterable[int],
) -> list[int]:
    """Return project_ids whose de-facto PM is in ``employee_ids``.

    "PM" follows the same definition as
    :func:`get_pm_employee_id_by_project` (most-recent
    ``work_assignments.assigned_by`` per project), so the search
    filter stays consistent with the response's ``pm`` column.
    """
    emp_set = {int(e) for e in employee_ids if e is not None}
    if not emp_set:
        return []

    rows = (
        attendance_db.query(
            WorkSite.project_id,
            AssignWork.assigned_by,
            AssignWork.created_at,
        )
        .join(WorkSite, WorkSite.id == AssignWork.work_site_id)
        .order_by(WorkSite.project_id.asc(), AssignWork.created_at.desc())
        .all()
    )

    seen: set[int] = set()
    out: list[int] = []
    for pid, emp_id, _ in rows:
        if pid in seen:
            continue
        seen.add(pid)
        if int(emp_id) in emp_set:
            out.append(int(pid))
    return out


def get_employee_names(
    employees_db: Session,
    employee_ids: Iterable[int],
) -> dict[int, str]:
    """Return ``{employee_id: full_name}`` for active employees.

    Concatenates first / middle / last with single spaces, falling
    back to ``employee_code`` when the names are blank.
    """
    ids = list({int(e) for e in employee_ids if e is not None})
    if not ids:
        return {}
    rows = (
        employees_db.query(
            Employee.employee_id,
            Employee.first_name,
            Employee.middle_name,
            Employee.last_name,
            Employee.employee_code,
        )
        .filter(Employee.employee_id.in_(ids))
        .all()
    )
    out: dict[int, str] = {}
    for emp_id, first, middle, last, code in rows:
        parts = [p for p in (first, middle, last) if p]
        out[int(emp_id)] = " ".join(parts).strip() or (code or f"EMP-{emp_id}")
    return out
