"""Vendor trips routes — Mileage page CRUD (create + list + detail only for now)."""

import json
from typing import Dict

from fastapi import APIRouter, Depends, Path, Request, UploadFile
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.crud.vendors.bills.generate_trip_bill import generate_vendor_trip_bill
from app.crud.vendors.trips.accept_l2 import l2_accept_trip
from app.crud.vendors.trips.approve_l1 import l1_approve_trip
from app.crud.vendors.trips.create_trip import create_vendor_trip
from app.crud.vendors.trips.end_trip import end_vendor_trip
from app.crud.vendors.trips.get_trip_details import (
    get_trip_by_id,
    list_vendor_trips,
)
from app.crud.vendors.trips.start_trip import accept_vendor_trip
from app.crud.vendors.trips.submit_l1 import submit_trip_for_l1_review
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
    get_reimbursement_db,
)
from app.schemas.vendor_bills import GenerateTripBillRequest
from app.schemas.vendor_trips import TripBatchAction, TripFilters, TripFormPayload
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import ErrorResponse, SuccessResponse

router = APIRouter()


# Helper — extract JSON payload + file fields from a multipart form
# (mirrors /claim/create-claim)
async def _parse_trip_multipart(request: Request):
    form = await request.form()
    raw_payload = form.get("data")
    if not raw_payload:
        return None, None, ErrorResponse(code=400, message="Missing form field: data")
    try:
        payload_dict = json.loads(raw_payload)
    except Exception:
        return None, None, ErrorResponse(code=400, message="Invalid JSON in form field: data")
    try:
        payload = TripFormPayload.model_validate(payload_dict)
    except ValidationError as ve:
        first = ve.errors()[0]["msg"] if ve.errors() else "Invalid payload."
        return (
            None,
            None,
            ErrorResponse(code=400, message=first, data={"errors": ve.errors()}),
        )

    files_by_key: Dict[str, UploadFile] = {}
    for key, value in form.multi_items():
        if isinstance(value, (UploadFile, StarletteUploadFile)) or hasattr(value, "filename"):
            files_by_key[key] = value
            if key.startswith("file_"):
                files_by_key[key[5:]] = value
    return payload, files_by_key, None


