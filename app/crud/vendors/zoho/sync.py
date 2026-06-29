"""
Zoho Books → our DB vendor sync orchestrator.

Behavior on click of "Sync Zoho":
- Pulls all vendors from Zoho Books (paginated)
- For each vendor: upsert by zoho_contact_id
  - If exists  → UPDATE identity/tax/financial fields (NEVER touch
                  vendor_type_id or status — those are our overlay)
  - If new     → INSERT with a fresh vendor_code (VND-001, VND-002, ...)
- Replaces nested rows: contact_persons, addresses, bank_accounts (delete + insert)
- Vendors that exist locally but are NO LONGER in Zoho → is_active=0 (soft delete)
- Logs everything to vendor_zoho_sync_logs
"""

import json
import traceback
from datetime import datetime

from sqlalchemy.orm import Session

from app.crud.vendors.zoho.client import ZohoBooksClient
from app.crud.vendors.zoho.mapper import (
    map_addresses,
    map_bank_accounts,
    map_contact_persons,
    map_vendor_fields,
)
from app.models.model import (
    Vendor,
    VendorAddress,
    VendorBankAccount,
    VendorContactPerson,
    VendorZohoSyncLog,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id, generate_vendor_code
from app.utils.zoho_parallel import parallel_fetch_details


# Sync log status mapping (mirrors model comment)
SYNC_STATUS_RUNNING = 1
SYNC_STATUS_SUCCESS = 2
SYNC_STATUS_FAILED = 3
SYNC_STATUS_PARTIAL = 4

# Sync type mapping
SYNC_TYPE_FULL = 1
SYNC_TYPE_INCREMENTAL = 2
SYNC_TYPE_SINGLE = 3
SYNC_TYPE_WEBHOOK = 4

# Reporting tag filter — only vendors with this tag set to "yes" are synced.
# Ops manages this on the Zoho side under Reporting Tags → "Onaqt sync".
ONAQT_SYNC_TAG_NAME = "onaqt sync"
ONAQT_SYNC_TAG_VALUE = "yes"


def _should_sync_vendor(zoho_contact: dict) -> bool:
    """
    Returns True only if the vendor has the reporting tag "Onaqt sync" with
    option value "yes" (case-insensitive). Anything else → don't import.
    """
    tags = zoho_contact.get("tags") or zoho_contact.get("reporting_tags") or []
    for tag in tags:
        name = (tag.get("tag_name") or "").strip().lower()
        if name != ONAQT_SYNC_TAG_NAME:
            continue
        value = (tag.get("tag_option_name") or "").strip().lower()
        if value == ONAQT_SYNC_TAG_VALUE:
            return True
    return False


def _create_log(employees_db: Session, sync_type: int, triggered_by: int) -> VendorZohoSyncLog:
    log = VendorZohoSyncLog(
        id=generate_random_digit_id(employees_db),
        sync_type=sync_type,
        triggered_by=triggered_by,
        status=SYNC_STATUS_RUNNING,
    )
    employees_db.add(log)
    employees_db.commit()
    employees_db.refresh(log)
    return log


def _close_log(
    employees_db: Session,
    log: VendorZohoSyncLog,
    *,
    status: int,
    fetched: int,
    created: int,
    updated: int,
    failed: int,
    error_message: str | None = None,
    error_payload: str | None = None,
):
    log.status = status
    log.completed_at = datetime.utcnow()
    log.vendors_fetched = fetched
    log.vendors_created = created
    log.vendors_updated = updated
    log.vendors_failed = failed
    log.error_message = error_message
    log.error_payload = error_payload
    employees_db.commit()


def _replace_children(employees_db: Session, vendor_id: int, model_cls, rows: list[dict]):
    """
    Wipe existing child rows for this vendor and re-insert from Zoho's payload.
    Simple and idempotent — Zoho is the source of truth for these arrays.
    """
    employees_db.query(model_cls).filter(model_cls.vendor_id == vendor_id).delete(
        synchronize_session=False
    )
    for row in rows:
        new_row = model_cls(
            id=generate_random_digit_id(employees_db),
            vendor_id=vendor_id,
            **row,
        )
        employees_db.add(new_row)


def _upsert_one_vendor(
    employees_db: Session,
    zoho_contact: dict,
    *,
    current_user: dict,
) -> str:
    """
    Upsert a single vendor + its child rows.
    Returns 'created' or 'updated' to feed the counters.
    """
    fields = map_vendor_fields(zoho_contact)
    zoho_contact_id = fields["zoho_contact_id"]

    existing = (
        employees_db.query(Vendor)
        .filter(Vendor.zoho_contact_id == zoho_contact_id)
        .first()
    )

    if existing:
        # UPDATE — preserve overlay fields (status, vendor_code, type assignments)
        for col, val in fields.items():
            setattr(existing, col, val)
        # If a previously soft-deleted vendor reappeared in Zoho, reactivate it
        if existing.is_active == 0:
            existing.is_active = 1
        employees_db.flush()
        vendor = existing
        outcome = "updated"
    else:
        # INSERT
        new_vendor = Vendor(
            id=generate_random_digit_id(employees_db),
            vendor_code=generate_vendor_code(employees_db),
            added_by=current_user["employee_id"],
            status=1,  # default — status dict TBD
            is_active=1,
            **fields,
        )
        employees_db.add(new_vendor)
        employees_db.flush()
        vendor = new_vendor
        outcome = "created"

    # Replace nested child rows from Zoho (source of truth)
    _replace_children(
        employees_db, vendor.id, VendorContactPerson, map_contact_persons(zoho_contact)
    )
    _replace_children(
        employees_db, vendor.id, VendorAddress, map_addresses(zoho_contact)
    )
    _replace_children(
        employees_db, vendor.id, VendorBankAccount, map_bank_accounts(zoho_contact)
    )

    return outcome


def _soft_delete_missing(employees_db: Session, zoho_ids_seen: set[str]) -> int:
    """
    Vendors in our DB whose zoho_contact_id is NOT in the latest Zoho fetch
    are deleted in Zoho — mark them is_active=0.
    Only call this on a FULL sync (incremental sync doesn't see all vendors).
    """
    if not zoho_ids_seen:
        return 0
    result = (
        employees_db.query(Vendor)
        .filter(
            Vendor.zoho_contact_id.notin_(zoho_ids_seen),
            Vendor.is_active == 1,
        )
        .update({"is_active": 0}, synchronize_session=False)
    )
    employees_db.commit()
    return result or 0


def sync_vendors_from_zoho(
    *,
    employees_db: Session,
    current_user: dict,
    sync_type: str = "full",
):
    """
    Main entry point for the Sync Zoho button.
    sync_type: "full" or "incremental" (incremental skips the soft-delete pass).
    """
    sync_type_int = (
        SYNC_TYPE_INCREMENTAL if sync_type == "incremental" else SYNC_TYPE_FULL
    )

    log = _create_log(
        employees_db,
        sync_type=sync_type_int,
        triggered_by=current_user["employee_id"],
    )

    fetched = created = updated = failed = skipped = 0
    zoho_ids_seen: set[str] = set()

    try:
        client = ZohoBooksClient(employees_db)
    except Exception as e:
        _close_log(
            employees_db,
            log,
            status=SYNC_STATUS_FAILED,
            fetched=0,
            created=0,
            updated=0,
            failed=0,
            error_message=str(e),
        )
        return ErrorResponse(code=4001, message=str(e))

    try:
        page = 1
        while True:
            list_resp = client.list_vendors(page=page, per_page=200)
            contacts = list_resp.get("contacts") or []
            if not contacts:
                break

            # Parallel detail fetch — the /contacts list endpoint does NOT
            # include reporting_tags, contact_persons, addresses, or bank_details.
            # Fetch every contact's full detail for this page concurrently
            # (4 workers, well under Zoho's rate limit).
            page_contact_ids = [
                c.get("contact_id") for c in contacts if c.get("contact_id")
            ]
            details_by_id = parallel_fetch_details(page_contact_ids, client.get_vendor)

            # Sequential processing — DB writes happen in the main thread.
            for contact_id in page_contact_ids:
                detail_or_err = details_by_id.get(contact_id)
                if isinstance(detail_or_err, Exception):
                    failed += 1
                    print(
                        f"[zoho_sync] detail fetch failed contact_id={contact_id}: {detail_or_err}"
                    )
                    continue

                detail = (detail_or_err or {}).get("contact") or {}
                if not detail:
                    continue

                # Reporting-tag filter — only sync vendors marked "Onaqt sync = yes".
                # Vendors without the tag are simply skipped (left untouched in
                # WFMS). Sync is additive-only — it never deactivates rows — so a
                # skipped vendor keeps whatever is_active state it already had.
                if not _should_sync_vendor(detail):
                    skipped += 1
                    continue

                try:
                    fetched += 1
                    zoho_ids_seen.add(contact_id)

                    outcome = _upsert_one_vendor(
                        employees_db, detail, current_user=current_user
                    )
                    employees_db.commit()
                    if outcome == "created":
                        created += 1
                    else:
                        updated += 1
                except Exception as e:
                    employees_db.rollback()
                    failed += 1
                    print(f"[zoho_sync] Failed contact_id={contact_id}: {e}")

            page_context = list_resp.get("page_context") or {}
            if not page_context.get("has_more_page"):
                break
            page += 1

        # ADDITIVE-ONLY SYNC — vendor sync NEVER deactivates existing rows.
        #
        # The previous soft-delete pass was unsafe in production: vendors
        # whose detail fetch hit Zoho's rate limit, OR whose "Onaqt sync"
        # tag wasn't set to "yes", got wrongly marked is_active=0. That
        # cascaded into vendor POs landing in `pending_vendor` and director
        # losing access to live vendor data.
        #
        # If a vendor genuinely needs to be removed from WFMS, admin does
        # it manually via the vendor module. `_soft_delete_missing` is kept
        # in this file for future explicit cleanup but is NOT called here.
        deleted = 0

        final_status = (
            SYNC_STATUS_PARTIAL if failed > 0 else SYNC_STATUS_SUCCESS
        )
        _close_log(
            employees_db,
            log,
            status=final_status,
            fetched=fetched,
            created=created,
            updated=updated,
            failed=failed,
        )

        return SuccessResponse(
            code=200,
            message=f"Sync completed. Fetched={fetched}, Created={created}, "
            f"Updated={updated}, Skipped={skipped}, Failed={failed}, SoftDeleted={deleted}.",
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
        employees_db.rollback()
        _close_log(
            employees_db,
            log,
            status=SYNC_STATUS_FAILED,
            fetched=fetched,
            created=created,
            updated=updated,
            failed=failed,
            error_message=str(e),
            error_payload=json.dumps({"traceback": traceback.format_exc()}),
        )
        return ErrorResponse(code=500, message=f"Sync failed: {e}")


def get_latest_sync_status(employees_db: Session):
    """For the 'Last sync 2h ago' tile on the UI."""
    log = (
        employees_db.query(VendorZohoSyncLog)
        .order_by(VendorZohoSyncLog.id.desc())
        .first()
    )
    if not log:
        return SuccessResponse(
            code=200,
            message="No sync has run yet.",
            data={"has_synced": False},
        )
    return SuccessResponse(
        code=200,
        message="Latest sync status.",
        data={
            "has_synced": True,
            "log_id": log.id,
            "sync_type": log.sync_type,
            "status": log.status,
            "started_at": log.started_at,
            "completed_at": log.completed_at,
            "vendors_fetched": log.vendors_fetched,
            "vendors_created": log.vendors_created,
            "vendors_updated": log.vendors_updated,
            "vendors_failed": log.vendors_failed,
            "error_message": log.error_message,
        },
    )
