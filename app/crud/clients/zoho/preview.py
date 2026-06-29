"""
Dry-run preview for the client Zoho sync.

GET /client/sync/zoho/preview pulls every customer from Zoho and reports
exactly what `POST /client/sync/zoho` *would* do — without writing
anything. Admin reviews the breakdown before triggering the real sync.

Categories:
  to_link          — Zoho customer matches an existing WFMS client by GST,
                     not yet linked. Real sync will UPDATE that row + fill
                     zoho_contact_id.
  already_linked   — Zoho customer + WFMS client already linked. Real sync
                     will refresh the WFMS row from Zoho.
  to_insert        — Zoho customer has no WFMS match. Real sync will INSERT.
  skip_no_gst      — Zoho customer has no GST → real sync skips it.
  skip_no_tag      — Zoho customer is missing 'Onaqt sync = yes' tag → skipped.
  conflict         — WFMS row matches by GST but is already linked to a
                     DIFFERENT zoho_contact_id. Real sync would link to
                     whichever Zoho contact is processed first — admin
                     should investigate.
  unlinked_local   — WFMS clients that have no Zoho counterpart (by GST).
                     Informational only — real sync does not delete these.
"""

from sqlalchemy.orm import Session

from app.crud.clients.zoho.client import ZohoCustomersClient
from app.crud.clients.zoho.mapper import _is_active_from_status
from app.crud.clients.zoho.sync import (
    ONAQT_SYNC_TAG_NAME,
    ONAQT_SYNC_TAG_VALUE,
    _normalize_gst,
    _should_sync_client,
)
from app.models.model import Client
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.zoho_parallel import parallel_fetch_details


