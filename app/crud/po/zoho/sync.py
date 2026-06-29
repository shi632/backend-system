"""
Zoho Books → WFMS PO (Sales Order) sync orchestrator.

Behavior on click of "Sync Zoho" on the PO page:
- Pulls every Sales Order from Zoho Books (paginated)
- Parallel detail-fetch (8 workers) per SO to read reporting_tags
- Filter — reporting tag "Onaqt sync = yes" must be present (else SKIP)
- Resolve client_id, project_id, circle_id via pre-fetched lookup dicts
- For each passing SO:
    1. Try match by zoho_salesorder_id
    2. Else (first sync) match by po_number == salesorder_number
    3. If matched → UPDATE that WFMS PO (header + replace single po_circle)
    4. If no match → INSERT new PO + one po_circle row
- Types/Activities are NEVER touched here — admin assigns via
  POST /po/{id}/assign-types-activities (mirrors update_po's logic).
- Logs everything to po_zoho_sync_logs.

OPTIMIZATION STRATEGY (sync should finish fast):
- One paginated list call per page (200 SOs/page)
- Parallel detail-fetch per page (8 workers, ~8× speedup)
- Bulk pre-fetch (3 queries total) builds in-memory lookup dicts:
    clients by zoho_contact_id, projects by zoho_tag_option_id,
    circles by code/name, existing POs by zoho_salesorder_id + po_number
- Per-SO loop does O(1) dict lookups, no DB round-trips
- Single commit per SO write (preserves per-row failure isolation
  without losing the entire run on one bad row)
"""

import json
import traceback
from datetime import datetime

from sqlalchemy.orm import Session

from app.crud.po.zoho.client import ZohoSalesOrdersClient
from app.crud.po.zoho.mapper import (
    map_line_items,
    map_so_header_fields,
    resolve_circle_id,
    resolve_client_id,
    resolve_project_id,
    should_sync_so,
)
from app.models.model import (
    Circle,
    Client,
    POCircle,
    POLineItem,
    POZohoSyncLog,
    Project,
    PurchaseOrder,
)
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id
from app.utils.zoho_parallel import parallel_fetch_details


SYNC_STATUS_RUNNING = 1
SYNC_STATUS_SUCCESS = 2
SYNC_STATUS_FAILED = 3
SYNC_STATUS_PARTIAL = 4

SYNC_TYPE_FULL = 1
SYNC_TYPE_INCREMENTAL = 2

# Higher worker count for SOs than the default 4. SO detail payloads are
# small and the list endpoint returns 200 per page — 8 workers keeps us
# well under Zoho's ~1000 calls/min cap (~12 sustained calls/sec).
DETAIL_FETCH_WORKERS = 8


def _build_client_lookup(projects_db: Session) -> dict[str, int]:
    """{zoho_contact_id (str): wfms client_id}"""
    rows = (
        projects_db.query(Client.id, Client.zoho_contact_id)
        .filter(Client.zoho_contact_id.isnot(None), Client.is_active == 1)
        .all()
    )
    return {str(zoho_id): cid for cid, zoho_id in rows if zoho_id}


def _build_project_lookup(projects_db: Session) -> dict[str, int]:
    """{zoho_tag_option_id (str): wfms project_id}"""
    rows = (
        projects_db.query(Project.id, Project.zoho_tag_option_id)
        .filter(Project.zoho_tag_option_id.isnot(None), Project.is_active == 1)
        .all()
    )
    return {str(tag_id): pid for pid, tag_id in rows if tag_id}


def _build_circle_lookup(projects_db: Session) -> dict[str, int]:
    """
    {code.lower(): id, name.lower(): id} — circles are matched by either
    code or name (case-insensitive). Code wins on conflict.
    """
    rows = (
        projects_db.query(Circle.id, Circle.code, Circle.name)
        .filter(Circle.is_active == 1)
        .all()
    )
    lookup: dict[str, int] = {}
    for cid, code, name in rows:
        if name:
            lookup[name.strip().lower()] = cid
    # Code last so it takes precedence on overlap.
    for cid, code, name in rows:
        if code:
            lookup[code.strip().lower()] = cid
    return lookup


def _build_po_lookups(
    projects_db: Session,
) -> tuple[dict[str, PurchaseOrder], dict[str, PurchaseOrder]]:
    """
    Returns ({zoho_salesorder_id: PO}, {po_number_lower: PO}) for all
    active CLIENT POs (vendor POs are excluded — they live in the same
    table but the SO sync must never touch them). The name fallback bridge
    only considers WFMS-native client POs (vendor_id IS NULL and no
    zoho_purchaseorder_id).
    """
    pos = (
        projects_db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.is_active == 1,
            PurchaseOrder.vendor_id.is_(None),
            PurchaseOrder.zoho_purchaseorder_id.is_(None),
        )
        .all()
    )
    by_zoho_id: dict[str, PurchaseOrder] = {}
    by_po_number: dict[str, PurchaseOrder] = {}
    for po in pos:
        if po.zoho_salesorder_id:
            by_zoho_id[str(po.zoho_salesorder_id)] = po
        if po.po_number:
            by_po_number[po.po_number.lower()] = po
    return by_zoho_id, by_po_number


