"""
Zoho Books → our DB inventory item sync orchestrator.

Behavior on click of "Sync Zoho" on the Inventory page:
- Pulls all items from Zoho Books (paginated; /items returns full detail).
- Reporting-tag filter — only items with "Onaqt sync = yes" are synced
  (matches the vendor / client pattern; ops controls which Zoho items come in).
- For each passing item: upsert by zoho_item_id.
  - If exists  → UPDATE name/sku/unit/unit_cost/description/is_active.
                  NEVER touch category_code (set by ops via POST /inventory/{id}/category).
  - If new     → INSERT with category_code=NULL (ops will assign).
- Items that exist locally but are NO LONGER in Zoho → is_active=0 (soft delete).
- Logs every run to inventory_zoho_sync_logs.

The ZohoBooksClient is reused from the vendor module — same OAuth handshake,
same refresh_token storage. Inventory sync just talks to a different endpoint.
"""

import json
import traceback
from datetime import datetime

from sqlalchemy.orm import Session

from app.crud.inventory.constants import InventorySyncStatus, InventorySyncType
from app.crud.inventory.zoho.mapper import map_item_fields
from app.crud.vendors.zoho.client import ZohoBooksClient
from app.database.sqlalchemy_models import get_employees_db
from app.models.model import InventoryItem, InventoryZohoSyncLog
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id
from app.utils.zoho_parallel import parallel_fetch_details


# Reporting-tag filter (matches vendor & client sync). Ops manages this on
# the Zoho side under Reporting Tags → "Onaqt sync".
ONAQT_SYNC_TAG_NAME = "onaqt sync"
ONAQT_SYNC_TAG_VALUE = "yes"


def _should_sync_item(zoho_item: dict) -> bool:
    """True iff the Zoho item carries reporting tag 'Onaqt sync = yes'."""
    tags = zoho_item.get("tags") or zoho_item.get("reporting_tags") or []
    for tag in tags:
        name = (tag.get("tag_name") or "").strip().lower()
        if name != ONAQT_SYNC_TAG_NAME:
            continue
        value = (tag.get("tag_option_name") or "").strip().lower()
        if value == ONAQT_SYNC_TAG_VALUE:
            return True
    return False


def _build_coa_lookup(client) -> dict[str, dict]:
    """
    Pre-fetch the entire Zoho Chart of Accounts once per sync run and
    return {account_id: {'type': ..., 'code': ..., 'name': ...}}.

    Used by the mapper to stamp account_type and account_code onto each
    item row — those fields aren't on the item payload itself, only on
    /chartofaccounts entries.

    Failure is non-fatal: if the COA fetch errors, returns {} and the
    sync continues — items still get account_id/account_name, just with
    NULL type/code. We log loudly so ops can see it.
    """
    try:
        resp = client.list_chart_of_accounts()
    except Exception as e:
        print(f"[inventory_zoho_sync] COA fetch failed — type/code will be NULL: {e}")
        return {}

    entries = resp.get("chartofaccounts") or resp.get("accounts") or []
    lookup: dict[str, dict] = {}
    for acc in entries:
        aid = acc.get("account_id")
        if not aid:
            continue
        lookup[str(aid)] = {
            "type": acc.get("account_type"),
            "code": acc.get("account_code") or acc.get("code"),
            "name": acc.get("account_name"),
        }
    return lookup


def _create_log(
    projects_db: Session,
    employees_db: Session,
    sync_type: int,
    triggered_by: int,
) -> InventoryZohoSyncLog:
    # generate_random_digit_id queries the global_ids table which lives in
    # employees DB — pass the employees session even though the row itself
    # is inserted into projects DB.
    log = InventoryZohoSyncLog(
        id=generate_random_digit_id(employees_db),
        sync_type=sync_type,
        triggered_by=triggered_by,
        status=InventorySyncStatus.RUNNING,
    )
    projects_db.add(log)
    projects_db.commit()
    projects_db.refresh(log)
    return log


