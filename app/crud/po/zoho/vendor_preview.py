"""
Dry-run preview for the vendor PO Zoho sync.

GET /po/vendor/sync/zoho/preview classifies every eligible Zoho Purchase
Order against current WFMS state and reports exactly what
`POST /po/vendor/sync/zoho` *would* do — without writing anything.

Categories:
  to_link          — Zoho PO matches an existing WFMS vendor PO by po_number
                     (first-sync bridge). Real sync will UPDATE + fill
                     zoho_purchaseorder_id.
  already_linked   — Already bridged. Real sync just refreshes header + circle.
  to_insert        — Zoho PO has no WFMS match. Real sync will INSERT.
  conflicts        — WFMS vendor PO matches by po_number but is already linked
                     to a DIFFERENT zoho_purchaseorder_id.
  pending_vendor   — PO's vendor is not yet linked in WFMS (run vendor sync first)
  pending_project  — PO's "End Customer" tag not yet linked (run project sync first)
  pending_circle   — PO's "Circle" tag doesn't match any WFMS circle code/name
  no_tag           — PO is missing the "Onaqt sync = yes" filter tag → excluded
  unlinked_local   — Active WFMS vendor POs with no Zoho counterpart (informational only)
"""

from sqlalchemy.orm import Session

from app.crud.po.zoho.mapper import (
    LOCATION_TAG_NAME,
    ONAQT_SYNC_TAG_NAME,
    ONAQT_SYNC_TAG_VALUE,
    PROJECT_TAG_NAME,
    get_location_tag,
    get_project_tag,
    resolve_circle_id,
    resolve_project_id,
    resolve_vendor_id,
    should_sync_so,
)
from app.crud.po.zoho.sync import (
    DETAIL_FETCH_WORKERS,
    _build_circle_lookup,
    _build_project_lookup,
)
from app.crud.po.zoho.vendor_client import ZohoPurchaseOrdersClient
from app.crud.po.zoho.vendor_sync import (
    _build_vendor_lookup,
    _build_vendor_po_lookups,
)
from app.models.model import PurchaseOrder
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.zoho_parallel import parallel_fetch_details


