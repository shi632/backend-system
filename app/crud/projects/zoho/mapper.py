"""
Helpers to extract project-relevant data from Zoho reporting tags.

Zoho's `/settings/tags` returns a list of all tags. We filter to the
parent tag whose name matches our project tag (default "End Customer"),
then each of its `tag_options` becomes one WFMS project.
"""

# Name of the parent reporting tag in Zoho whose options map to WFMS
# projects. Matched case-insensitively. Pulled into a constant so we can
# move it to env config later without hunting through code.
PROJECT_TAG_NAME = "End Customer"


def find_project_tag(zoho_tags_response: dict) -> dict | None:
    """
    Pick the parent tag named PROJECT_TAG_NAME (case-insensitive) out of
    the /settings/tags response. Returns the whole tag dict (with its
    `tag_options` array) or None if not found.
    """
    target = PROJECT_TAG_NAME.strip().lower()
    tags = (
        zoho_tags_response.get("reporting_tags")
        or zoho_tags_response.get("tags")
        or []
    )
    for tag in tags:
        name = (tag.get("tag_name") or "").strip().lower()
        if name == target:
            return tag
    return None


def normalize_options(parent_tag: dict) -> list[dict]:
    """
    Return the parent tag's options as a uniform list of dicts:
        [{"tag_option_id": "...", "tag_option_name": "..."}, ...]

    Zoho's /settings/tags responses vary in shape:
      - Some orgs return tag_options as a list of dicts with full IDs.
      - Some return just a list of strings (option names, no IDs).
      - When Advanced Reporting Tags is enabled, the legacy endpoint
        degrades to returning tag_options as a **single CSV string**
        (e.g. "airtel-4g,airtel_pbi,jio,test"). We split that.
      - Some omit the id field on individual options.

    When no `tag_option_id` is available, we fall back to using the
    normalized option name as the synthetic id. That makes the link
    stable as long as the option is not renamed in Zoho. (Renames will
    break the link — admin would need to re-run the sync to re-bridge.)
    """
    raw_options = parent_tag.get("tag_options") or parent_tag.get("options") or []

    # Advanced-Reporting-Tags-enabled orgs return tag_options as a single
    # CSV string instead of a list. Split it.
    if isinstance(raw_options, str):
        raw_options = [s.strip() for s in raw_options.split(",") if s.strip()]

    normalized: list[dict] = []
    for opt in raw_options:
        if isinstance(opt, dict):
            name = (opt.get("tag_option_name") or opt.get("option_name") or "").strip()
            option_id = opt.get("tag_option_id") or opt.get("option_id")
        elif isinstance(opt, str):
            name = opt.strip()
            option_id = None
        else:
            # Unknown shape — skip silently
            continue
        if not name:
            continue
        # Fall back to name as synthetic id when Zoho doesn't provide one.
        if not option_id:
            option_id = f"name::{name.lower()}"
        normalized.append(
            {"tag_option_id": option_id, "tag_option_name": name}
        )
    return normalized


def normalize_detail_options(detail_tag: dict) -> list[dict]:
    """
    Read the structured tag_options from the /settings/tags/{id} DETAIL
    endpoint.

    Unlike the LIST endpoint (which under Advanced Reporting Tags degrades
    to a CSV string of names with NO per-option status), the DETAIL endpoint
    returns each option as a dict carrying tag_option_id, tag_option_name,
    and a per-option `is_active` / `status`.

    Returns a uniform list:
        [{"tag_option_id": "...", "tag_option_name": "...", "is_active": 1|0}]

    `is_active` mirrors Zoho's per-option status (1 = active, 0 = inactive).

    Id scheme: we keep the synthetic "name::<lowercase>" id (NOT Zoho's
    real tag_option_id) so projects synced under the older CSV-based flow
    keep matching by id — no duplicate rows on the transition.
    """
    raw_options = detail_tag.get("tag_options") or []

    # Defensive: if the detail endpoint ever also degrades to a CSV string,
    # split it and assume every option is active (no status available).
    if isinstance(raw_options, str):
        raw_options = [
            {"tag_option_name": s.strip(), "is_active": True}
            for s in raw_options.split(",")
            if s.strip()
        ]

    normalized: list[dict] = []
    for opt in raw_options:
        if isinstance(opt, str):
            opt = {"tag_option_name": opt, "is_active": True}
        elif not isinstance(opt, dict):
            continue

        name = (opt.get("tag_option_name") or opt.get("option_name") or "").strip()
        if not name:
            continue

        # Prefer explicit boolean is_active; fall back to the status string.
        if "is_active" in opt:
            is_active = 1 if opt.get("is_active") else 0
        else:
            is_active = (
                0
                if str(opt.get("status") or "").strip().lower() == "inactive"
                else 1
            )

        normalized.append(
            {
                "tag_option_id": f"name::{name.lower()}",
                "tag_option_name": name,
                "is_active": is_active,
            }
        )
    return normalized


def map_project_fields(parent_tag: dict, tag_option: dict) -> dict:
    """
    Build the column dict for a WFMS `projects` row from a single Zoho
    tag option under the project tag.

    The `tag_option` must already be normalized to the canonical
    {tag_option_id, tag_option_name, is_active} shape — use
    `normalize_detail_options` before passing.

    Returns ONLY the fields sync writes — NOT `id` (sync caller fills it),
    NOT `client_id` (NULL on insert; admin assigns later), NOT `added_by`
    (sync caller fills it from current_user).

    `is_active` mirrors Zoho's per-option status so a project marked
    inactive in Zoho lands (or is updated to) is_active=0 in WFMS.
    """
    from datetime import datetime  # local import keeps mapper.py importable in any context

    return {
        "name": (tag_option.get("tag_option_name") or "").strip(),
        "zoho_tag_option_id": tag_option.get("tag_option_id"),
        "zoho_tag_id": parent_tag.get("tag_id"),
        "is_active": tag_option.get("is_active", 1),
        "zoho_synced_at": datetime.utcnow(),
    }
