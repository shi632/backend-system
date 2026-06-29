"""
Zoho Books → WFMS vendor PO sync orchestrator.

Behavior on click of "Sync Zoho" on the Vendor PO page:
- Pulls every Purchase Order from Zoho Books (paginated)
- Parallel detail-fetch (8 workers) per PO to read reporting_tags
- Filter — reporting tag "Onaqt sync = yes" must be present (else SKIP)
- Resolve vendor_id, project_id, circle_id via pre-fetched lookup dicts
- For each passing PO:
    1. Try match by zoho_purchaseorder_id
    2. Else (first sync) match by po_number == purchaseorder_number
       AND row is a vendor PO (vendor_id IS NOT NULL — never bridge a
       client PO row by name).
    3. If matched → UPDATE that WFMS PO (header + replace single po_circle)
    4. If no match → INSERT new vendor PO + one po_circle row
- Types/Activities are NEVER touched here — admin assigns via
  POST /po/{id}/assign-types-activities (same endpoint as client POs).
- Logs to po_zoho_sync_logs with po_kind=2 (vendor sync).

Mirrors app/crud/po/zoho/sync.py for the SO/client side. Reuses the
helpers for project/circle/PO lookups so we don't duplicate logic.
"""

import json
import traceback
from datetime import datetime

from sqlalchemy.orm import Session

from app.crud.po.zoho.mapper import (
    map_po_header_fields,
    resolve_circle_id,
    resolve_project_id,
    resolve_vendor_id,
    should_sync_so,  # same Onaqt tag check applies to POs
)
from app.crud.po.zoho.sync import (
    DETAIL_FETCH_WORKERS,
    SYNC_STATUS_FAILED,
    SYNC_STATUS_PARTIAL,
    SYNC_STATUS_RUNNING,
    SYNC_STATUS_SUCCESS,
    SYNC_TYPE_FULL,
    SYNC_TYPE_INCREMENTAL,
    _build_circle_lookup,
    _build_project_lookup,
    _replace_po_circle,
    _sync_po_line_items,
)
from app.crud.po.zoho.vendor_client import ZohoPurchaseOrdersClient
from app.models.model import POCircle, POZohoSyncLog, PurchaseOrder, Vendor
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id
from app.utils.zoho_parallel import parallel_fetch_details


# po_kind enum values (matches DB column on po_zoho_sync_logs)
PO_KIND_CLIENT = 1
PO_KIND_VENDOR = 2


def _build_vendor_lookup(employees_db: Session) -> dict[str, int]:
    """{zoho_contact_id (str): wfms vendor_id} — vendors live in employees DB."""
    rows = (
        employees_db.query(Vendor.id, Vendor.zoho_contact_id)
        .filter(Vendor.zoho_contact_id.isnot(None), Vendor.is_active == 1)
        .all()
    )
    return {str(zoho_id): vid for vid, zoho_id in rows if zoho_id}


def _build_vendor_po_lookups(
    projects_db: Session,
) -> tuple[dict[str, PurchaseOrder], dict[str, PurchaseOrder]]:
    """
    Returns ({zoho_purchaseorder_id: PO}, {po_number_lower: PO}) for all
    active VENDOR POs. We don't index client POs here — they live in the
    same table but a vendor sync should never accidentally bridge a
    client PO row by name.
    """
    pos = (
        projects_db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.is_active == 1,
            PurchaseOrder.vendor_id.isnot(None),
        )
        .all()
    )
    by_zoho_id: dict[str, PurchaseOrder] = {}
    by_po_number: dict[str, PurchaseOrder] = {}
    for po in pos:
        if po.zoho_purchaseorder_id:
            by_zoho_id[str(po.zoho_purchaseorder_id)] = po
        if po.po_number:
            by_po_number[po.po_number.lower()] = po
    return by_zoho_id, by_po_number


def _build_client_po_lookup(projects_db: Session) -> dict[str, int]:
    """
    {po_number.lower(): client_po_id} for all active CLIENT POs.

    Used to resolve the parent SO link on vendor POs. Director's flow:
    on Zoho's "Convert to Purchase Order", the source SO's salesorder_number
    is auto-filled into the new PO's `reference_number`. That equals the
    WFMS client PO's `po_number` (since po_number = salesorder_number on
    our side), so a case-insensitive name match bridges the two.
    """
    rows = (
        projects_db.query(PurchaseOrder.id, PurchaseOrder.po_number)
        .filter(
            PurchaseOrder.is_active == 1,
            PurchaseOrder.client_id.isnot(None),
        )
        .all()
    )
    return {num.lower(): cid for cid, num in rows if num}


