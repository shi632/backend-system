"""
Trips module helpers — role gating, file uploads, KM math.

Status code constants live in `app.crud.vendors.trips.constants`
(`VendorTripStatus`). This file holds the non-constant helpers.

For attachments we follow the same pattern as create_claim — files come
in via multipart, we save them to static/trip_attachments/<trip_id>/.
"""

import os
from datetime import datetime
from typing import Optional
from uuid import uuid4


TRIP_UPLOAD_BASE = os.path.join("static", "trip_attachments")


# Same role gate as work approvals
_ALLOWED_ROLES = {"pm", "ops", "finance", "admin"}


def is_role_allowed_for_trips(current_user) -> bool:
    if not isinstance(current_user, dict):
        return False
    role = str(current_user.get("role", "")).strip().lower()
    return role in _ALLOWED_ROLES


def save_trip_attachment(trip_id: int, slot: str, upload) -> Optional[str]:
    """
    Save one uploaded file to disk and return the file path.

    `slot` is a label used in the filename (e.g. "start_odometer", "end_odometer").
    `upload` is a Starlette/FastAPI UploadFile.
    Returns None if no upload provided.
    """
    if upload is None:
        return None
    upload_dir = os.path.join(TRIP_UPLOAD_BASE, str(trip_id))
    os.makedirs(upload_dir, exist_ok=True)
    ext = os.path.splitext(getattr(upload, "filename", "") or "")[1]
    filename = f"trip_{trip_id}_{slot}_{uuid4().hex}{ext}"
    file_path = os.path.join(upload_dir, filename)
    try:
        upload.file.seek(0)
    except Exception:
        pass
    with open(file_path, "wb") as f:
        f.write(upload.file.read())
    return file_path


def compute_total_km(legs) -> float:
    """Sum leg_km across all legs, defaulting to 0."""
    total = 0.0
    for leg in legs or []:
        leg_km = getattr(leg, "leg_km", None) if not isinstance(leg, dict) else leg.get("leg_km")
        if leg_km is None:
            from_o = (
                getattr(leg, "from_odometer", None)
                if not isinstance(leg, dict)
                else leg.get("from_odometer")
            )
            to_o = (
                getattr(leg, "to_odometer", None)
                if not isinstance(leg, dict)
                else leg.get("to_odometer")
            )
            if from_o is not None and to_o is not None:
                leg_km = max(0.0, float(to_o) - float(from_o))
            else:
                leg_km = 0.0
        total += float(leg_km or 0)
    return round(total, 2)


def now_utc() -> datetime:
    return datetime.utcnow()
