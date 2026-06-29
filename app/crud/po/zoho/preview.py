"""
Dry-run preview for the PO Zoho sync.

GET /po/sync/zoho/preview classifies every eligible Zoho Sales Order
against current WFMS state and reports exactly what `POST /po/sync/zoho`
*would* do — without writing anything.

Categories:
  to_link          — Zoho SO matches an existing WFMS PO by po_number
                     (first-sync bridge). Real sync will UPDATE that row +
                     fill zoho_salesorder_id.
  already_linked   — Already bridged. Real sync just refreshes the header
                     and replaces the po_circle row.
  to_insert        — Zoho SO has no WFMS match. Real sync will INSERT.
  conflicts        — WFMS PO matches by po_number but is already linked to
                     a DIFFERENT zoho_salesorder_id. Investigate before sync.
  pending_client   — SO's customer is not yet linked in WFMS (run client sync first)
  pending_project  — SO's "End Customer" tag not yet linked (run project sync first)
  pending_circle   — SO's "Circle" tag doesn't match any WFMS circle code/name
  no_tag           — SO is missing the "Onaqt sync = yes" filter tag → excluded
  unlinked_local   — Active WFMS POs with no Zoho counterpart (informational only)
"""

from sqlalchemy.orm import Session

from app.crud.po.zoho.client import ZohoSalesOrdersClient
from app.crud.po.zoho.mapper import (
    LOCATION_TAG_NAME,
    ONAQT_SYNC_TAG_NAME,
    ONAQT_SYNC_TAG_VALUE,
    PROJECT_TAG_NAME,
    get_location_tag,
    get_project_tag,
    resolve_circle_id,
    resolve_client_id,
    resolve_project_id,
    should_sync_so,
)
from app.crud.po.zoho.sync import (
    DETAIL_FETCH_WORKERS,
    _build_circle_lookup,
    _build_client_lookup,
    _build_po_lookups,
    _build_project_lookup,
)
from app.models.model import PurchaseOrder
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.zoho_parallel import parallel_fetch_details


