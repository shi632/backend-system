"""Batched data fetchers for Budget & Resource Management.

This module owns ALL the DB reads needed to build a budget response:
  * Children of a budget (team, overrides, site targets, POs/activities,
    vendors, materials, misc, approvals).
  * Reference data from the projects DB (Client, Circle, Project, PO,
    Activity) -- always fetched with `IN (...)` queries to avoid N+1.
  * Optional cross-DB enrichment from the employees DB
    (vendor names, employee names) using the manual-join pattern documented
    in docs/cross_db_manual_join_pattern.md.

Builders (see builders.py) consume what these functions return; they never
hit the DB themselves. Keeping reads in one place makes performance audits
trivial and prevents accidental N+1s creeping in through serializers.
"""

from typing import Iterable

from sqlalchemy.orm import Session

from app.models.model import (
    Activity,
    BudgetMaterial,
    BudgetMiscCost,
    BudgetPO,
    BudgetPOActivity,
    BudgetSiteTarget,
    BudgetTeamMember,
    BudgetTeamCustomization,
    BudgetVendor,
    Circle,
    Client,
    Employee,
    InventoryItem,
    POTypeActivity,
    Project,
    ProjectBudget,
    PurchaseOrder,
    Vendor,
)


# ---------------------------------------------------------------------------
# Children of a single budget
# ---------------------------------------------------------------------------
def fetch_budget_children(db: Session, budget_id: int) -> dict:
    """Fetch all active child rows of a budget in one trip per table.

    Returns a dict keyed by table name. Lists are sorted by id for stable
    response ordering.
    """
    members = (
        db.query(BudgetTeamMember)
        .filter(
            BudgetTeamMember.budget_id == budget_id,
            BudgetTeamMember.is_active == 1,
        )
        .order_by(BudgetTeamMember.role_type.asc(), BudgetTeamMember.id.asc())
        .all()
    )

    site_targets = (
        db.query(BudgetSiteTarget)
        .filter(
            BudgetSiteTarget.budget_id == budget_id,
            BudgetSiteTarget.is_active == 1,
        )
        .order_by(BudgetSiteTarget.id.asc())
        .all()
    )

    budget_pos = (
        db.query(BudgetPO)
        .filter(BudgetPO.budget_id == budget_id, BudgetPO.is_active == 1)
        .order_by(BudgetPO.id.asc())
        .all()
    )
    budget_po_ids = [p.id for p in budget_pos]

    activities_by_po: dict[int, list[BudgetPOActivity]] = {
        pid: [] for pid in budget_po_ids
    }
    if budget_po_ids:
        for row in (
            db.query(BudgetPOActivity)
            .filter(
                BudgetPOActivity.budget_po_id.in_(budget_po_ids),
                BudgetPOActivity.is_active == 1,
            )
            .order_by(BudgetPOActivity.id.asc())
            .all()
        ):
            activities_by_po.setdefault(row.budget_po_id, []).append(row)

    # Resolve every `po_activity_id` referenced by the active activity rows
    # to its `po_type_activities` master row in a single query. Builders use
    # this to surface the underlying `activity_id` / type info for display.
    po_activity_ids = {
        a.po_activity_id
        for acts in activities_by_po.values()
        for a in acts
    }
    po_type_activities_by_id: dict[int, POTypeActivity] = {}
    if po_activity_ids:
        po_type_activities_by_id = {
            pta.id: pta
            for pta in db.query(POTypeActivity)
            .filter(POTypeActivity.id.in_(po_activity_ids))
            .all()
        }

    vendors = (
        db.query(BudgetVendor)
        .filter(BudgetVendor.budget_id == budget_id, BudgetVendor.is_active == 1)
        .order_by(BudgetVendor.id.asc())
        .all()
    )
    materials = (
        db.query(BudgetMaterial)
        .filter(
            BudgetMaterial.budget_id == budget_id,
            BudgetMaterial.is_active == 1,
        )
        .order_by(BudgetMaterial.id.asc())
        .all()
    )
    misc = (
        db.query(BudgetMiscCost)
        .filter(
            BudgetMiscCost.budget_id == budget_id,
            BudgetMiscCost.is_active == 1,
        )
        .order_by(BudgetMiscCost.id.asc())
        .all()
    )

    customizations = (
        db.query(BudgetTeamCustomization)
        .filter(
            BudgetTeamCustomization.budget_id == budget_id,
            BudgetTeamCustomization.is_active == 1,
        )
        .order_by(BudgetTeamCustomization.month_index.asc())
        .all()
    )

    return {
        "members": members,
        "site_targets": site_targets,
        "budget_pos": budget_pos,
        "activities_by_po": activities_by_po,
        "po_type_activities_by_id": po_type_activities_by_id,
        "vendors": vendors,
        "materials": materials,
        "misc": misc,
        "team_customizations": customizations,
    }