def _close_log(
    projects_db: Session,
    log: InventoryZohoSyncLog,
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
    log.items_fetched = fetched
    log.items_created = created
    log.items_updated = updated
    log.items_failed = failed
    log.error_message = error_message
    log.error_payload = error_payload
    projects_db.commit()


def _upsert_one_item(
    projects_db: Session,
    employees_db: Session,
    zoho_item: dict,
    coa_lookup: dict | None = None,
) -> str:
    """
    Upsert a single inventory item.
    Returns 'created' or 'updated' to feed the counters.
    """
    fields = map_item_fields(zoho_item, coa_lookup=coa_lookup)
    zoho_item_id = fields["zoho_item_id"]

    existing = (
        projects_db.query(InventoryItem)
        .filter(InventoryItem.zoho_item_id == zoho_item_id)
        .first()
    )

    if existing:
        # UPDATE — preserve category_code (local overlay, NEVER overwritten by sync)
        for col, val in fields.items():
            setattr(existing, col, val)
        # Reactivate if it was soft-deleted and is now back in Zoho
        if existing.is_active == 0 and fields.get("is_active") == 1:
            existing.is_active = 1
        projects_db.flush()
        return "updated"

    # global_ids registry lives in employees DB; see _create_log note.
    projects_db.add(
        InventoryItem(
            id=generate_random_digit_id(employees_db),
            category_code=None,  # awaiting category assignment
            **fields,
        )
    )
    return "created"


def _soft_delete_missing(projects_db: Session, zoho_ids_seen: set[str]) -> int:
    """
    Items in our DB whose zoho_item_id is NOT in the latest Zoho fetch
    (i.e. deleted on Zoho) → is_active=0. Only run on FULL sync.
    """
    if not zoho_ids_seen:
        return 0
    result = (
        projects_db.query(InventoryItem)
        .filter(
            InventoryItem.zoho_item_id.notin_(zoho_ids_seen),
            InventoryItem.zoho_item_id.isnot(None),
            InventoryItem.is_active == 1,
        )
        .update({"is_active": 0}, synchronize_session=False)
    )
    projects_db.commit()
    return result or 0


def sync_items_from_zoho(
    *,
    projects_db: Session,
    current_user: dict,
    sync_type: str = "full",
):
    """
    Main entry point for the "Sync Zoho" button on the Inventory page.
    sync_type: "full" or "incremental" (incremental skips the soft-delete pass).
    """
    sync_type_int = (
        InventorySyncType.INCREMENTAL if sync_type == "incremental" else InventorySyncType.FULL
    )

    # Zoho credentials AND the global_ids registry both live in employees DB.
    employees_db: Session = next(get_employees_db())

    log = _create_log(
        projects_db,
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
            projects_db,
            log,
            status=InventorySyncStatus.FAILED,
            fetched=0,
            created=0,
            updated=0,
            failed=0,
            error_message=str(e),
        )
        return ErrorResponse(code=4001, message=str(e))

    # ONE COA fetch per sync run — stamps account_type + account_code onto
    # each item row. Returns {} on failure; sync continues gracefully.
    coa_lookup = _build_coa_lookup(client)

    try:
        page = 1
        while True:
            list_resp = client.list_items(page=page, per_page=200)
            items = list_resp.get("items") or []
            if not items:
                break

            # Parallel detail fetch — the /items list endpoint does NOT
            # include reporting_tags, only /items/{id} does. Fetch the
            # detail for every item in this page concurrently (4 workers).
            page_item_ids = [
                s.get("item_id") for s in items if s.get("item_id")
            ]
            details_by_id = parallel_fetch_details(page_item_ids, client.get_item)

            # Sequential processing — DB writes happen in the main thread.
            for item_id in page_item_ids:
                detail_or_err = details_by_id.get(item_id)
                if isinstance(detail_or_err, Exception):
                    failed += 1
                    print(
                        f"[inventory_zoho_sync] detail fetch failed item_id={item_id}: {detail_or_err}"
                    )
                    continue

                zoho_item = (detail_or_err or {}).get("item") or {}
                if not zoho_item:
                    continue

                # Reporting-tag filter — only sync items marked
                # "Onaqt sync = yes". Skipped items are NOT added to
                # zoho_ids_seen, so an item whose tag was changed from
                # yes → no will be soft-deleted by the full-sync pass.
                if not _should_sync_item(zoho_item):
                    skipped += 1
                    continue

                try:
                    fetched += 1
                    zoho_ids_seen.add(item_id)
                    outcome = _upsert_one_item(
                        projects_db, employees_db, zoho_item, coa_lookup=coa_lookup
                    )
                    projects_db.commit()
                    if outcome == "created":
                        created += 1
                    else:
                        updated += 1
                except Exception as e:
                    projects_db.rollback()
                    failed += 1
                    print(f"[inventory_zoho_sync] Failed item_id={item_id}: {e}")

            page_context = list_resp.get("page_context") or {}
            if not page_context.get("has_more_page"):
                break
            page += 1

        deleted = 0
        if sync_type_int == InventorySyncType.FULL:
            deleted = _soft_delete_missing(projects_db, zoho_ids_seen)

        final_status = (
            InventorySyncStatus.PARTIAL if failed > 0 else InventorySyncStatus.SUCCESS
        )
        _close_log(
            projects_db,
            log,
            status=final_status,
            fetched=fetched,
            created=created,
            updated=updated,
            failed=failed,
        )

        return SuccessResponse(
            code=200,
            message=(
                f"Inventory sync completed. Fetched={fetched}, Created={created}, "
                f"Updated={updated}, Skipped={skipped}, Failed={failed}, SoftDeleted={deleted}."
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
            status=InventorySyncStatus.FAILED,
            fetched=fetched,
            created=created,
            updated=updated,
            failed=failed,
            error_message=str(e),
            error_payload=json.dumps({"traceback": traceback.format_exc()}),
        )
        return ErrorResponse(code=500, message=f"Inventory sync failed: {e}")


def get_latest_sync_status(projects_db: Session):
    """For the 'Last synced X ago' tile on the Inventory page header."""
    log = (
        projects_db.query(InventoryZohoSyncLog)
        .order_by(InventoryZohoSyncLog.id.desc())
        .first()
    )
    if not log:
        return SuccessResponse(
            code=200,
            message="No inventory sync has run yet.",
            data={"has_synced": False},
        )
    return SuccessResponse(
        code=200,
        message="Latest inventory sync status.",
        data={
            "has_synced": True,
            "log_id": log.id,
            "sync_type": log.sync_type,
            "status": log.status,
            "started_at": log.started_at,
            "completed_at": log.completed_at,
            "items_fetched": log.items_fetched,
            "items_created": log.items_created,
            "items_updated": log.items_updated,
            "items_failed": log.items_failed,
            "error_message": log.error_message,
        },
    )