def preview_po_sync_from_zoho(
    *,
    employees_db: Session,
    projects_db: Session,
):
    """
    Read-only breakdown of what the real sync would do. Uses the same
    bulk pre-fetch + parallel detail fetch as the real sync so the
    preview runs at the same speed.
    """
    try:
        client = ZohoSalesOrdersClient(employees_db)
    except Exception as e:
        return ErrorResponse(code=4001, message=str(e))

    client_lookup = _build_client_lookup(projects_db)
    project_lookup = _build_project_lookup(projects_db)
    circle_lookup = _build_circle_lookup(projects_db)
    po_by_zoho_id, po_by_number = _build_po_lookups(projects_db)

    to_link: list[dict] = []
    already_linked: list[dict] = []
    to_insert: list[dict] = []
    conflicts: list[dict] = []
    pending_client: list[dict] = []
    pending_project: list[dict] = []
    pending_circle: list[dict] = []
    no_tag: list[dict] = []

    zoho_ids_seen: set[str] = set()

    try:
        page = 1
        while True:
            list_resp = client.list_salesorders(page=page, per_page=200)
            so_summaries = list_resp.get("salesorders") or []
            if not so_summaries:
                break

            so_ids = [
                s.get("salesorder_id") for s in so_summaries if s.get("salesorder_id")
            ]
            details_by_id = parallel_fetch_details(
                so_ids, client.get_salesorder, max_workers=DETAIL_FETCH_WORKERS
            )

            for so_id in so_ids:
                detail_or_err = details_by_id.get(so_id)
                if isinstance(detail_or_err, Exception):
                    continue
                so = (detail_or_err or {}).get("salesorder") or {}
                if not so:
                    continue

                salesorder_number = (so.get("salesorder_number") or "").strip()
                customer_name = so.get("customer_name")

                # Filter — Onaqt sync tag
                if not should_sync_so(so):
                    no_tag.append(
                        {
                            "zoho_salesorder_id": so_id,
                            "po_number": salesorder_number,
                            "customer_name": customer_name,
                            "message": (
                                f"Missing '{ONAQT_SYNC_TAG_NAME} = "
                                f"{ONAQT_SYNC_TAG_VALUE}' reporting tag."
                            ),
                        }
                    )
                    continue

                zoho_ids_seen.add(str(so_id))

                # Dependency resolution
                client_id, client_err = resolve_client_id(so, client_lookup)
                if client_err:
                    pending_client.append(
                        {
                            "zoho_salesorder_id": so_id,
                            "po_number": salesorder_number,
                            "customer_name": customer_name,
                            "zoho_customer_id": so.get("customer_id"),
                            "message": client_err,
                        }
                    )
                    continue

                project_id, project_err = resolve_project_id(so, project_lookup)
                if project_err:
                    p_tag = get_project_tag(so) or {}
                    pending_project.append(
                        {
                            "zoho_salesorder_id": so_id,
                            "po_number": salesorder_number,
                            "zoho_project_tag_option_id": p_tag.get("tag_option_id"),
                            "zoho_project_tag_option_name": p_tag.get(
                                "tag_option_name"
                            ),
                            "message": project_err,
                        }
                    )
                    continue

                circle_id, circle_err = resolve_circle_id(so, circle_lookup)
                if circle_err:
                    c_tag = get_location_tag(so) or {}
                    pending_circle.append(
                        {
                            "zoho_salesorder_id": so_id,
                            "po_number": salesorder_number,
                            "zoho_circle_tag_option_name": c_tag.get(
                                "tag_option_name"
                            ),
                            "message": circle_err,
                        }
                    )
                    continue

                # Match to existing WFMS PO
                wfms_by_id = po_by_zoho_id.get(str(so_id))
                if wfms_by_id:
                    already_linked.append(
                        {
                            "wfms_id": wfms_by_id.id,
                            "wfms_po_number": wfms_by_id.po_number,
                            "zoho_salesorder_id": so_id,
                            "po_number": salesorder_number,
                        }
                    )
                    continue

                wfms_by_number = (
                    po_by_number.get(salesorder_number.lower())
                    if salesorder_number
                    else None
                )
                if wfms_by_number:
                    if (
                        wfms_by_number.zoho_salesorder_id
                        and str(wfms_by_number.zoho_salesorder_id) != str(so_id)
                    ):
                        conflicts.append(
                            {
                                "wfms_id": wfms_by_number.id,
                                "wfms_po_number": wfms_by_number.po_number,
                                "existing_zoho_salesorder_id": (
                                    wfms_by_number.zoho_salesorder_id
                                ),
                                "new_zoho_salesorder_id": so_id,
                                "new_po_number": salesorder_number,
                                "message": (
                                    "WFMS PO already linked to a different "
                                    "Zoho Sales Order."
                                ),
                            }
                        )
                        continue
                    to_link.append(
                        {
                            "wfms_id": wfms_by_number.id,
                            "wfms_po_number": wfms_by_number.po_number,
                            "zoho_salesorder_id": so_id,
                            "po_number": salesorder_number,
                        }
                    )
                    continue

                to_insert.append(
                    {
                        "zoho_salesorder_id": so_id,
                        "po_number": salesorder_number,
                        "customer_name": customer_name,
                        "note": (
                            "Will be inserted as a new WFMS PO. Types and "
                            "activities can be assigned via "
                            "POST /po/{id}/assign-types-activities."
                        ),
                    }
                )

            page_context = list_resp.get("page_context") or {}
            if not page_context.get("has_more_page"):
                break
            page += 1
    except Exception as e:
        return ErrorResponse(code=500, message=f"Zoho fetch failed: {e}")

    # Active WFMS POs with no Zoho counterpart (informational — never deleted)
    unlinked_local_rows = (
        projects_db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.is_active == 1,
            PurchaseOrder.zoho_salesorder_id.is_(None),
        )
        .all()
    )
    unlinked_local = [
        {"wfms_id": p.id, "wfms_po_number": p.po_number}
        for p in unlinked_local_rows
        if (p.po_number or "").lower() not in {
            (po.po_number or "").lower()
            for po in (
                row for row in po_by_zoho_id.values()
            )
        }
    ]

    return SuccessResponse(
        code=200,
        message="Preview generated — no data was written.",
        data={
            "tag_filter": {
                "name": ONAQT_SYNC_TAG_NAME,
                "value": ONAQT_SYNC_TAG_VALUE,
                "note": (
                    f"Only Zoho Sales Orders with reporting tag "
                    f"'{ONAQT_SYNC_TAG_NAME} = {ONAQT_SYNC_TAG_VALUE}' "
                    f"are synced. Also required per SO: "
                    f"'{PROJECT_TAG_NAME}' and '{LOCATION_TAG_NAME}' tags."
                ),
            },
            "summary": {
                "to_link": len(to_link),
                "already_linked": len(already_linked),
                "to_insert": len(to_insert),
                "conflicts": len(conflicts),
                "pending_client": len(pending_client),
                "pending_project": len(pending_project),
                "pending_circle": len(pending_circle),
                "no_tag": len(no_tag),
                "unlinked_local": len(unlinked_local),
            },
            "to_link": to_link,
            "already_linked": already_linked,
            "to_insert": to_insert,
            "conflicts": conflicts,
            "pending_client": pending_client,
            "pending_project": pending_project,
            "pending_circle": pending_circle,
            "no_tag": no_tag,
            "unlinked_local": unlinked_local,
        },
    )