# ---------------------------------------------------------------------------
# Projects-DB reference data (Client / Circle / Project / PO / Activity)
# ---------------------------------------------------------------------------
def fetch_projects_refs(
    db: Session,
    *,
    client_ids: Iterable[int] = (),
    circle_ids: Iterable[int] = (),
    project_ids: Iterable[int] = (),
    po_ids: Iterable[int] = (),
    activity_ids: Iterable[int] = (),
    material_ids: Iterable[int] = (),
) -> dict:
    """Batch fetch reference data from the projects DB.

    Returns a dict with per-type id->object maps. Callers pass only the id
    sets they need; empty input yields empty maps.
    """
    client_ids = {i for i in client_ids if i}
    circle_ids = {i for i in circle_ids if i}
    project_ids = {i for i in project_ids if i}
    po_ids = {i for i in po_ids if i}
    activity_ids = {i for i in activity_ids if i}
    material_ids = {i for i in material_ids if i}

    clients = (
        {c.id: c for c in db.query(Client).filter(Client.id.in_(client_ids)).all()}
        if client_ids
        else {}
    )
    circles = (
        {c.id: c for c in db.query(Circle).filter(Circle.id.in_(circle_ids)).all()}
        if circle_ids
        else {}
    )
    projects = (
        {p.id: p for p in db.query(Project).filter(Project.id.in_(project_ids)).all()}
        if project_ids
        else {}
    )
    purchase_orders = (
        {
            p.id: p
            for p in db.query(PurchaseOrder)
            .filter(PurchaseOrder.id.in_(po_ids))
            .all()
        }
        if po_ids
        else {}
    )
    activities = (
        {
            a.id: a
            for a in db.query(Activity).filter(Activity.id.in_(activity_ids)).all()
        }
        if activity_ids
        else {}
    )
    inventory_items = (
        {
            it.id: it
            for it in db.query(InventoryItem)
            .filter(InventoryItem.id.in_(material_ids))
            .all()
        }
        if material_ids
        else {}
    )
    return {
        "clients": clients,
        "circles": circles,
        "projects": projects,
        "purchase_orders": purchase_orders,
        "activities": activities,
        "inventory_items": inventory_items,
    }


def collect_ref_ids_for_budget(
    budget: ProjectBudget, children: dict
) -> dict[str, set[int]]:
    """Walk a budget + its children and collect all referenced master ids.

    Used to drive `fetch_projects_refs()` (and `fetch_employees_refs()` for
    employee names) with a minimal id set.
    """
    po_ids = {bpo.purchase_order_id for bpo in children["budget_pos"]}
    # `activity_id` no longer lives on `BudgetPOActivity` -- resolve it
    # through the `po_type_activities` rows fetched alongside.
    activity_ids = {
        pta.activity_id
        for pta in children.get("po_type_activities_by_id", {}).values()
    }
    vendor_ids = {v.vendor_id for v in children["vendors"] if v.vendor_id}
    vendor_ids |= {m.vendor_id for m in children["materials"] if m.vendor_id}
    material_ids = {
        m.material_id
        for m in children["materials"]
        if m.material_id
    }
    employee_ids = {budget.added_by, budget.approved_by} - {None}
    for member in children["members"]:
        if member.employee_id:
            employee_ids.add(member.employee_id)
    for target in children["site_targets"]:
        if target.employee_id:
            employee_ids.add(target.employee_id)

    return {
        "client_ids": {budget.client_id} if budget.client_id else set(),
        "circle_ids": {budget.circle_id} if budget.circle_id else set(),
        "project_ids": {budget.project_id} if budget.project_id else set(),
        "po_ids": po_ids,
        "activity_ids": activity_ids,
        "vendor_ids": vendor_ids,
        "material_ids": material_ids,
        "employee_ids": employee_ids,
    }


# ---------------------------------------------------------------------------
# Cross-DB (employees) reference data
# ---------------------------------------------------------------------------
def fetch_employees_refs(
    employees_db: Session,
    *,
    employee_ids: Iterable[int] = (),
    vendor_ids: Iterable[int] = (),
) -> dict:
    """Batch fetch Employee + Vendor master rows from the employees DB.

    Manual-join pattern (no FK across DBs). Returns id->object maps; missing
    ids simply do not appear.
    """
    employee_ids = {i for i in employee_ids if i}
    vendor_ids = {i for i in vendor_ids if i}

    employees = (
        {
            e.employee_id: e
            for e in employees_db.query(Employee)
            .filter(Employee.employee_id.in_(employee_ids))
            .all()
        }
        if employee_ids
        else {}
    )
    vendors = (
        {
            v.id: v
            for v in employees_db.query(Vendor)
            .filter(Vendor.id.in_(vendor_ids))
            .all()
        }
        if vendor_ids
        else {}
    )
    return {"employees": employees, "vendors": vendors}


# ---------------------------------------------------------------------------
# Convenience: full budget bundle
# ---------------------------------------------------------------------------
def fetch_budget_bundle(
    db: Session,
    budget: ProjectBudget,
    *,
    employees_db: Session | None = None,
) -> dict:
    """Fetch everything needed to render a budget: children + ref maps.

    `employees_db` is optional -- when provided, vendor/employee names are
    enriched into the response.

    Shape:
        {
            "children": { ...see fetch_budget_children... },
            "refs": {
                "clients": {id: Client},
                "circles": {id: Circle},
                "projects": {id: Project},
                "purchase_orders": {id: PurchaseOrder},
                "activities": {id: Activity},
                "employees": {employee_id: Employee},   # optional
                "vendors":   {id: Vendor},              # optional
            },
        }
    """
    children = fetch_budget_children(db, budget.id)
    ref_ids = collect_ref_ids_for_budget(budget, children)

    refs = fetch_projects_refs(
        db,
        client_ids=ref_ids["client_ids"],
        circle_ids=ref_ids["circle_ids"],
        project_ids=ref_ids["project_ids"],
        po_ids=ref_ids["po_ids"],
        activity_ids=ref_ids["activity_ids"],
        material_ids=ref_ids["material_ids"],
    )

    if employees_db is not None:
        emp_refs = fetch_employees_refs(
            employees_db,
            employee_ids=ref_ids["employee_ids"],
            vendor_ids=ref_ids["vendor_ids"],
        )
        refs.update(emp_refs)
    else:
        refs.setdefault("employees", {})
        refs.setdefault("vendors", {})

    # Builders resolve `BudgetPOActivity.po_activity_id` -> activity_id /
    # type via this map (the model no longer carries `activity_id`).
    refs["po_type_activities"] = children.get("po_type_activities_by_id", {})

    return {"children": children, "refs": refs}
