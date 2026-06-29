"""
Vendor work assignment — mirrors app/crud/work/work_assignment.py checks 1:1
(same order, same logic), but returns the response in the per-PO
{ successful: [...], failed: [...] } shape grouped by vendor → site → type.

Order of checks (identical to employee assign_work):
  1. Client / Project / Circle / PO existence  (request-level → request_error)
  2. PO quantity gate                          (request-level → request_error)
  3. Circle ↔ project association              (request-level → request_error)
  4. Site ↔ project association                (recorded at site level)
  5. Per-vendor → per-site → per-type → per-activity:
       - existence checks
       - find-or-create WorkSite / WorkSiteActivity
       - duplicate-assignment check
       - insert VendorWorkAssignment at PENDING_ACCEPTANCE

Returns:
  data = [
    {
      po_id, po_number,
      successful: [ { vendor_id, sites: [{site_id, status:"success", types:[{type_id, status:"success"}]}] } ],
      failed:     [ { vendor_id, sites: [{site_id, status, types:[{type_id, status, reason?}]}] } ],
      request_error?: "<str>"   # only when the whole request was rejected before per-vendor processing
    }, ...
  ]
"""

from typing import List

from sqlalchemy.orm import Session

from app.crud.vendors.work_operations.constants import VendorWorkStatus
from app.models.model import (
    Activity,
    Circle,
    Client,
    Project,
    ProjectCircle,
    ProjectSite,
    PurchaseOrder,
    Site,
    Type,
    Vendor,
    VendorWorkAssignment,
    WorkSite,
    WorkSiteActivity,
)
from app.schemas.vendors import VendorAssignWorkRequest
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


# ── Tracker helpers ──────────────────────────────────────────────────────


def _ensure_vendor(tracker: dict, vendor_id: int) -> dict:
    return tracker.setdefault(
        vendor_id, {"sites": {}, "has_failure": False, "first_reason": None}
    )


def _ensure_site(vendor_entry: dict, site_id: int) -> dict:
    return vendor_entry["sites"].setdefault(
        site_id, {"types": {}, "has_failure": False, "reason": None}
    )


def _ensure_type(site_entry: dict, type_id: int) -> dict:
    return site_entry["types"].setdefault(
        type_id, {"status": "success", "reason": None}
    )


def _record_type_success(tracker, vendor_id, site_id, type_id):
    v = _ensure_vendor(tracker, vendor_id)
    s = _ensure_site(v, site_id)
    t = _ensure_type(s, type_id)
    # If already flagged failed by an earlier activity under same type, keep failed.
    if t["status"] != "failed":
        t["status"] = "success"


def _record_type_failure(tracker, vendor_id, site_id, type_id, reason):
    v = _ensure_vendor(tracker, vendor_id)
    s = _ensure_site(v, site_id)
    t = _ensure_type(s, type_id)
    t["status"] = "failed"
    if t["reason"] is None:
        t["reason"] = reason
    s["has_failure"] = True
    v["has_failure"] = True
    if v["first_reason"] is None:
        v["first_reason"] = reason


def _record_site_failure(tracker, vendor_id, site_id, reason):
    """Site-level rejection (e.g. site not found / not in project). No types recorded."""
    v = _ensure_vendor(tracker, vendor_id)
    s = _ensure_site(v, site_id)
    s["has_failure"] = True
    if s["reason"] is None:
        s["reason"] = reason
    v["has_failure"] = True
    if v["first_reason"] is None:
        v["first_reason"] = reason


def _record_vendor_failure(tracker, vendor_id, reason):
    """Vendor-level rejection (vendor not found). No sites/types."""
    v = _ensure_vendor(tracker, vendor_id)
    v["has_failure"] = True
    if v["first_reason"] is None:
        v["first_reason"] = reason