@router.post("", response_model=SuccessResponse)
async def create_vendor_trip_route(
    request: Request,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "create")),
):
    """
    Create a vendor trip (multipart form).

    Form fields:
      - `data`: JSON string matching TripFormPayload
      - `file_start_odometer`, `file_end_odometer`: optional UploadFile attachments

    Set `is_draft=true` in the JSON to save as draft (status 0). Otherwise
    the trip is submitted (status 1 = PENDING_ACCEPTANCE).

    Vendor type drives expected fields:
    - Transporter: multi-leg route, cargo + weight
    - Monthly Cab: single from→to, no cargo/weight

    Both vendor types use this same endpoint — backend reads vendor's type
    from the picked vendor_id.

    Site IDs in legs (`from_site_id`, `to_site_id`) are validated against the
    master sites table in the projects DB. Missing/inactive site IDs are rejected.
    """
    if not current_user.data:
        return current_user
    payload, files_by_key, err = await _parse_trip_multipart(request)
    if err is not None:
        return err
    return create_vendor_trip(
        payload=payload,
        files_by_key=files_by_key,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.get("", response_model=SuccessResponse)
def list_vendor_trips_route(
    filters: TripFilters = Depends(),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Mileage page list.

    **Tabs / filters** — `status` is CSV of codes:
      0=DRAFT, 1=PENDING_ACCEPTANCE, 2=IN_PROGRESS, 3=READY_TO_SUBMIT,
      4=L1_REVIEW, 5=L1_APPROVED, 6=L2_ACCEPTED, 7=BILLED

    **Other filters**: vendor_id (CSV), vendor_type (CSV of names —
    'Transporter,Monthly Cab'), from_date, to_date, period preset
    (this_month/last_month/last_30_days), vehicle_no, driver_name, search,
    is_export.

    **Stats** (5 cards, GLOBAL — independent of filters/pagination):
    `total_trips`, `total_kms`, `billable_amount`, `unbilled_trips`,
    `active_vehicles`.
    """
    if not current_user.data:
        return current_user
    return list_vendor_trips(
        filters=filters.dict(),
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.get("/{trip_id:int}", response_model=SuccessResponse)
def get_trip_by_id_route(
    trip_id: int = Path(..., description="Trip id"),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Trip detail — header + legs + attachments + status.

    Each leg's `from_site` / `to_site` (when set) is hydrated to
    `{ id, site_id, name }` from the master sites table — `site_id` is the
    code string (e.g. "HR-001"), `name` is the human-readable site name.
    """
    if not current_user.data:
        return current_user
    return get_trip_by_id(
        trip_id=trip_id,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


# ──────────────────────────────────────────────────────────────────────
# Trip approval lifecycle (parallel to /vendor/work/* but trip-keyed).
# All actions performed by the ops team — vendor never calls these directly.
# Role gate currently allows {pm, ops, finance, admin}; tighten per-endpoint
# once role rules are finalized.
# ──────────────────────────────────────────────────────────────────────


@router.post("/accept", response_model=SuccessResponse)
def accept_trip_route(
    payload: TripBatchAction,
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    Accept submitted trip(s). Status `1 (PENDING_ACCEPTANCE) → 2 (IN_PROGRESS)`.
    Done by ops team on behalf of the vendor.
    Body: `{ vendor_transport_trip_ids: [<id>...], remarks: "<optional>" }`.
    """
    if not current_user.data:
        return current_user
    return accept_vendor_trip(
        vendor_transport_trip_ids=payload.vendor_transport_trip_ids,
        remarks=payload.remarks,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/end", response_model=SuccessResponse)
def end_trip_route(
    payload: TripBatchAction,
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """End trip(s). Status `2 (IN_PROGRESS) → 3 (READY_TO_SUBMIT)`. Ops action."""
    if not current_user.data:
        return current_user
    return end_vendor_trip(
        vendor_transport_trip_ids=payload.vendor_transport_trip_ids,
        remarks=payload.remarks,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/submit-l1", response_model=SuccessResponse)
def submit_l1_route(
    payload: TripBatchAction,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """Submit trip(s) for L1 review. Status `3 → 4`."""
    if not current_user.data:
        return current_user
    return submit_trip_for_l1_review(
        vendor_transport_trip_ids=payload.vendor_transport_trip_ids,
        remarks=payload.remarks,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/approve-l1", response_model=SuccessResponse)
def approve_l1_route(
    payload: TripBatchAction,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """L1 approve trip(s). Status `4 → 5`."""
    if not current_user.data:
        return current_user
    return l1_approve_trip(
        vendor_transport_trip_ids=payload.vendor_transport_trip_ids,
        remarks=payload.remarks,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/accept-l2", response_model=SuccessResponse)
def accept_l2_route(
    payload: TripBatchAction,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """L2 accept trip(s) — final approval. Status `5 → 6`. Trip becomes billable."""
    if not current_user.data:
        return current_user
    return l2_accept_trip(
        vendor_transport_trip_ids=payload.vendor_transport_trip_ids,
        remarks=payload.remarks,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


# ──────────────────────────────────────────────────────────────────────
# Bill generation for trips — parallel to /vendor/bills/generate but
# keyed off vendor_transport_trip ids instead of vendor_work_assignment ids.
# ──────────────────────────────────────────────────────────────────────


@router.post("/generate-bill", response_model=SuccessResponse)
def generate_trip_bill_route(
    payload: GenerateTripBillRequest,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "create")),
):
    """
    Generate a vendor trip bill on Zoho Books from picked L2_ACCEPTED trips.

    **Body**:
    ```
    {
      "vendor_transport_trip_ids": [<id>, ...],   // all from ONE vendor at status=6
      "bill_number": "INV-TRP-1029",              // vendor's invoice number (Zoho Bill# field)
      "bill_date": "2026-04-30",                  // YYYY-MM-DD, required
      "due_date": "2026-05-30",                   // optional
      "notes": "April mileage"                    // optional
    }
    ```

    Backend builds a Zoho /bills payload with one line item per trip
    (rate = trip_amount, no tax — admin adds GST on Zoho). On success:
    persists the bill locally with `bill_type='transport'` + flips all included
    trips to status=7 (BILLED).

    `bill_number` must be unique per vendor. Trips can only be billed once —
    re-billing is rejected if any trip already has a `vendor_bill_id`.
    Allowed roles: pm, ops, finance, admin.
    """
    if not current_user.data:
        return current_user
    return generate_vendor_trip_bill(
        vendor_transport_trip_ids=payload.vendor_transport_trip_ids,
        bill_number=payload.bill_number,
        bill_date=payload.bill_date,
        due_date=payload.due_date,
        notes=payload.notes,
        employees_db=employees_db,
        attendance_db=attendance_db,
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
    )
