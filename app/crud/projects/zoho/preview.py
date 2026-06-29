"""
Dry-run preview for the project Zoho sync.

GET /project/sync/zoho/preview pulls every option under the "End Customer"
reporting tag and reports exactly what `POST /project/sync/zoho` *would*
do — without writing anything.

Categories:
  to_link           — Zoho option matches an existing WFMS project by name,
                      not yet linked. Real sync will UPDATE that row + fill
                      zoho_tag_option_id (existing client_id preserved).
  already_linked    — Already bridged. Real sync just refreshes name.
  to_insert         — Zoho option has no WFMS match. Real sync will INSERT
                      with client_id=NULL — admin must assign later.
  conflict          — WFMS row matches by name but is already linked to a
                      DIFFERENT zoho_tag_option_id. Investigate before sync.
  unlinked_local    — Active WFMS projects with no Zoho counterpart.
                      Informational only — real sync does NOT delete these.
"""

from sqlalchemy.orm import Session

from app.crud.projects.zoho.client import ZohoTagsClient
from app.crud.projects.zoho.mapper import PROJECT_TAG_NAME
from app.crud.projects.zoho.sync import _normalize_name, fetch_project_options
from app.models.model import Project
from app.utils.response import ErrorResponse, SuccessResponse


def preview_project_sync_from_zoho(
    *,
    employees_db: Session,
    projects_db: Session,
):
    """
    Read-only breakdown of what the real sync would do. Each entry carries
    `zoho_is_active` so the admin can see which options will land (or be
    updated to) inactive in WFMS.
    """
    try:
        client = ZohoTagsClient(employees_db)
    except Exception as e:
        return ErrorResponse(code=4001, message=str(e))

    try:
        parent_tag, options = fetch_project_options(client)
    except Exception as e:
        return ErrorResponse(code=500, message=f"Zoho fetch failed: {e}")

    if not parent_tag:
        return ErrorResponse(
            code=4002,
            message=(
                f"Parent reporting tag '{PROJECT_TAG_NAME}' not found in Zoho. "
                f"Check Zoho Settings → Reporting Tags."
            ),
        )

    to_link: list[dict] = []
    already_linked: list[dict] = []
    to_insert: list[dict] = []
    conflicts: list[dict] = []

    zoho_option_ids: set[str] = set()
    zoho_names_seen: set[str] = set()

    for option in options:
        tag_option_id = option.get("tag_option_id")
        if not tag_option_id:
            continue
        zoho_option_ids.add(tag_option_id)
        zoho_name = (option.get("tag_option_name") or "").strip()
        zoho_is_active = option.get("is_active", 1)
        zoho_names_seen.add(_normalize_name(zoho_name))

        # Match by tag_option_id first
        wfms_by_id = (
            projects_db.query(Project)
            .filter(Project.zoho_tag_option_id == tag_option_id)
            .first()
        )
        if wfms_by_id:
            already_linked.append(
                {
                    "wfms_id": wfms_by_id.id,
                    "wfms_name": wfms_by_id.name,
                    "wfms_client_id": wfms_by_id.client_id,
                    "wfms_is_active": wfms_by_id.is_active,
                    "zoho_tag_option_id": tag_option_id,
                    "zoho_name": zoho_name,
                    "zoho_is_active": zoho_is_active,
                }
            )
            continue

        # Match by name (only if WFMS row isn't already linked elsewhere)
        wfms_by_name = (
            projects_db.query(Project)
            .filter(Project.name.ilike(zoho_name))
            .first()
        )
        if wfms_by_name:
            if (
                wfms_by_name.zoho_tag_option_id
                and wfms_by_name.zoho_tag_option_id != tag_option_id
            ):
                conflicts.append(
                    {
                        "wfms_id": wfms_by_name.id,
                        "wfms_name": wfms_by_name.name,
                        "existing_zoho_tag_option_id": wfms_by_name.zoho_tag_option_id,
                        "new_zoho_tag_option_id": tag_option_id,
                        "new_zoho_name": zoho_name,
                        "message": "WFMS row already linked to a different Zoho tag option",
                    }
                )
                continue
            to_link.append(
                {
                    "wfms_id": wfms_by_name.id,
                    "wfms_name": wfms_by_name.name,
                    "wfms_client_id": wfms_by_name.client_id,
                    "wfms_is_active": wfms_by_name.is_active,
                    "zoho_tag_option_id": tag_option_id,
                    "zoho_name": zoho_name,
                    "zoho_is_active": zoho_is_active,
                }
            )
            continue

        # No match → would be inserted with client_id=NULL
        to_insert.append(
            {
                "zoho_tag_option_id": tag_option_id,
                "zoho_name": zoho_name,
                "zoho_is_active": zoho_is_active,
                "note": (
                    "Will be inserted with client_id=NULL "
                    f"(is_active={zoho_is_active}, mirrors Zoho); "
                    "admin assigns client via POST /project/{id}/assign-client."
                ),
            }
        )

    # Active WFMS projects with no Zoho counterpart (by either id or name).
    unlinked_local_rows = (
        projects_db.query(Project)
        .filter(
            Project.is_active == 1,
            Project.zoho_tag_option_id.is_(None),
        )
        .all()
    )
    unlinked_local = [
        {
            "wfms_id": p.id,
            "wfms_name": p.name,
            "wfms_client_id": p.client_id,
        }
        for p in unlinked_local_rows
        if _normalize_name(p.name) not in zoho_names_seen
    ]

    return SuccessResponse(
        code=200,
        message="Preview generated — no data was written.",
        data={
            "tag_filter": {
                "name": PROJECT_TAG_NAME,
                "note": "Only options under this Zoho reporting tag become WFMS projects.",
            },
            "summary": {
                "to_link": len(to_link),
                "already_linked": len(already_linked),
                "to_insert": len(to_insert),
                "conflicts": len(conflicts),
                "unlinked_local": len(unlinked_local),
            },
            "to_link": to_link,
            "already_linked": already_linked,
            "to_insert": to_insert,
            "conflicts": conflicts,
            "unlinked_local": unlinked_local,
        },
    )
