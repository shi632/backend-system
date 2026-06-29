"""
Zoho Books → WFMS project sync orchestrator.

Behavior on click of "Sync Zoho" on the Projects page:
- Fetches all reporting-tag definitions from Zoho (single API call).
- Picks the parent tag named "End Customer".
- For each tag_option under it:
    1. Try match by zoho_tag_option_id
    2. Else (first sync) match by normalized name
    3. If matched → UPDATE that WFMS row: fill zoho_tag_option_id,
       refresh name to Zoho's exact spelling, keep existing client_id.
    4. If no match → INSERT new project with client_id=NULL
       (admin assigns the real client later via POST /project/{id}/assign-client).
- Full sync also soft-deletes linked WFMS projects whose tag option has
  disappeared from Zoho. WFMS-only rows (zoho_tag_option_id IS NULL)
  are never touched.
- Logs every run to project_zoho_sync_logs (projects DB).

No reporting-tag filter ("Onaqt sync = yes") here — the parent tag name
"End Customer" IS the filter. Director controls scope by adding/removing
tag options under that tag.
"""

import json
import traceback
from datetime import datetime

from sqlalchemy.orm import Session

from app.crud.projects.zoho.client import ZohoTagsClient
from app.crud.projects.zoho.mapper import (
    PROJECT_TAG_NAME,
    find_project_tag,
    map_project_fields,
    normalize_detail_options,
)
from app.models.model import Project, ProjectZohoSyncLog
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id


SYNC_STATUS_RUNNING = 1
SYNC_STATUS_SUCCESS = 2
SYNC_STATUS_FAILED = 3
SYNC_STATUS_PARTIAL = 4

SYNC_TYPE_FULL = 1
SYNC_TYPE_INCREMENTAL = 2


def _normalize_name(name: str | None) -> str:
    return (name or "").strip().lower()


def fetch_project_options(client: "ZohoTagsClient"):
    """
    Resolve the "End Customer" tag and its options WITH active/inactive
    status.

    The LIST endpoint (/settings/tags) only gives the tag_id and a CSV
    string of option names — no per-option status. So we use it just to
    find the tag_id, then call the DETAIL endpoint (/settings/tags/{id})
    which returns structured options carrying `is_active` / `status`.

    Returns (parent_tag_dict_or_None, [normalized options with is_active]).
    Shared by both sync and preview so they always see the same set.
    """
    tags_resp = client.list_tags()
    parent_tag = find_project_tag(tags_resp)
    if not parent_tag:
        return None, []

    tag_id = parent_tag.get("tag_id")
    detail_resp = client.get_tag_detail(tag_id)
    detail_tag = (
        detail_resp.get("reporting_tag")
        or detail_resp.get("tag")
        or parent_tag
    )
    options = normalize_detail_options(detail_tag)
    # Carry the detail tag forward so map_project_fields reads the right tag_id.
    return detail_tag, options


