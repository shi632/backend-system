"""Step 3 -- merged upsert for site targets (per employee) + PO scope.

A single endpoint, a single transaction, a single snapshot recompute. The
two used to be separate endpoints (`/site-targets`, `/pos`); they are now
collapsed because they conceptually form one save step in the wizard and
share the same downstream invariants.

Strict membership rule for `site_targets`: every active team member of the
budget MUST appear exactly once. This keeps `total_sites_per_month` honest
(no silent zero contributions for forgotten employees) and fails loud at
save time rather than at submission.
"""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.crud.budget.builders import build_site_targets_response
from app.crud.budget.data_fetchers import (
    fetch_budget_children,
    fetch_employees_refs,
    fetch_projects_refs,
)
from app.crud.budget.helpers import (
    ensure_editable,
    get_active_budget,
    recompute_budget_snapshot,
)
from app.models.model import (
    Activity,
    BudgetPO,
    BudgetPOActivity,
    BudgetSiteTarget,
    BudgetTeamMember,
    POType,
    POTypeActivity,
    PurchaseOrder,
)
from app.schemas.budget import SiteTargetsBulkUpsert
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


def upsert_site_targets(
    *,
    budget_id: int,
    payload: SiteTargetsBulkUpsert,
    db: Session,
    employees_db: Session,
    current_user: dict,
):
    """Replace-style upsert for Step 3 (site targets + POs) in one transaction."""
    employee_id = current_user["employee_id"]

    budget = get_active_budget(db, budget_id)
    err = ensure_editable(budget)
    if err:
        return err

    # ---------------- Header: project duration ----------------
    # `duration` is optional on the payload. When provided it overwrites
    # `budget.duration_months` so the snapshot recompute below picks up
    # the new value (drives total_project_sites + monthly availability).
    if payload.duration is not None:
        budget.duration_months = payload.duration

    # ---------------- Site targets validation ----------------
    # Active team members of this budget, indexed two ways so the payload
    # can identify each entry either by `row_id` (the team-member id --
    # required for dummy / placeholder members where `employee_id` is
    # NULL) or by `employee_id` (legacy real-employee path; unambiguous
    # only when the employee occupies a single role tier in this budget).
    active_members = (
        db.query(BudgetTeamMember)
        .filter(
            BudgetTeamMember.budget_id == budget_id,
            BudgetTeamMember.is_active == 1,
        )
        .all()
    )
    member_by_row_id: dict[int, BudgetTeamMember] = {
        m.id: m for m in active_members
    }
    members_by_emp_id: dict[int, list[BudgetTeamMember]] = {}
    for m in active_members:
        if m.employee_id is not None:
            members_by_emp_id.setdefault(m.employee_id, []).append(m)

    resolved_row_ids: list[int] = []
    for it in payload.site_targets:
        if it.row_id is not None:
            member = member_by_row_id.get(it.row_id)
            if member is None:
                return ErrorResponse(
                    code=400,
                    message=(
                        f"Site target row_id {it.row_id} is not an active "
                        f"team member of this budget. Active team row_ids: "
                        f"{sorted(member_by_row_id.keys())}."
                    ),
                    success=False,
                )
            resolved_row_ids.append(member.id)
        else:
            candidates = members_by_emp_id.get(it.employee_id, [])
            if not candidates:
                return ErrorResponse(
                    code=400,
                    message=(
                        "Site targets include employees who are not part of "
                        "this budget's team."
                    ),
                    success=False,
                )
            if len(candidates) > 1:
                return ErrorResponse(
                    code=400,
                    message=(
                        "Employee assigned to multiple roles -- send `row_id` "
                        "to disambiguate the site target."
                    ),
                    success=False,
                )
            resolved_row_ids.append(candidates[0].id)

    if len(resolved_row_ids) != len(set(resolved_row_ids)):
        return ErrorResponse(
            code=400,
            message="Each team member must appear only once in site targets.",
            success=False,
        )
    payload_row_id_set = set(resolved_row_ids)

    missing_rows = set(member_by_row_id.keys()) - payload_row_id_set
    if missing_rows:
        return ErrorResponse(
            code=400,
            message="Site targets must be provided for every team member.",
            success=False,
        )

    # ---------------- PO validation ----------------
    po_ids_in_payload = set()
    for po in payload.pos:
        if po.po_id in po_ids_in_payload:
            return ErrorResponse(
                code=400,
                message="Each purchase order can be added only once.",
                success=False,
            )
        po_ids_in_payload.add(po.po_id)

    if po_ids_in_payload:
        valid_po_ids = {
            pid
            for (pid,) in db.query(PurchaseOrder.id)
            .filter(PurchaseOrder.id.in_(po_ids_in_payload))
            .all()
        }
        unknown_pos = po_ids_in_payload - valid_po_ids
        if unknown_pos:
            return ErrorResponse(
                code=400,
                message="One or more selected purchase orders are invalid.",
                success=False,
            )

    # ---------------- PO-activity (po_type_activities) validation ----------
    # The payload identifies each activity line by `po_activity_id` -- the
    # PK of `po_type_activities`. Resolve them in one query and validate
    # that:
    #   * each id is active (and its parent po_type is active);
    #   * each id belongs to the PO under which the client placed it.
    # Building a `rate_lookup` keyed by the PK then makes the upsert below
    # a trivial dict fetch -- no JOIN, no ambiguity check needed.
    payload_pta_ids = {
        a.po_activity_id for po in payload.pos for a in po.activities
    }
    rate_lookup: dict[int, Decimal] = {}
    pta_to_po: dict[int, int] = {}
    pta_to_activity: dict[int, int] = {}
    if payload_pta_ids:
        pta_rows = (
            db.query(
                POTypeActivity.id,
                POTypeActivity.activity_id,
                POTypeActivity.amount,
                POType.purchase_order_id,
            )
            .join(POType, POType.id == POTypeActivity.po_type_id)
            .filter(
                POTypeActivity.id.in_(payload_pta_ids),
                POTypeActivity.is_active == 1,
                POType.is_active == 1,
            )
            .all()
        )
        for pta_id, act_id, amount, po_id in pta_rows:
            rate_lookup[pta_id] = Decimal(str(amount or 0))
            pta_to_po[pta_id] = po_id
            pta_to_activity[pta_id] = act_id

        unknown_ptas = payload_pta_ids - rate_lookup.keys()
        if unknown_ptas:
            return ErrorResponse(
                code=400,
                message=(
                    "One or more selected PO activities are invalid or no "
                    "longer active."
                ),
                success=False,
            )

        # Each pta_id must belong to the PO the client placed it under.
        for po in payload.pos:
            for a in po.activities:
                owner_po = pta_to_po.get(a.po_activity_id)
                if owner_po != po.po_id:
                    return ErrorResponse(
                        code=400,
                        message=(
                            f"po_activity_id {a.po_activity_id} does not "
                            f"belong to purchase order {po.po_id}."
                        ),
                        success=False,
                    )

        # Underlying activities must still be active in the master.
        activity_ids = set(pta_to_activity.values())
        valid_activity_ids = {
            aid
            for (aid,) in db.query(Activity.id)
            .filter(Activity.id.in_(activity_ids), Activity.is_active == 1)
            .all()
        }
        if activity_ids - valid_activity_ids:
            return ErrorResponse(
                code=400,
                message="One or more selected activities are invalid.",
                success=False,
            )

    # ---------------- Site targets upsert ----------------
    existing_targets = (
        db.query(BudgetSiteTarget)
        .filter(
            BudgetSiteTarget.budget_id == budget_id,
            BudgetSiteTarget.is_active == 1,
        )
        .all()
    )
    existing_targets_by_member = {
        t.budget_team_member_id: t for t in existing_targets
    }

    # Soft-delete rows for team members no longer in payload (also covers
    # the case where a team member was removed in Step 2 since the
    # previous save).
    for t in existing_targets:
        if t.budget_team_member_id not in payload_row_id_set:
            t.is_active = 0

    for it, row_id in zip(payload.site_targets, resolved_row_ids):
        member = member_by_row_id[row_id]
        row = existing_targets_by_member.get(row_id)
        if row is not None:
            row.sites_per_month = it.sites_per_month
            # Keep employee_id in sync in case the team-member row was
            # converted from dummy -> real (or vice-versa) between saves.
            row.employee_id = member.employee_id
        else:
            db.add(
                BudgetSiteTarget(
                    id=generate_random_digit_id(employees_db),
                    budget_id=budget_id,
                    budget_team_member_id=row_id,
                    employee_id=member.employee_id,
                    sites_per_month=it.sites_per_month,
                    added_by=employee_id,
                    is_active=1,
                )
            )

    # ---------------- POs + activities upsert (natural-key) ----------------
    # Query ALL rows (including soft-deleted) -- the unique constraint
    # `(budget_id, purchase_order_id)` ignores `is_active`, so a previously
    # soft-deleted row for the same PO must be reactivated instead of
    # inserting a duplicate. Same pattern applies to activity rows below.
    all_pos = (
        db.query(BudgetPO)
        .filter(BudgetPO.budget_id == budget_id)
        .all()
    )
    pos_by_po: dict[int, BudgetPO] = {p.purchase_order_id: p for p in all_pos}

    # Soft-delete currently-active pos no longer in payload (and their
    # activity rows).
    for po_row in all_pos:
        if (
            po_row.is_active == 1
            and po_row.purchase_order_id not in po_ids_in_payload
        ):
            po_row.is_active = 0
            db.query(BudgetPOActivity).filter(
                BudgetPOActivity.budget_po_id == po_row.id
            ).update({BudgetPOActivity.is_active: 0})

    for po in payload.pos:
        seen_acts = set()
        for a in po.activities:
            if a.po_activity_id in seen_acts:
                return ErrorResponse(
                    code=400,
                    message=(
                        f"Duplicate po_activity_id {a.po_activity_id} for "
                        f"po_id {po.po_id}."
                    ),
                    success=False,
                )
            seen_acts.add(a.po_activity_id)

        row = pos_by_po.get(po.po_id)
        if row is None:
            row = BudgetPO(
                id=generate_random_digit_id(employees_db),
                budget_id=budget_id,
                purchase_order_id=po.po_id,
                added_by=employee_id,
                is_active=1,
            )
            db.add(row)
            db.flush()
        else:
            # Reactivate if previously soft-deleted; keep added_by intact.
            row.is_active = 1

        # Load every activity row for this PO (active + inactive) to honour
        # the `(budget_po_id, po_activity_id)` unique constraint on re-insert.
        all_acts = (
            db.query(BudgetPOActivity)
            .filter(BudgetPOActivity.budget_po_id == row.id)
            .all()
        )
        acts_by_pta: dict[int, BudgetPOActivity] = {
            a.po_activity_id: a for a in all_acts
        }
        payload_pta_ids_for_po = {a.po_activity_id for a in po.activities}

        # Soft-delete currently-active activity rows no longer in payload.
        for old in all_acts:
            if (
                old.is_active == 1
                and old.po_activity_id not in payload_pta_ids_for_po
            ):
                old.is_active = 0

        for a in po.activities:
            rate = rate_lookup[a.po_activity_id]
            per_site_total = Decimal(a.quantity) * rate
            act = acts_by_pta.get(a.po_activity_id)
            if act is not None:
                act.quantity = a.quantity
                act.rate_per_activity = rate
                act.per_site_total = per_site_total
                # Reactivate if it was a soft-deleted row.
                act.is_active = 1
            else:
                db.add(
                    BudgetPOActivity(
                        id=generate_random_digit_id(employees_db),
                        budget_po_id=row.id,
                        po_activity_id=a.po_activity_id,
                        quantity=a.quantity,
                        rate_per_activity=rate,
                        per_site_total=per_site_total,
                        added_by=employee_id,
                        is_active=1,
                    )
                )

    # ---------------- Snapshot + response ----------------
    db.flush()
    recompute_budget_snapshot(db, budget)
    db.commit()
    db.refresh(budget)

    children = fetch_budget_children(db, budget.id)
    proj_refs = fetch_projects_refs(
        db,
        po_ids={p.purchase_order_id for p in children["budget_pos"]},
        activity_ids={
            pta.activity_id
            for pta in children.get("po_type_activities_by_id", {}).values()
        },
    )
    emp_refs = fetch_employees_refs(
        employees_db,
        employee_ids=(
            {t.employee_id for t in children["site_targets"]}
            | {m.employee_id for m in children["members"]}
        ),
    )
    refs = {**proj_refs, **emp_refs}
    # Builders resolve `po_activity_id` -> activity_id / name via this map.
    refs["po_type_activities"] = children.get("po_type_activities_by_id", {})

    return SuccessResponse(
        code=200,
        message="Sites targets saved successfully.",
        data=build_site_targets_response(
            budget,
            children["site_targets"],
            children["budget_pos"],
            children["activities_by_po"],
            refs,
            members=children["members"],
            customizations=children.get("team_customizations", []),
        ),
    )