PO_KIND_CLIENT = 1
PO_KIND_VENDOR = 2


def _create_log(
    projects_db: Session,
    employees_db: Session,
    sync_type: int,
    triggered_by: int,
) -> POZohoSyncLog:
    log = POZohoSyncLog(
        id=generate_random_digit_id(employees_db),
        po_kind=PO_KIND_CLIENT,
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


def _replace_po_circle(
    projects_db: Session,
    employees_db: Session,
    po_id: int,
    circle_id: int,
):
    """
    One PO ↔ one active POCircle. Deactivate any existing active rows for
    this PO, then insert one fresh row pointing to `circle_id`.
    """
    projects_db.query(POCircle).filter(
        POCircle.purchase_order_id == po_id, POCircle.is_active == 1
    ).update({"is_active": 0}, synchronize_session=False)

    projects_db.add(
        POCircle(
            id=generate_random_digit_id(employees_db),
            purchase_order_id=po_id,
            circle_id=circle_id,
            is_active=1,
        )
    )


def _sync_po_line_items(
    projects_db: Session,
    employees_db: Session,
    po_id: int,
    zoho_doc: dict,
):
    """
    Mirror the Zoho document's line items onto po_line_items for this PO.

    Shared by both the client SO sync and the vendor PO sync (Zoho SOs and
    POs share the same line_items shape). Keyed by zoho_line_item_id so a
    re-sync updates the same row in place — ids stay stable for future
    linkage. Lines still present in Zoho are upserted; previously-synced
    lines no longer in the Zoho doc are soft-deactivated (is_active=0).
    Lines without a zoho_line_item_id can't be matched, so they're always
    inserted fresh.
    """
    incoming = map_line_items(zoho_doc)

    existing_rows = (
        projects_db.query(POLineItem)
        .filter(POLineItem.purchase_order_id == po_id)
        .all()
    )
    existing_by_zoho_id = {
        r.zoho_line_item_id: r for r in existing_rows if r.zoho_line_item_id
    }
    seen_zoho_ids: set[str] = set()

    for li in incoming:
        zoho_li_id = li.get("zoho_line_item_id")
        if zoho_li_id and zoho_li_id in existing_by_zoho_id:
            row = existing_by_zoho_id[zoho_li_id]
            for col, val in li.items():
                setattr(row, col, val)
            row.is_active = 1
            seen_zoho_ids.add(zoho_li_id)
        else:
            projects_db.add(
                POLineItem(
                    id=generate_random_digit_id(employees_db),
                    purchase_order_id=po_id,
                    is_active=1,
                    **li,
                )
            )
            if zoho_li_id:
                seen_zoho_ids.add(zoho_li_id)

    # Soft-deactivate lines that disappeared from the Zoho document.
    for zoho_li_id, row in existing_by_zoho_id.items():
        if zoho_li_id not in seen_zoho_ids and row.is_active == 1:
            row.is_active = 0

    projects_db.flush()


def _upsert_one(
    projects_db: Session,
    employees_db: Session,
    zoho_so: dict,
    *,
    client_id: int,
    project_id: int,
    circle_id: int,
    po_by_zoho_id: dict[str, PurchaseOrder],
    po_by_number: dict[str, PurchaseOrder],
    current_user: dict,
) -> str:
    """
    Upsert one PO. Returns 'created' or 'updated'.

    Match order:
      1. zoho_salesorder_id (stable after first sync)
      2. po_number == salesorder_number (first-sync bridge for existing data)
      3. INSERT new PO
    """
    fields = map_so_header_fields(zoho_so)
    salesorder_id = fields["zoho_salesorder_id"]
    salesorder_number = fields["po_number"]

    existing = None
    if salesorder_id and str(salesorder_id) in po_by_zoho_id:
        existing = po_by_zoho_id[str(salesorder_id)]
    elif salesorder_number and salesorder_number.lower() in po_by_number:
        candidate = po_by_number[salesorder_number.lower()]
        # Only bridge UN-linked POs by name. If the candidate is already
        # linked to a DIFFERENT zoho_salesorder_id, leave it alone.
        if not candidate.zoho_salesorder_id:
            existing = candidate

    if existing:
        # Refresh header from Zoho. Preserve created_by + is_milestone_po +
        # work_order_number / field_order (WFMS-only metadata Zoho doesn't have).
        for col, val in fields.items():
            setattr(existing, col, val)
        existing.client_id = client_id
        existing.vendor_id = None  # CHECK constraint: exactly one of the two
        existing.project_id = project_id
        if existing.is_active == 0:
            existing.is_active = 1
        projects_db.flush()
        _replace_po_circle(projects_db, employees_db, existing.id, circle_id)
        _sync_po_line_items(projects_db, employees_db, existing.id, zoho_so)
        return "updated"

    new_po = PurchaseOrder(
        id=generate_random_digit_id(employees_db),
        client_id=client_id,
        vendor_id=None,
        project_id=project_id,
        created_by=current_user["employee_id"],
        is_active=1,
        is_milestone_po=0,
        **fields,
    )
    projects_db.add(new_po)
    projects_db.flush()
    _replace_po_circle(projects_db, employees_db, new_po.id, circle_id)
    _sync_po_line_items(projects_db, employees_db, new_po.id, zoho_so)
    return "created"


def sync_pos_from_zoho(
    *,
    employees_db: Session,
    projects_db: Session,
    current_user: dict,
    sync_type: str = "full",
):
    """
    Main entry for POST /po/sync/zoho.

    sync_type: kept for audit-log consistency with vendor/client/project/
    inventory sync. 'full' and 'incremental' behave the same right now —
    sync is additive-only (no soft-delete pass).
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
        client = ZohoSalesOrdersClient(employees_db)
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

    # ── BULK PRE-FETCH — three queries, in-memory lookups for the loop ──
    client_lookup = _build_client_lookup(projects_db)
    project_lookup = _build_project_lookup(projects_db)
    circle_lookup = _build_circle_lookup(projects_db)
    po_by_zoho_id, po_by_number = _build_po_lookups(projects_db)

    try:
        page = 1
        while True:
            list_resp = client.list_salesorders(page=page, per_page=200)
            so_summaries = list_resp.get("salesorders") or []
            if not so_summaries:
                break

            # Parallel detail-fetch — list endpoint doesn't include
            # reporting_tags. 8 workers, sequential DB writes after.
            so_ids = [
                s.get("salesorder_id") for s in so_summaries if s.get("salesorder_id")
            ]
            details_by_id = parallel_fetch_details(
                so_ids, client.get_salesorder, max_workers=DETAIL_FETCH_WORKERS
            )

            for so_id in so_ids:
                detail_or_err = details_by_id.get(so_id)
                if isinstance(detail_or_err, Exception):
                    failed += 1
                    print(
                        f"[po_zoho_sync] detail fetch failed salesorder_id={so_id}: "
                        f"{detail_or_err}"
                    )
                    continue

                so = (detail_or_err or {}).get("salesorder") or {}
                if not so:
                    continue

                # Filter — Onaqt sync = yes (else skip silently)
                if not should_sync_so(so):
                    skipped += 1
                    continue

                # Resolve deps via in-memory lookups
                client_id, client_err = resolve_client_id(so, client_lookup)
                if client_err:
                    skipped += 1
                    print(f"[po_zoho_sync] skipped salesorder_id={so_id}: {client_err}")
                    continue

                project_id, project_err = resolve_project_id(so, project_lookup)
                if project_err:
                    skipped += 1
                    print(f"[po_zoho_sync] skipped salesorder_id={so_id}: {project_err}")
                    continue

                circle_id, circle_err = resolve_circle_id(so, circle_lookup)
                if circle_err:
                    skipped += 1
                    print(f"[po_zoho_sync] skipped salesorder_id={so_id}: {circle_err}")
                    continue

                try:
                    fetched += 1
                    outcome = _upsert_one(
                        projects_db,
                        employees_db,
                        so,
                        client_id=client_id,
                        project_id=project_id,
                        circle_id=circle_id,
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
                    print(f"[po_zoho_sync] Failed salesorder_id={so_id}: {e}")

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
                f"PO sync completed. Fetched={fetched}, Created={created}, "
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
        return ErrorResponse(code=500, message=f"PO sync failed: {e}")


def get_latest_sync_status(projects_db: Session):
    """For the 'Last sync 2h ago' tile on the client PO page."""
    log = (
        projects_db.query(POZohoSyncLog)
        .filter(POZohoSyncLog.po_kind == PO_KIND_CLIENT)
        .order_by(POZohoSyncLog.id.desc())
        .first()
    )
    if not log:
        return SuccessResponse(
            code=200,
            message="No PO sync has run yet.",
            data={"has_synced": False},
        )
    return SuccessResponse(
        code=200,
        message="Latest PO sync status.",
        data={
            "has_synced": True,
            "log_id": log.id,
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