def preview_client_sync_from_zoho(
    *,
    employees_db: Session,
    projects_db: Session,
):
    """
    Returns a structured breakdown of what the real sync would do.
    Reads only — never writes.
    """
    try:
        client = ZohoCustomersClient(employees_db)
    except Exception as e:
        return ErrorResponse(code=4001, message=str(e))

    to_link: list[dict] = []
    already_linked: list[dict] = []
    to_insert: list[dict] = []
    skip_no_gst: list[dict] = []
    skip_no_tag: list[dict] = []
    conflicts: list[dict] = []

    zoho_gsts_seen: set[str] = set()

    try:
        page = 1
        while True:
            list_resp = client.list_customers(page=page, per_page=200)
            contacts = list_resp.get("contacts") or []
            if not contacts:
                break

            # Parallel detail fetch — same speedup as the real sync.
            page_contact_ids = [
                c.get("contact_id") for c in contacts if c.get("contact_id")
            ]
            details_by_id = parallel_fetch_details(
                page_contact_ids, client.get_customer
            )

            for contact_id in page_contact_ids:
                detail_or_err = details_by_id.get(contact_id)
                if isinstance(detail_or_err, Exception):
                    print(
                        f"[client_sync_preview] fetch failed contact_id={contact_id}: {detail_or_err}"
                    )
                    continue
                detail = (detail_or_err or {}).get("contact") or {}
                if not detail:
                    continue

                zoho_name = (
                    detail.get("contact_name")
                    or detail.get("company_name")
                    or "Unnamed"
                )
                zoho_gst_raw = detail.get("gst_no")
                zoho_gst = _normalize_gst(zoho_gst_raw)
                zoho_is_active = _is_active_from_status(detail.get("status"))

                # Filter — reporting tag (Onaqt sync = yes)
                if not _should_sync_client(detail):
                    skip_no_tag.append(
                        {
                            "zoho_contact_id": contact_id,
                            "zoho_name": zoho_name,
                            "zoho_gst": zoho_gst or None,
                        }
                    )
                    continue

                # Filter — GST required
                if not zoho_gst:
                    skip_no_gst.append(
                        {
                            "zoho_contact_id": contact_id,
                            "zoho_name": zoho_name,
                        }
                    )
                    continue

                zoho_gsts_seen.add(zoho_gst)

                # Try id match first
                wfms_by_id = (
                    projects_db.query(Client)
                    .filter(Client.zoho_contact_id == contact_id)
                    .first()
                )
                if wfms_by_id:
                    already_linked.append(
                        {
                            "wfms_id": wfms_by_id.id,
                            "wfms_name": wfms_by_id.display_name,
                            "wfms_gst": wfms_by_id.gst_number,
                            "wfms_is_active": wfms_by_id.is_active,
                            "zoho_contact_id": contact_id,
                            "zoho_name": zoho_name,
                            "zoho_gst": zoho_gst,
                            "zoho_is_active": zoho_is_active,
                        }
                    )
                    continue

                # GST match
                wfms_by_gst = (
                    projects_db.query(Client)
                    .filter(Client.gst_number.ilike(zoho_gst))
                    .first()
                )
                if wfms_by_gst:
                    if wfms_by_gst.zoho_contact_id and wfms_by_gst.zoho_contact_id != contact_id:
                        conflicts.append(
                            {
                                "wfms_id": wfms_by_gst.id,
                                "wfms_name": wfms_by_gst.display_name,
                                "wfms_gst": wfms_by_gst.gst_number,
                                "existing_zoho_contact_id": wfms_by_gst.zoho_contact_id,
                                "new_zoho_contact_id": contact_id,
                                "new_zoho_name": zoho_name,
                                "message": "WFMS row already linked to a different Zoho contact",
                            }
                        )
                        continue
                    to_link.append(
                        {
                            "wfms_id": wfms_by_gst.id,
                            "wfms_name": wfms_by_gst.display_name,
                            "wfms_gst": wfms_by_gst.gst_number,
                            "wfms_is_active": wfms_by_gst.is_active,
                            "zoho_contact_id": contact_id,
                            "zoho_name": zoho_name,
                            "zoho_gst": zoho_gst,
                            "zoho_is_active": zoho_is_active,
                        }
                    )
                    continue

                # Truly new
                to_insert.append(
                    {
                        "zoho_contact_id": contact_id,
                        "zoho_name": zoho_name,
                        "zoho_gst": zoho_gst,
                        "zoho_is_active": zoho_is_active,
                        "zoho_state": (detail.get("billing_address") or {}).get("state")
                        or detail.get("place_of_contact"),
                    }
                )

            page_context = list_resp.get("page_context") or {}
            if not page_context.get("has_more_page"):
                break
            page += 1
    except Exception as e:
        return ErrorResponse(code=500, message=f"Preview failed: {e}")

    # WFMS rows that have no Zoho counterpart (by GST).
    # Active rows only; informational only.
    unlinked_local_rows = (
        projects_db.query(Client)
        .filter(
            Client.is_active == 1,
            Client.zoho_contact_id.is_(None),
        )
        .all()
    )
    unlinked_local = [
        {
            "wfms_id": c.id,
            "wfms_name": c.display_name,
            "wfms_gst": c.gst_number,
        }
        for c in unlinked_local_rows
        if _normalize_gst(c.gst_number) not in zoho_gsts_seen
    ]

    return SuccessResponse(
        code=200,
        message="Preview generated — no data was written.",
        data={
            "tag_filter": {
                "name": ONAQT_SYNC_TAG_NAME,
                "value": ONAQT_SYNC_TAG_VALUE,
                "note": "Only Zoho customers carrying this reporting tag are synced.",
            },
            "summary": {
                "to_link": len(to_link),
                "already_linked": len(already_linked),
                "to_insert": len(to_insert),
                "skip_no_gst": len(skip_no_gst),
                "skip_no_tag": len(skip_no_tag),
                "conflicts": len(conflicts),
                "unlinked_local": len(unlinked_local),
            },
            "to_link": to_link,
            "already_linked": already_linked,
            "to_insert": to_insert,
            "skip_no_gst": skip_no_gst,
            "skip_no_tag": skip_no_tag,
            "conflicts": conflicts,
            "unlinked_local": unlinked_local,
        },
    )
