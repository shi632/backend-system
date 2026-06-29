"""
Zoho Books → WFMS client (customer) sync orchestrator.

Behavior on click of "Sync Zoho" on the Clients page:
- Pulls every customer from Zoho Books (paginated)
- Pulls ACTIVE and INACTIVE customers (list uses filter_by=Status.All)
- Filter 1 — reporting tag "Onaqt sync = yes" must be present (matches the
  vendor pattern; ops controls which Zoho customers come in)
- Filter 2 — `gst_no` must be present (WFMS requires GST; no-GST contacts
  are skipped, counted as `skipped`, never inserted)
- For each passing customer:
    1. Try match by zoho_contact_id
    2. Else (first sync) match by normalized GST number
    3. If matched   → UPDATE that WFMS row, fill zoho_contact_id
    4. If no match  → INSERT a fresh WFMS row
  In all cases is_active MIRRORS Zoho's per-contact `status` (active → 1,
  inactive → 0), on both insert and update.
- Status-mirror sync: the old "disappeared from fetch → soft delete" pass
  is NOT run (it could wrongly deactivate a live client on a transient
  fetch failure). Inactive contacts already arrive as is_active=0.
- Logs everything to client_zoho_sync_logs (projects DB).
"""

import json
import traceback
from datetime import datetime

from sqlalchemy.orm import Session

from app.crud.clients.zoho.client import ZohoCustomersClient
from app.crud.clients.zoho.mapper import map_client_fields
from app.models.model import Client, ClientZohoSyncLog
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id
from app.utils.zoho_parallel import parallel_fetch_details


SYNC_STATUS_RUNNING = 1
SYNC_STATUS_SUCCESS = 2
SYNC_STATUS_FAILED = 3
SYNC_STATUS_PARTIAL = 4

SYNC_TYPE_FULL = 1
SYNC_TYPE_INCREMENTAL = 2

# Reporting-tag filter (matches vendor sync). Ops manages this on the Zoho
# side under Reporting Tags → "Onaqt sync".
ONAQT_SYNC_TAG_NAME = "onaqt sync"
ONAQT_SYNC_TAG_VALUE = "yes"


def _should_sync_client(zoho_contact: dict) -> bool:
    """True iff the Zoho contact carries reporting tag 'Onaqt sync = yes'."""
    tags = zoho_contact.get("tags") or zoho_contact.get("reporting_tags") or []
    for tag in tags:
        name = (tag.get("tag_name") or "").strip().lower()
        if name != ONAQT_SYNC_TAG_NAME:
            continue
        value = (tag.get("tag_option_name") or "").strip().lower()
        if value == ONAQT_SYNC_TAG_VALUE:
            return True
    return False


def _normalize_gst(gst: str | None) -> str:
    return (gst or "").strip().upper()


def _match_existing(projects_db: Session, zoho_contact_id: str, gst_number: str) -> Client | None:
    """
    1. Match by zoho_contact_id (stable after first sync).
    2. Else match by normalized GST (first-sync bridge).
    Returns None if no link can be established.
    """
    if zoho_contact_id:
        row = (
            projects_db.query(Client)
            .filter(Client.zoho_contact_id == zoho_contact_id)
            .first()
        )
        if row:
            return row
    if gst_number:
        row = (
            projects_db.query(Client)
            .filter(Client.gst_number.ilike(gst_number))
            .first()
        )
        if row:
            return row
    return None


def _create_log(
    projects_db: Session,
    employees_db: Session,
    sync_type: int,
    triggered_by: int,
) -> ClientZohoSyncLog:
    log = ClientZohoSyncLog(
        id=generate_random_digit_id(employees_db),
        sync_type=sync_type,
        triggered_by=triggered_by,
        status=SYNC_STATUS_RUNNING,
    )
    projects_db.add(log)
    projects_db.commit()
    projects_db.refresh(log)
    return log