def _resolve_parent_client_po_id(
    zoho_po: dict, client_po_lookup: dict[str, int]
) -> int | None:
    """
    Reads `purchaseorder.reference_number` and resolves to a WFMS client
    PO id. Returns None if reference_number is blank or doesn't match any
    synced client PO — vendor PO is treated as an orphan (still synced,
    just without a parent link).
    """
    ref = (zoho_po.get("reference_number") or "").strip()
    if not ref:
        return None
    return client_po_lookup.get(ref.lower())


def _create_log(
    projects_db: Session,
    employees_db: Session,
    sync_type: int,
    triggered_by: int,
) -> POZohoSyncLog:
    log = POZohoSyncLog(
        id=generate_random_digit_id(employees_db),
        po_kind=PO_KIND_VENDOR,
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
    log: POZohoSyncLog,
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
    log.pos_fetched = fetched
    log.pos_created = created
    log.pos_updated = updated
    log.pos_skipped = skipped
    log.pos_failed = failed
    log.error_message = error_message
    log.error_payload = error_payload
    projects_db.commit()


def _upsert_one(
    projects_db: Session,
    employees_db: Session,
    zoho_po: dict,
    *,
    vendor_id: int,
    project_id: int,
    circle_id: int,
    parent_client_po_id: int | None,
    po_by_zoho_id: dict[str, PurchaseOrder],
    po_by_number: dict[str, PurchaseOrder],
    current_user: dict,
) -> str:
    """
    Upsert one vendor PO. Returns 'created' or 'updated'.

    Match order:
      1. zoho_purchaseorder_id (stable after first sync)
      2. po_number == purchaseorder_number AND existing row is a vendor PO
         (first-sync bridge for existing vendor POs in WFMS)
      3. INSERT new vendor PO row
    """
    fields = map_po_header_fields(zoho_po)
    purchaseorder_id = fields["zoho_purchaseorder_id"]
    purchaseorder_number = fields["po_number"]

    existing = None
    if purchaseorder_id and str(purchaseorder_id) in po_by_zoho_id:
        existing = po_by_zoho_id[str(purchaseorder_id)]
    elif purchaseorder_number and purchaseorder_number.lower() in po_by_number:
        candidate = po_by_number[purchaseorder_number.lower()]
        if not candidate.zoho_purchaseorder_id:
            existing = candidate

    if existing:
        for col, val in fields.items():
            setattr(existing, col, val)
        existing.vendor_id = vendor_id
        existing.project_id = project_id
        existing.parent_client_po_id = parent_client_po_id
        # client_id stays NULL for vendor POs — enforced by DB CHECK constraint.
        existing.client_id = None
        if existing.is_active == 0:
            existing.is_active = 1
        projects_db.flush()
        _replace_po_circle(projects_db, employees_db, existing.id, circle_id)
        _sync_po_line_items(projects_db, employees_db, existing.id, zoho_po)
        return "updated"

    new_po = PurchaseOrder(
        id=generate_random_digit_id(employees_db),
        client_id=None,
        vendor_id=vendor_id,
        project_id=project_id,
        parent_client_po_id=parent_client_po_id,
        created_by=current_user["employee_id"],
        is_active=1,
        is_milestone_po=0,
        **fields,
    )
    projects_db.add(new_po)
    projects_db.flush()
    _replace_po_circle(projects_db, employees_db, new_po.id, circle_id)
    _sync_po_line_items(projects_db, employees_db, new_po.id, zoho_po)
    return "created"


def sync_vendor_pos_from_zoho(
    *,
    employees_db: Session,
    projects_db: Session,
    current_user: dict,
    sync_type: str = "full",
):
    """
    Main entry for POST /po/vendor/sync/zoho.

    sync_type: kept for audit-log consistency with the SO sync. 'full' and
    'incremental' behave the same right now — sync is additive-only (no
    soft-delete pass).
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

    try:
        client = ZohoPurchaseOrdersClient(employees_db)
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

    # ── BULK PRE-FETCH — in-memory lookups for the loop ──
    vendor_lookup = _build_vendor_lookup(employees_db)
    project_lookup = _build_project_lookup(projects_db)
    circle_lookup = _build_circle_lookup(projects_db)
    po_by_zoho_id, po_by_number = _build_vendor_po_lookups(projects_db)
    client_po_lookup = _build_client_po_lookup(projects_db)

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
                    failed += 1
                    print(
                        f"[vendor_po_zoho_sync] detail fetch failed "
                        f"purchaseorder_id={po_id}: {detail_or_err}"
                    )
                    continue

                po = (detail_or_err or {}).get("purchaseorder") or {}
                if not po:
                    continue

                # Filter — Onaqt sync = yes (same as SO sync)
                if not should_sync_so(po):
                    skipped += 1
                    continue

                vendor_id, vendor_err = resolve_vendor_id(po, vendor_lookup)
                if vendor_err:
                    skipped += 1
                    print(
                        f"[vendor_po_zoho_sync] skipped purchaseorder_id={po_id}: "
                        f"{vendor_err}"
                    )
                    continue

                project_id, project_err = resolve_project_id(po, project_lookup)
                if project_err:
                    skipped += 1
                    print(
                        f"[vendor_po_zoho_sync] skipped purchaseorder_id={po_id}: "
                        f"{project_err}"
                    )
                    continue

                circle_id, circle_err = resolve_circle_id(po, circle_lookup)
                if circle_err:
                    skipped += 1
                    print(
                        f"[vendor_po_zoho_sync] skipped purchaseorder_id={po_id}: "
                        f"{circle_err}"
                    )
                    continue

                # Resolve the parent client PO link from reference_number.
                # Orphan POs (blank or unmatched reference_number) are still
                # synced — parent_client_po_id just stays NULL.
                parent_client_po_id = _resolve_parent_client_po_id(
                    po, client_po_lookup
                )

                try:
                    fetched += 1
                    outcome = _upsert_one(
                        projects_db,
                        employees_db,
                        po,
                        vendor_id=vendor_id,
                        project_id=project_id,
                        circle_id=circle_id,
                        parent_client_po_id=parent_client_po_id,
                        po_by_zoho_id=po_by_zoho_id,
                        po_by_number=po_by_number,
                        current_user=current_user,
                    )
                    projects_db.commit()
                    if outcome == "created":
                        created += 1
                    else:
                        updated += 1
                except Exception as e:
                    projects_db.rollback()
                    failed += 1
                    print(
                        f"[vendor_po_zoho_sync] Failed purchaseorder_id={po_id}: {e}"
                    )

            page_context = list_resp.get("page_context") or {}
            if not page_context.get("has_more_page"):
                break
            page += 1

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
                f"Vendor PO sync completed. Fetched={fetched}, Created={created}, "
                f"Updated={updated}, Skipped={skipped}, Failed={failed}."
            ),
            data={
                "log_id": log.id,
                "fetched": fetched,
                "created": created,
                "updated": updated,
                "skipped": skipped,
                "failed": failed,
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
        return ErrorResponse(code=500, message=f"Vendor PO sync failed: {e}")


def get_latest_vendor_sync_status(projects_db: Session):
    """For the 'Last sync 2h ago' tile on the Vendor PO page."""
    log = (
        projects_db.query(POZohoSyncLog)
        .filter(POZohoSyncLog.po_kind == PO_KIND_VENDOR)
        .order_by(POZohoSyncLog.id.desc())
        .first()
    )
    if not log:
        return SuccessResponse(
            code=200,
            message="No vendor PO sync has run yet.",
            data={"has_synced": False},
        )
    return SuccessResponse(
        code=200,
        message="Latest vendor PO sync status.",
        data={
            "has_synced": True,
            "log_id": log.id,
            "po_kind": log.po_kind,
            "sync_type": log.sync_type,
            "status": log.status,
            "started_at": log.started_at,
            "completed_at": log.completed_at,
            "pos_fetched": log.pos_fetched,
            "pos_created": log.pos_created,
            "pos_updated": log.pos_updated,
            "pos_skipped": log.pos_skipped,
            "pos_failed": log.pos_failed,
            "error_message": log.error_message,
        },
    )