def _serialize_po_block(
    po_id: int, po_number: str, tracker: dict, request_error: str = None
) -> dict:
    """
    Transform the tracker into the per-PO response block.

    `reason` is surfaced ONLY at the type level (lowest granularity).
    Falls back to site level when there are no types, and to vendor level
    when there are no sites — so no information is ever lost, but reasons
    are never duplicated up the tree.
    """
    successful = []
    failed = []
    for vendor_id, v in tracker.items():
        sites_arr = []
        for site_id, s in v["sites"].items():
            types_arr = []
            for type_id, t in s["types"].items():
                entry = {"type_id": type_id, "status": t["status"]}
                if t["status"] == "failed" and t["reason"]:
                    entry["reason"] = t["reason"]
                types_arr.append(entry)
            site_entry = {
                "site_id": site_id,
                "status": "failed" if s["has_failure"] else "success",
                "types": types_arr,
            }
            if s["has_failure"] and not types_arr and s["reason"]:
                site_entry["reason"] = s["reason"]
            sites_arr.append(site_entry)

        block = {"vendor_id": vendor_id, "sites": sites_arr}
        if v["has_failure"]:
            if not sites_arr and v["first_reason"]:
                block["reason"] = v["first_reason"]
            failed.append(block)
        else:
            successful.append(block)

    out = {
        "po_id": po_id,
        "po_number": po_number,
        "successful": successful,
        "failed": failed,
    }
    if request_error:
        out["request_error"] = request_error
    return out


# ── Main function ────────────────────────────────────────────────────────


