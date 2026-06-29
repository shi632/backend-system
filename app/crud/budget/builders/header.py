"""Step 1 builders -- budget header & step-1 projection."""

from typing import Optional

from app.crud.budget.builders.site_targets import (
    _build_site_target_out,
    _role_block,
    _sort_by_role,
)
from app.crud.budget.constants import BudgetStatus
from app.models.model import (
    BudgetSiteTarget,
    BudgetTeamMember,
    Circle,
    Client,
    Employee,
    Project,
    ProjectBudget,
)
from app.schemas.budget import (
    BudgetHeaderOut,
    BudgetStep1Out,
    SiteTargetOut,
    _BudgetStatusOut,
    _CircleRef,
    _ClientRef,
    _IdNameRef,
)
from app.utils.json_encoders import _utc_iso_z

from ._helpers import _employee_name, _ref, _to_float


def build_budget_step1(b: ProjectBudget, refs: dict | None = None) -> BudgetStep1Out:
    """Slim Step-1 response: only the fields the Step-1 form edits.

    Used by `GET /budget/{id}/project` for wizard re-hydration. The full
    `build_budget_header` carries snapshot aggregates + audit metadata that
    the Step-1 form doesn't care about; this projection keeps the payload
    focused on what the form needs to render.
    """
    refs = refs or {}
    client: Optional[Client] = _ref(refs, "clients", b.client_id)
    circle: Optional[Circle] = _ref(refs, "circles", b.circle_id)
    project: Optional[Project] = _ref(refs, "projects", b.project_id)
    return BudgetStep1Out(
        id=b.id,
        name=b.name,
        project=_IdNameRef(
            id=b.project_id,
            name=project.name if project else None,
        ),
        client=_ClientRef(
            id=b.client_id,
            name=client.company_name if client else None,
            display_name=client.display_name if client else None,
        ),
        circle=_CircleRef(
            id=b.circle_id,
            code=circle.code if circle else None,
            name=circle.name if circle else None,
        ),
        duration_months=_to_float(b.duration_months),
        start_date=b.start_date.isoformat() if b.start_date else None,
        currency=b.currency,
        notes=b.notes,
        status=_BudgetStatusOut(
            code=b.status,
            label=BudgetStatus.label(b.status),
        ),
    )


def _build_project_team_structure(
    members: list[BudgetTeamMember],
    site_targets: list[BudgetSiteTarget],
    refs: dict,
) -> list[SiteTargetOut]:
    """One row per active team member with their saved site-target (if any).

    Dummy / placeholder members (employee_id IS NULL) are skipped -- they
    cannot own a site target. Sorted by role hierarchy, then employee_id.
    """
    targets_by_emp = {t.employee_id: t for t in site_targets}
    ordered: list[SiteTargetOut] = []
    seen: set[int] = set()
    for m in members:
        if m.employee_id is None or m.employee_id in seen:
            continue
        seen.add(m.employee_id)
        existing = targets_by_emp.get(m.employee_id)
        if existing is not None:
            ordered.append(_build_site_target_out(existing, refs, m.role_type))
        else:
            emp: Optional[Employee] = _ref(refs, "employees", m.employee_id)
            ordered.append(
                SiteTargetOut(
                    id=None,
                    employee_id=m.employee_id,
                    employee_name=_employee_name(emp),
                    role=_role_block(m.role_type),
                    sites_per_month=0,
                )
            )
    return _sort_by_role(ordered)


def build_budget_header(
    b: ProjectBudget,
    refs: dict | None = None,
    members: list[BudgetTeamMember] | None = None,
    site_targets: list[BudgetSiteTarget] | None = None,
) -> BudgetHeaderOut:
    """Build a budget header, optionally enriched with names from refs."""
    refs = refs or {}
    client: Optional[Client] = _ref(refs, "clients", b.client_id)
    circle: Optional[Circle] = _ref(refs, "circles", b.circle_id)
    project: Optional[Project] = _ref(refs, "projects", b.project_id)
    added_by_emp: Optional[Employee] = _ref(refs, "employees", b.added_by)
    approved_by_emp: Optional[Employee] = _ref(refs, "employees", b.approved_by)

    return BudgetHeaderOut(
        id=b.id,
        budget_group_id=b.budget_group_id,
        version=b.version,
        name=b.name,
        project=_IdNameRef(
            id=b.project_id,
            name=project.name if project else None,
        ),
        client=_ClientRef(
            id=b.client_id,
            name=client.company_name if client else None,
            display_name=client.display_name if client else None,
        ),
        circle=_CircleRef(
            id=b.circle_id,
            code=circle.code if circle else None,
            name=circle.name if circle else None,
        ),
        duration_months=_to_float(b.duration_months),
        start_date=b.start_date.isoformat() if b.start_date else None,
        currency=b.currency,
        status=_BudgetStatusOut(
            code=b.status,
            label=BudgetStatus.label(b.status),
        ),
        notes=b.notes,
        # Snapshot aggregates -- already stored on the row.
        projected_revenue=_to_float(b.projected_revenue),
        projected_manpower_cost=_to_float(b.projected_manpower_cost),
        projected_vendor_cost=_to_float(b.projected_vendor_cost),
        projected_material_cost=_to_float(b.projected_material_cost),
        projected_misc_cost=_to_float(b.projected_misc_cost),
        projected_total_cost=_to_float(b.projected_total_cost),
        projected_margin=_to_float(b.projected_margin),
        margin_percentage=_to_float(b.margin_percentage),
        total_headcount=b.total_headcount or 0,
        total_sites_per_month=b.total_sites_per_month or 0,
        total_project_sites=b.total_project_sites or 0,
        is_active=bool(b.is_active),
        # Audit
        added_by=_IdNameRef(
            id=b.added_by,
            name=_employee_name(added_by_emp),
        ),
        approved_by=_IdNameRef(
            id=b.approved_by,
            name=_employee_name(approved_by_emp),
        ),
        submitted_at=_utc_iso_z(b.submitted_at) if b.submitted_at else None,
        approved_at=_utc_iso_z(b.approved_at) if b.approved_at else None,
        created_at=_utc_iso_z(b.created_at) if b.created_at else None,
        updated_at=_utc_iso_z(b.updated_at) if b.updated_at else None,
        project_team_structure=_build_project_team_structure(
            members or [], site_targets or [], refs
        ),
    )