def _close_log(
    projects_db: Session,
    log: ClientZohoSyncLog,
    *,
    status: int,
    fetched: int,
    created: int,
    updated: int,
    skipped: int,
    failed: int,
    error_message: str | None = None,
    error_payload: str | None = None,
):
    log.status = status
    log.completed_at = datetime.utcnow()
    log.clients_fetched = fetched
    log.clients_created = created
    log.clients_updated = updated
    log.clients_skipped = skipped
    log.clients_failed = failed
    log.error_message = error_message
    log.error_payload = error_payload
    projects_db.commit()


def _upsert_one(
    projects_db: Session,
    employees_db: Session,
    zoho_contact: dict,
    *,
    current_user: dict,
) -> str:
    """
    Upsert one client. Returns 'created' or 'updated'. Caller has already
    validated the GST filter. New row IDs come from the employees DB
    global_ids table.
    """
    fields = map_client_fields(zoho_contact)
    fields["gst_number"] = _normalize_gst(fields["gst_number"])
    zoho_contact_id = fields["zoho_contact_id"]

    existing = _match_existing(projects_db, zoho_contact_id, fields["gst_number"])

    if existing:
        # Zoho is the source of truth for status now — is_active (in fields)
        # mirrors Zoho's per-contact status. A contact flipped to inactive in
        # Zoho flips the WFMS client to is_active=0; reactivated → back to 1.
        # No force-reactivate.
        for col, val in fields.items():
            setattr(existing, col, val)
        projects_db.flush()
        return "updated"

    new_client = Client(
        id=generate_random_digit_id(employees_db),
        added_by=current_user["employee_id"],
        **fields,  # includes is_active mirroring Zoho's status
    )
    projects_db.add(new_client)
    projects_db.flush()
    return "created"


def _soft_delete_missing(projects_db: Session, zoho_ids_seen: set[str]) -> int:
    """
    Soft-delete clients linked to Zoho whose contact_id is no longer in the
    fetch. WFMS-only rows (zoho_contact_id IS NULL) are NEVER touched.
    Only called on full sync.
    """
    if not zoho_ids_seen:
        return 0
    result = (
        projects_db.query(Client)
        .filter(
            Client.zoho_contact_id.isnot(None),
            Client.zoho_contact_id.notin_(zoho_ids_seen),
            Client.is_active == 1,
        )
        .update({"is_active": 0}, synchronize_session=False)
    )
    projects_db.commit()
    return result or 0