def assign_vendor_work(
    *,
    payload: List[VendorAssignWorkRequest],
    employees_db: Session,
    projects_db: Session,
    attendance_db: Session,
    current_user,
    default_status=None,
):
    # Collect all unique IDs across all requests for batch fetches
    all_vendor_ids = []
    all_site_ids = set()
    all_type_ids = set()
    all_activity_ids = set()
    for req in payload:
        all_vendor_ids.extend([v.id for v in req.vendor])
        all_site_ids.update(site.id for v in req.vendor for site in v.site)
        all_type_ids.update(type.id for v in req.vendor for type in v.type)
        all_activity_ids.update(
            act.id for v in req.vendor for type in v.type for act in type.activity
        )
    vendor_ids = list(set(all_vendor_ids))
    site_ids = all_site_ids

    vendors_map = {
        v.id: v
        for v in employees_db.query(Vendor)
        .filter(Vendor.id.in_(vendor_ids), Vendor.is_active == 1)
        .all()
    }
    sites_map = {
        s.id: s
        for s in projects_db.query(Site)
        .filter(Site.id.in_(site_ids), Site.is_active == 1)
        .all()
    }
    types_map = {
        t.id: t
        for t in projects_db.query(Type)
        .filter(Type.id.in_(all_type_ids), Type.is_active == 1)
        .all()
    }
    activities_map = {
        a.id: a
        for a in projects_db.query(Activity)
        .filter(Activity.id.in_(all_activity_ids), Activity.is_active == 1)
        .all()
    }

    po_blocks = []  # one entry per request
    total_success = 0
    total_failed = 0

    for req in payload:
        tracker: dict = {}

        # ── 1. Client / Project / Circle / PO existence ──
        client = (
            projects_db.query(Client)
            .filter(Client.id == req.client_id, Client.is_active == 1)
            .first()
        )
        if not client:
            po_blocks.append(
                _serialize_po_block(
                    req.po_id, "", tracker,
                    request_error="Client with the given ID does not exist.",
                )
            )
            total_failed += 1
            continue

        project = (
            projects_db.query(Project)
            .filter(Project.id == req.project_id, Project.is_active == 1)
            .first()
        )
        if not project:
            po_blocks.append(
                _serialize_po_block(
                    req.po_id, "", tracker,
                    request_error="Project with the given ID does not exist.",
                )
            )
            total_failed += 1
            continue

        circle = (
            projects_db.query(Circle)
            .filter(Circle.id == req.circle_id, Circle.is_active == 1)
            .first()
        )
        if not circle:
            po_blocks.append(
                _serialize_po_block(
                    req.po_id, "", tracker,
                    request_error="Circle with the given ID does not exist.",
                )
            )
            total_failed += 1
            continue

        po = (
            projects_db.query(PurchaseOrder)
            .filter(
                PurchaseOrder.id == req.po_id,
                PurchaseOrder.project_id == req.project_id,
                PurchaseOrder.client_id == req.client_id,
            )
            .first()
        )
        if not po:
            po_blocks.append(
                _serialize_po_block(
                    req.po_id, "", tracker,
                    request_error="PO does not exist for the given project and client.",
                )
            )
            total_failed += 1
            continue

        # ── 2. PO quantity gate (mirrors employee — strict, request-level reject) ──
        if po.quantity is not None:
            existing_po_site_ids = {
                row.site_id
                for row in attendance_db.query(WorkSite.site_id)
                .filter(WorkSite.purchase_order_id == req.po_id)
                .all()
            }
            requested_site_ids = {
                site.id for v in req.vendor for site in v.site
            }
            combined_site_ids = existing_po_site_ids | requested_site_ids
            if len(combined_site_ids) > po.quantity:
                new_site_ids = requested_site_ids - existing_po_site_ids
                reason = (
                    f"PO {po.po_number} allows assignment on {po.quantity} "
                    f"unique site(s). Already assigned: {len(existing_po_site_ids)}, "
                    f"new sites in request: {len(new_site_ids)}, "
                    f"which exceeds the allowed quantity."
                )
                po_blocks.append(
                    _serialize_po_block(
                        req.po_id, po.po_number, tracker, request_error=reason
                    )
                )
                total_failed += 1
                continue

        # ── 3. Project ↔ circle / site association ──
        project_circle_ids = {
            row.circle_id
            for row in projects_db.query(ProjectCircle)
            .filter(
                ProjectCircle.project_id == req.project_id,
                ProjectCircle.is_active == 1,
            )
            .all()
        }
        project_site_ids = {
            row.site_id
            for row in projects_db.query(ProjectSite)
            .filter(
                ProjectSite.project_id == req.project_id,
                ProjectSite.is_active == 1,
            )
            .all()
        }

        if req.circle_id not in project_circle_ids:
            po_blocks.append(
                _serialize_po_block(
                    req.po_id, po.po_number, tracker,
                    request_error=f"Circle {req.circle_id} is not associated with the project.",
                )
            )
            total_failed += 1
            continue

        # Preload existing rows for this PO (shared with employee work)
        existing_work_sites = {
            (ws.purchase_order_id, ws.site_id): ws
            for ws in attendance_db.query(WorkSite)
            .filter(
                WorkSite.purchase_order_id == req.po_id, WorkSite.site_id.in_(site_ids)
            )
            .all()
        }
        existing_work_site_activities = {
            (wsa.work_site_id, wsa.type_id, wsa.activity_id): wsa
            for wsa in attendance_db.query(WorkSiteActivity)
            .filter(
                WorkSiteActivity.work_site_id.in_(
                    [ws.id for ws in existing_work_sites.values()]
                ),
            )
            .all()
        }
        existing_vendor_assignments = {
            (vwa.vendor_id, vwa.work_site_activity_id, vwa.work_site_id): vwa
            for vwa in attendance_db.query(VendorWorkAssignment)
            .filter(
                VendorWorkAssignment.vendor_id.in_(vendor_ids),
                VendorWorkAssignment.work_site_id.in_(
                    [ws.id for ws in existing_work_sites.values()]
                ),
            )
            .all()
        }

        # ── 4 & 5. Per-vendor processing ──
        for v in req.vendor:
            vendor = vendors_map.get(v.id)
            if not vendor:
                _record_vendor_failure(
                    tracker, v.id, f"Vendor with ID {v.id} does not exist."
                )
                total_failed += 1
                continue

            for site in v.site:
                site_db = sites_map.get(site.id)
                if not site_db:
                    _record_site_failure(
                        tracker, v.id, site.id,
                        f"Site with ID {site.id} does not exist.",
                    )
                    total_failed += 1
                    continue

                if site.id not in project_site_ids:
                    _record_site_failure(
                        tracker, v.id, site.id,
                        f"Site {site.id} is not associated with the project.",
                    )
                    total_failed += 1
                    continue

                # Find-or-create WorkSite (shared scope)
                work_site = existing_work_sites.get((req.po_id, site.id))
                if not work_site:
                    work_site_id = generate_random_digit_id(employees_db)
                    work_site = WorkSite(
                        id=work_site_id,
                        purchase_order_id=req.po_id,
                        project_id=req.project_id,
                        circle_id=req.circle_id,
                        site_id=site.id,
                        status=1,
                    )
                    attendance_db.add(work_site)
                    attendance_db.flush()
                    existing_work_sites[(req.po_id, site.id)] = work_site
                else:
                    work_site_id = work_site.id

                for type in v.type:
                    type_db = types_map.get(type.id)
                    if not type_db:
                        _record_type_failure(
                            tracker, v.id, site.id, type.id,
                            f"Type with ID {type.id} does not exist.",
                        )
                        total_failed += 1
                        continue

                    for activity in type.activity:
                        activity_db = activities_map.get(activity.id)
                        if not activity_db:
                            _record_type_failure(
                                tracker, v.id, site.id, type.id,
                                f"Activity with ID {activity.id} does not exist.",
                            )
                            total_failed += 1
                            continue

                        # Find-or-create WorkSiteActivity
                        work_site_activity = existing_work_site_activities.get(
                            (work_site_id, type.id, activity.id)
                        )
                        if not work_site_activity:
                            work_site_activity_id = generate_random_digit_id(
                                employees_db
                            )
                            work_site_activity = WorkSiteActivity(
                                id=work_site_activity_id,
                                work_site_id=work_site_id,
                                type_id=type.id,
                                activity_id=activity.id,
                                status=1,
                            )
                            attendance_db.add(work_site_activity)
                            attendance_db.flush()
                            existing_work_site_activities[
                                (work_site_id, type.id, activity.id)
                            ] = work_site_activity
                        else:
                            work_site_activity_id = work_site_activity.id

                        # Duplicate-assignment check
                        assign_key = (v.id, work_site_activity_id, work_site_id)
                        if assign_key in existing_vendor_assignments:
                            _record_type_failure(
                                tracker, v.id, site.id, type.id,
                                (
                                    f"Work already assigned to {vendor.display_name} "
                                    f"at {site_db.name} for {type_db.name} - {activity_db.name}."
                                ),
                            )
                            total_failed += 1
                            continue

                        # Vendor flow is linear — always PENDING_ACCEPTANCE.
                        assign_status = (
                            default_status
                            if default_status is not None
                            else VendorWorkStatus.PENDING_ACCEPTANCE
                        )
                        new_assign = VendorWorkAssignment(
                            id=generate_random_digit_id(employees_db),
                            vendor_id=v.id,
                            work_site_activity_id=work_site_activity_id,
                            work_site_id=work_site_id,
                            status=assign_status,
                            assigned_by=current_user["employee_id"],
                            accepted_at=None,
                        )
                        attendance_db.add(new_assign)
                        existing_vendor_assignments[assign_key] = new_assign

                        _record_type_success(tracker, v.id, site.id, type.id)
                        total_success += 1

        po_blocks.append(_serialize_po_block(req.po_id, po.po_number, tracker))

    attendance_db.commit()

    has_any_success = total_success > 0
    has_any_failure = total_failed > 0 or any(
        blk.get("request_error") or blk.get("failed") for blk in po_blocks
    )

    if not has_any_success and has_any_failure:
        return ErrorResponse(
            code=400, message="No assignments were created.", data=po_blocks
        )
    if has_any_success and has_any_failure:
        message = "Partial assignment completed."
    else:
        message = "Assignment process completed."

    return SuccessResponse(
        code=200,
        message=message,
        data=po_blocks,
        success=not has_any_failure,
    )