def _match_existing(
    projects_db: Session, zoho_tag_option_id: str, name: str
) -> Project | None:
    """
    1. Match by zoho_tag_option_id (stable after first sync).
    2. Else match by normalized name (first-sync bridge for already-existing
       WFMS projects that share their name with a Zoho tag option).
    """
    if zoho_tag_option_id:
        row = (
            projects_db.query(Project)
            .filter(Project.zoho_tag_option_id == zoho_tag_option_id)
            .first()
        )
        if row:
            return row
    if name:
        # Only bridge UN-linked WFMS projects by name. If a project already
        # has a different zoho_tag_option_id, don't steal it.
        row = (
            projects_db.query(Project)
            .filter(
                Project.name.ilike(name),
                Project.zoho_tag_option_id.is_(None),
            )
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
) -> ProjectZohoSyncLog:
    log = ProjectZohoSyncLog(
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
    log: ProjectZohoSyncLog,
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
    log.projects_fetched = fetched
    log.projects_created = created
    log.projects_updated = updated
    log.projects_failed = failed
    log.error_message = error_message
    log.error_payload = error_payload
    projects_db.commit()


def _upsert_one(
    projects_db: Session,
    employees_db: Session,
    parent_tag: dict,
    tag_option: dict,
    *,
    current_user: dict,
) -> str:
    """
    Upsert a single project. Returns 'created' or 'updated'.

    On INSERT, client_id stays NULL — admin will assign via the
    assign-client endpoint.
    """
    fields = map_project_fields(parent_tag, tag_option)
    zoho_tag_option_id = fields["zoho_tag_option_id"]

    existing = _match_existing(projects_db, zoho_tag_option_id, fields["name"])

    if existing:
        # Refresh from Zoho. Preserve client_id (admin set this). Zoho is
        # the source of truth for name, sync metadata, AND active status —
        # an option marked inactive in Zoho flips the WFMS project to
        # is_active=0; an option reactivated in Zoho flips it back to 1.
        existing.name = fields["name"]
        existing.zoho_tag_option_id = zoho_tag_option_id
        existing.zoho_tag_id = fields["zoho_tag_id"]
        existing.zoho_synced_at = fields["zoho_synced_at"]
        existing.is_active = fields["is_active"]
        projects_db.flush()
        return "updated"

    new_project = Project(
        id=generate_random_digit_id(employees_db),
        added_by=current_user["employee_id"],
        client_id=None,  # pending admin assignment
        **fields,  # includes is_active (mirrors Zoho's per-option status)
    )
    projects_db.add(new_project)
    projects_db.flush()
    return "created"


def sync_projects_from_zoho(
    *,
    employees_db: Session,
    projects_db: Session,
    current_user: dict,
    sync_type: str = "full",
):
    """
    Main entry for POST /project/sync/zoho.

    Behavior: ADDITIVE-ONLY. The sync inserts new projects and refreshes
    existing ones, but never deactivates anything. Reason: Zoho's
    /settings/tags endpoint (especially under Advanced Reporting Tags)
    returns degraded option metadata without stable IDs, so we use
    synthetic name-based IDs. That means a rename in Zoho is
    indistinguishable from a delete + new option — auto-soft-delete
    would be unsafe (would deactivate a real project after a rename,
    orphaning all its PO/bill references).

    FE enforces "preview before sync" to keep the admin in the loop on
    inserts. If a Zoho option is genuinely removed (not renamed), admin
    deletes the WFMS row manually via DELETE /project/{id}.

    sync_type: kept in the payload for audit-log consistency with vendor +
    client + inventory sync. Both 'full' and 'incremental' behave the
    same right now since soft-delete is disabled.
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

    fetched = created = updated = failed = 0
    zoho_ids_seen: set[str] = set()

    try:
        client = ZohoTagsClient(employees_db)
    except Exception as e:
        _close_log(
            projects_db,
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
        parent_tag, options = fetch_project_options(client)
        if not parent_tag:
            msg = (
                f"Parent reporting tag '{PROJECT_TAG_NAME}' not found in Zoho. "
                f"Check Zoho Settings → Reporting Tags."
            )
            _close_log(
                projects_db,
                log,
                status=SYNC_STATUS_FAILED,
                fetched=0,
                created=0,
                updated=0,
                failed=0,
                error_message=msg,
            )
            return ErrorResponse(code=4002, message=msg)

        for option in options:
            tag_option_id = option.get("tag_option_id")
            if not tag_option_id:
                continue

            try:
                fetched += 1
                zoho_ids_seen.add(tag_option_id)
                outcome = _upsert_one(
                    projects_db,
                    employees_db,
                    parent_tag,
                    option,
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
                    f"[project_zoho_sync] Failed tag_option_id={tag_option_id}: {e}"
                )

        final_status = SYNC_STATUS_PARTIAL if failed > 0 else SYNC_STATUS_SUCCESS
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
                f"Project sync completed. Fetched={fetched}, Created={created}, "
                f"Updated={updated}, Failed={failed}."
            ),
            data={
                "log_id": log.id,
                "tag_name": parent_tag.get("tag_name"),
                "fetched": fetched,
                "created": created,
                "updated": updated,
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
            failed=failed,
            error_message=str(e),
            error_payload=json.dumps({"traceback": traceback.format_exc()}),
        )
        return ErrorResponse(code=500, message=f"Project sync failed: {e}")


def get_latest_sync_status(projects_db: Session):
    """For the 'Last sync 2h ago' tile on the Projects page."""
    log = (
        projects_db.query(ProjectZohoSyncLog)
        .order_by(ProjectZohoSyncLog.id.desc())
        .first()
    )
    if not log:
        return SuccessResponse(
            code=200,
            message="No project sync has run yet.",
            data={"has_synced": False},
        )
    return SuccessResponse(
        code=200,
        message="Latest project sync status.",
        data={
            "has_synced": True,
            "log_id": log.id,
            "sync_type": log.sync_type,
            "status": log.status,
            "started_at": log.started_at,
            "completed_at": log.completed_at,
            "projects_fetched": log.projects_fetched,
            "projects_created": log.projects_created,
            "projects_updated": log.projects_updated,
            "projects_failed": log.projects_failed,
            "error_message": log.error_message,
        },
    )