def sync_clients_from_zoho(
    *,
    employees_db: Session,
    projects_db: Session,
    current_user: dict,
    sync_type: str = "full",
):
    """
    Main entry for POST /client/sync/zoho.
    sync_type: 'full' (default) | 'incremental' (skips soft-delete pass).
    """
    sync_type_int = (
        SYNC_TYPE_INCREMENTAL if sync_type == "incremental" else SYNC_TYPE_FULL
    )

    log = _create_log(
        projects_db,
        employees_db,
        sync_type=sync_type_int,
        triggered_by=current_user["employee_id"],
    )

    fetched = created = updated = skipped = failed = 0
    zoho_ids_seen: set[str] = set()

    try:
        client = ZohoCustomersClient(employees_db)
    except Exception as e:
        _close_log(
            projects_db,
            log,
            status=SYNC_STATUS_FAILED,
            fetched=0,
            created=0,
            updated=0,
            skipped=0,
            failed=0,
            error_message=str(e),
        )
        return ErrorResponse(code=4001, message=str(e))

    try:
        page = 1
        while True:
            list_resp = client.list_customers(page=page, per_page=200)
            contacts = list_resp.get("contacts") or []
            if not contacts:
                break

            # Parallel detail fetch — list endpoint doesn't include
            # reporting_tags / gst_no in full form. 4 workers, sequential DB writes.
            page_contact_ids = [
                c.get("contact_id") for c in contacts if c.get("contact_id")
            ]
            details_by_id = parallel_fetch_details(
                page_contact_ids, client.get_customer
            )

            for contact_id in page_contact_ids:
                detail_or_err = details_by_id.get(contact_id)
                if isinstance(detail_or_err, Exception):
                    failed += 1
                    print(
                        f"[client_zoho_sync] detail fetch failed contact_id={contact_id}: {detail_or_err}"
                    )
                    continue

                detail = (detail_or_err or {}).get("contact") or {}
                if not detail:
                    continue

                # Filter 1 — reporting tag (Onaqt sync = yes)
                if not _should_sync_client(detail):
                    skipped += 1
                    continue

                # Filter 2 — GST required (WFMS column is NOT NULL)
                if not _normalize_gst(detail.get("gst_no")):
                    skipped += 1
                    continue

                try:
                    fetched += 1
                    zoho_ids_seen.add(contact_id)

                    outcome = _upsert_one(
                        projects_db, employees_db, detail, current_user=current_user
                    )
                    projects_db.commit()
                    if outcome == "created":
                        created += 1
                    else:
                        updated += 1
                except Exception as e:
                    projects_db.rollback()
                    failed += 1
                    print(f"[client_zoho_sync] Failed contact_id={contact_id}: {e}")

            page_context = list_resp.get("page_context") or {}
            if not page_context.get("has_more_page"):
                break
            page += 1

        # STATUS-MIRROR SYNC — client status is driven purely by Zoho's
        # per-contact `status` field (mirrored onto is_active in _upsert_one),
        # now that list_customers fetches inactive contacts too. The old
        # "disappeared from fetch → soft delete" pass is intentionally NOT
        # called: it would wrongly deactivate a live client on a transient
        # detail-fetch failure (the vendor-sync production incident), and an
        # inactive Zoho contact already arrives as is_active=0 anyway.
        # _soft_delete_missing is kept for a future EXPLICIT cleanup action.
        deleted = 0

        final_status = SYNC_STATUS_PARTIAL if failed > 0 else SYNC_STATUS_SUCCESS
        _close_log(
            projects_db,
            log,
            status=final_status,
            fetched=fetched,
            created=created,
            updated=updated,
            skipped=skipped,
            failed=failed,
        )

        return SuccessResponse(
            code=200,
            message=(
                f"Sync completed. Fetched={fetched}, Created={created}, "
                f"Updated={updated}, Skipped={skipped}, Failed={failed}, "
                f"SoftDeleted={deleted}."
            ),
            data={
                "log_id": log.id,
                "fetched": fetched,
                "created": created,
                "updated": updated,
                "skipped": skipped,
                "failed": failed,
                "soft_deleted": deleted,
                "status": final_status,
                "started_at": log.started_at,
                "completed_at": log.completed_at,
            },
        )

    except Exception as e:
        projects_db.rollback()
        _close_log(
            projects_db,
            log,
            status=SYNC_STATUS_FAILED,
            fetched=fetched,
            created=created,
            updated=updated,
            skipped=skipped,
            failed=failed,
            error_message=str(e),
            error_payload=json.dumps({"traceback": traceback.format_exc()}),
        )
        return ErrorResponse(code=500, message=f"Sync failed: {e}")


def get_latest_sync_status(projects_db: Session):
    """For the 'Last sync 2h ago' tile on the Clients page."""
    log = (
        projects_db.query(ClientZohoSyncLog)
        .order_by(ClientZohoSyncLog.id.desc())
        .first()
    )
    if not log:
        return SuccessResponse(
            code=200,
            message="No client sync has run yet.",
            data={"has_synced": False},
        )
    return SuccessResponse(
        code=200,
        message="Latest client sync status.",
        data={
            "has_synced": True,
            "log_id": log.id,
            "sync_type": log.sync_type,
            "status": log.status,
            "started_at": log.started_at,
            "completed_at": log.completed_at,
            "clients_fetched": log.clients_fetched,
            "clients_created": log.clients_created,
            "clients_updated": log.clients_updated,
            "clients_skipped": log.clients_skipped,
            "clients_failed": log.clients_failed,
            "error_message": log.error_message,
        },
    )