def preview_vendor_po_sync_from_zoho(
    *,
    employees_db: Session,
    projects_db: Session,
):
    """
    Read-only breakdown of what the real vendor PO sync would do. Uses
    the same bulk pre-fetch + parallel detail fetch as the real sync so
    the preview runs at the same speed.
    """
    try:
        client = ZohoPurchaseOrdersClient(employees_db)
    except Exception as e:
        return ErrorResponse(code=4001, message=str(e))

    vendor_lookup = _build_vendor_lookup(employees_db)
    project_lookup = _build_project_lookup(projects_db)
    circle_lookup = _build_circle_lookup(projects_db)
    po_by_zoho_id, po_by_number = _build_vendor_po_lookups(projects_db)

    to_link: list[dict] = []
    already_linked: list[dict] = []
    to_insert: list[dict] = []
    conflicts: list[dict] = []
    pending_vendor: list[dict] = []
    pending_project: list[dict] = []
    pending_circle: list[dict] = []
    no_tag: list[dict] = []

    try:
        page = 1
        while True:
            list_resp = client.list_purchaseorders(page=page, per_page=200)
            po_summaries = list_resp.get("purchaseorders") or []
            if not po_summaries:
                break

            po_ids = [
                p.get("purchaseorder_id")
                for p in po_summaries
                if p.get("purchaseorder_id")
            ]
            details_by_id = parallel_fetch_details(
                po_ids, client.get_purchaseorder, max_workers=DETAIL_FETCH_WORKERS
            )

            for po_id in po_ids:
                detail_or_err = details_by_id.get(po_id)
                if isinstance(detail_or_err, Exception):
                    continue
                po = (detail_or_err or {}).get("purchaseorder") or {}
                if not po:
                    continue

                purchaseorder_number = (po.get("purchaseorder_number") or "").strip()
                vendor_name = po.get("vendor_name")

                # Filter — Onaqt sync tag
                if not should_sync_so(po):
                    no_tag.append(
                        {
                            "zoho_purchaseorder_id": po_id,
                            "po_number": purchaseorder_number,
                            "vendor_name": vendor_name,
                            "message": (
                                f"Missing '{ONAQT_SYNC_TAG_NAME} = "
                                f"{ONAQT_SYNC_TAG_VALUE}' reporting tag."
                            ),
                        }
                    )
                    continue

                # Dependency resolution
                vendor_id, vendor_err = resolve_vendor_id(po, vendor_lookup)
                if vendor_err:
                    pending_vendor.append(
                        {
                            "zoho_purchaseorder_id": po_id,
                            "po_number": purchaseorder_number,
                            "vendor_name": vendor_name,
                            "zoho_vendor_id": po.get("vendor_id"),
                            "message": vendor_err,
                        }
                    )
                    continue

                project_id, project_err = resolve_project_id(po, project_lookup)
                if project_err:
                    p_tag = get_project_tag(po) or {}
                    pending_project.append(
                        {
                            "zoho_purchaseorder_id": po_id,
                            "po_number": purchaseorder_number,
                            "zoho_project_tag_option_id": p_tag.get("tag_option_id"),
                            "zoho_project_tag_option_name": p_tag.get(
                                "tag_option_name"
                            ),
                            "message": project_err,
                        }
                    )
                    continue

                circle_id, circle_err = resolve_circle_id(po, circle_lookup)
                if circle_err:
                    c_tag = get_location_tag(po) or {}
                    pending_circle.append(
                        {
                            "zoho_purchaseorder_id": po_id,
                            "po_number": purchaseorder_number,
                            "zoho_circle_tag_option_name": c_tag.get(
                                "tag_option_name"
                            ),
                            "message": circle_err,
                        }
                    )
                    continue

                # Match to existing WFMS vendor PO
                wfms_by_id = po_by_zoho_id.get(str(po_id))
                if wfms_by_id:
                    already_linked.append(
                        {
                            "wfms_id": wfms_by_id.id,
                            "wfms_po_number": wfms_by_id.po_number,
                            "wfms_vendor_id": wfms_by_id.vendor_id,
                            "zoho_purchaseorder_id": po_id,
                            "po_number": purchaseorder_number,
                        }
                    )
                    continue

                wfms_by_number = (
                    po_by_number.get(purchaseorder_number.lower())
                    if purchaseorder_number
                    else None
                )
                if wfms_by_number:
                    if (
                        wfms_by_number.zoho_purchaseorder_id
                        and str(wfms_by_number.zoho_purchaseorder_id) != str(po_id)
                    ):
                        conflicts.append(
                            {
                                "wfms_id": wfms_by_number.id,
                                "wfms_po_number": wfms_by_number.po_number,
                                "existing_zoho_purchaseorder_id": (
                                    wfms_by_number.zoho_purchaseorder_id
                                ),
                                "new_zoho_purchaseorder_id": po_id,
                                "new_po_number": purchaseorder_number,
                                "message": (
                                    "WFMS vendor PO already linked to a different "
                                    "Zoho Purchase Order."
                                ),
                            }
                        )
                        continue
                    to_link.append(
                        {
                            "wfms_id": wfms_by_number.id,
                            "wfms_po_number": wfms_by_number.po_number,
                            "zoho_purchaseorder_id": po_id,
                            "po_number": purchaseorder_number,
                        }
                    )
                    continue

                to_insert.append(
                    {
                        "zoho_purchaseorder_id": po_id,
                        "po_number": purchaseorder_number,
                        "vendor_name": vendor_name,
                        "note": (
                            "Will be inserted as a new WFMS vendor PO. Types "
                            "and activities can be assigned via "
                            "POST /po/{id}/assign-types-activities (vendor-side "
                            "amounts)."
                        ),
                    }
                )

            page_context = list_resp.get("page_context") or {}
            if not page_context.get("has_more_page"):
                break
            page += 1
    except Exception as e:
        return ErrorResponse(code=500, message=f"Zoho fetch failed: {e}")

    # Active WFMS vendor POs with no Zoho counterpart (informational)
    unlinked_local_rows = (
        projects_db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.is_active == 1,
            PurchaseOrder.vendor_id.isnot(None),
            PurchaseOrder.zoho_purchaseorder_id.is_(None),
        )
        .all()
    )
    unlinked_local = [
        {
            "wfms_id": p.id,
            "wfms_po_number": p.po_number,
            "wfms_vendor_id": p.vendor_id,
        }
        for p in unlinked_local_rows
    ]

    return SuccessResponse(
        code=200,
        message="Preview generated — no data was written.",
        data={
            "tag_filter": {
                "name": ONAQT_SYNC_TAG_NAME,
                "value": ONAQT_SYNC_TAG_VALUE,
                "note": (
                    f"Only Zoho Purchase Orders with reporting tag "
                    f"'{ONAQT_SYNC_TAG_NAME} = {ONAQT_SYNC_TAG_VALUE}' "
                    f"are synced. Also required per PO: vendor (header field), "
                    f"'{PROJECT_TAG_NAME}' tag, '{LOCATION_TAG_NAME}' tag."
                ),
            },
            "summary": {
                "to_link": len(to_link),
                "already_linked": len(already_linked),
                "to_insert": len(to_insert),
                "conflicts": len(conflicts),
                "pending_vendor": len(pending_vendor),
                "pending_project": len(pending_project),
                "pending_circle": len(pending_circle),
                "no_tag": len(no_tag),
                "unlinked_local": len(unlinked_local),
            },
            "to_link": to_link,
            "already_linked": already_linked,
            "to_insert": to_insert,
            "conflicts": conflicts,
            "pending_vendor": pending_vendor,
            "pending_project": pending_project,
            "pending_circle": pending_circle,
            "no_tag": no_tag,
            "unlinked_local": unlinked_local,
        },
    )
