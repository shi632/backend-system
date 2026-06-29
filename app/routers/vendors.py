"""Vendor module routes — Zoho OAuth + sync + vendor list/detail/assign-type + work assignment."""

from typing import List

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.crud.vendors.bills.generate_bill import generate_vendor_bill
from app.crud.vendors.bills.get_bill_details import (
    get_bills_by_id,
    list_vendor_bills,
)
from app.crud.vendors.bills.sync_bills import sync_vendor_bills_from_zoho
from app.crud.vendors.toggle_login import toggle_vendor_login
from app.crud.vendors.vendor import (
    assign_vendor_type,
    get_all_vendors,
    get_vendor_by_id,
)
from app.crud.vendors.work_approvals.accept_l2 import l2_accept
from app.crud.vendors.work_approvals.approve_l1 import l1_approve
from app.crud.vendors.work_approvals.submit_l1 import submit_for_l1_review
from app.crud.vendors.work_operations.end_work import end_vendor_work
from app.crud.vendors.work_operations.get_vendor_work_assignments import (
    get_vendor_work_assignments,
)
from app.crud.vendors.work_operations.start_work import accept_vendor_work
from app.crud.vendors.work_operations.vendor_work_assignment import assign_vendor_work
from app.crud.vendors.zoho.oauth import (
    disconnect as zoho_disconnect,
    get_auth_url,
    get_connection_status,
    handle_callback,
)
from app.crud.vendors.zoho.sync import (
    get_latest_sync_status,
    sync_vendors_from_zoho,
)
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
    get_reimbursement_db,
)
from app.schemas.vendor_bills import (
    GenerateVendorBillRequest,
    VendorBillFilters,
)
from app.schemas.vendors import (
    AssignVendorType,
    SyncRequest,
    ToggleVendorLogin,
    VendorAssignWorkRequest,
    VendorFilters,
    VendorWorkAssignmentFilters,
    VendorWorkBatchAction,
)
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


# ─── Zoho OAuth (one-time connect) ───


@router.get("/zoho/auth-url", response_model=SuccessResponse)
def zoho_auth_url_route(
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Step 1 of the one-time Zoho connect flow.

    Returns `{ auth_url, redirect_uri }`. Frontend should redirect the admin
    (or open in a new tab) to `auth_url`. After the admin clicks **Allow** on
    Zoho's permission screen, Zoho redirects back to the configured
    `redirect_uri` with a `?code=<auth-code>` query param.

    The frontend grabs that code and passes it to `GET /vendor/zoho/callback`.
    """
    if not current_user.data:
        return current_user
    return get_auth_url()


@router.get("/zoho/callback", response_model=SuccessResponse)
def zoho_callback_route(
    code: str = Query(..., description="Auth code returned by Zoho in the redirect URL"),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Step 2 of the one-time Zoho connect flow.

    Pass the `code` value Zoho appended to your redirect URL (or the code the
    admin pasted into your input box). Backend exchanges it for a
    refresh_token and persists it in `zoho_credentials`. Any older active
    credential rows get auto-deactivated.

    The code is single-use and expires in ~10 minutes — call this endpoint
    immediately after getting the code. On expiry/reuse, returns 400 and the
    admin must restart from `/vendor/zoho/auth-url`.

    On success: response includes `credential_id` and `api_domain`.
    """
    if not current_user.data:
        return current_user
    return handle_callback(
        code=code,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/zoho/connection-status", response_model=SuccessResponse)
def zoho_connection_status_route(
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Tells the UI whether Zoho is already connected. Use this on Vendors page
    load to decide whether to show the "Connect Zoho" admin panel.

    Response data: `{ connected: bool, organization_id?, api_domain?, connected_at? }`.
    """
    if not current_user.data:
        return current_user
    return get_connection_status(employees_db)


@router.post("/zoho/disconnect", response_model=SuccessResponse)
def zoho_disconnect_route(
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Disconnect Zoho integration.

    - Best-effort revokes the stored refresh_token at Zoho's
      `/oauth/v2/token/revoke` endpoint.
    - Deactivates all active rows in `zoho_credentials` (sets `is_active = 0`).
    - After this, `/vendor/zoho/connection-status` returns `{ connected: false }`
      and any sync call will fail until the admin re-runs the connect flow
      (`/vendor/zoho/auth-url` → `/vendor/zoho/callback`).

    Idempotent — calling when already disconnected returns 200 with
    `revoked_count: 0`. Remote-revoke network errors are reported under
    `revoke_warnings` but do **not** prevent local disconnect.
    """
    if not current_user.data:
        return current_user
    return zoho_disconnect(
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.get("/zoho/chart-of-accounts", response_model=SuccessResponse)
def zoho_chart_of_accounts_route(
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    One-time helper — list the Zoho org's chart of accounts so you can pick
    the account_id of "Subcontractor" and paste it into ZOHO_SUBCONTRACTOR_ACCOUNT_ID.
    """
    if not current_user.data:
        return current_user
    from app.crud.vendors.zoho.client import ZohoBooksClient

    try:
        client = ZohoBooksClient(employees_db=employees_db)
        zoho_resp = client.list_chart_of_accounts(filter_by="AccountType.Expense")
    except RuntimeError as e:
        return SuccessResponse(code=502, message=f"Zoho fetch failed: {e}", success=False)

    accounts = [
        {
            "account_id": a.get("account_id"),
            "account_name": a.get("account_name"),
            "account_type": a.get("account_type"),
            "is_active": a.get("is_active"),
        }
        for a in (zoho_resp.get("chartofaccounts") or [])
    ]
    return SuccessResponse(
        code=200,
        message="Chart of accounts fetched. Pick the Subcontractor row's account_id.",
        data={"accounts": accounts},
    )


# ─── Zoho sync ───


@router.post("/sync/zoho", response_model=SuccessResponse)
def sync_zoho_route(
    payload: SyncRequest = SyncRequest(),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    "Sync Zoho" button on the Vendors page. Pulls vendor records (with the
    "Onaqt sync = yes" reporting tag) from Zoho Books and upserts them into
    our DB.

    **Body**:
    ```
    { "sync_type": "full" | "incremental" }
    ```
    - `full` (default) — fetches everything + soft-deletes vendors no longer on Zoho.
    - `incremental` — only modified-since-last-sync.

    OAuth must be connected first (see `/vendor/zoho/connection-status`).
    """
    if not current_user.data:
        return current_user
    return sync_vendors_from_zoho(
        employees_db=employees_db,
        current_user=current_user.data,
        sync_type=payload.sync_type,
    )


@router.get("/sync/zoho/status", response_model=SuccessResponse)
def sync_zoho_status_route(
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Latest vendor-sync run status. Use to show a "Last synced 2h ago"
    timestamp on the Vendors page header.
    """
    if not current_user.data:
        return current_user
    return get_latest_sync_status(employees_db)


# ─── Vendor list / detail / assign-type ───


@router.get("/all", response_model=SuccessResponse)
def get_all_vendors_route(
    filters: VendorFilters = Depends(),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Vendors page — paginated vendor list + 5 stat cards.

    **Filters**:
    - `search` — single ILIKE term across display_name, company_name,
      vendor_code, gst_number, email, mobile
    - `vendor_type` (CSV of names — e.g. "Service,Transporter")
    - `status` (CSV of status codes)
    - `gst_number` (CSV)
    - `pan_number` (CSV)
    - `is_active` — `1`=active (default), `0`=soft-deleted, omit for all
    - `page`, `page_size`

    **Per-vendor extras** (already merged into each row):
    - `task_progress`: `{ total, completed, pending }` — assignments by status
    - `pending_bill`: outstanding ₹ across active bills (sum of balances)
    - `sites_assigned`: array of site refs

    **Stats** (5 cards, GLOBAL — independent of filters/pagination):
    `total_vendors`, `active_this_month`, `zoho_synced`, `pending_approvals`,
    `bills_this_month`.
    """
    if not current_user.data:
        return current_user
    return get_all_vendors(
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
        filters=filters.dict(),
    )


@router.get("/{id:int}", response_model=SuccessResponse)
def get_vendor_by_id_route(
    id: int,
    txn_type: str = Query(
        default=None,
        description="CSV filter for transactions list: 'bill', 'payment', 'expense', 'vendor_credit'. Omit for all.",
    ),
    debug: bool = Query(
        default=False,
        description="If true, include transactions_errors in response (hidden by default).",
    ),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Vendor detail — full vendor profile + 4 stat cards + unified transaction list.

    **Stats** (4 cards, scoped to this vendor):
    - `open_bills`        — sum of unpaid bill balances
    - `overdue`           — sum of past-due bill balances
    - `paid_last_30_days` — paid amounts in the last 30 days (incl. partial payments)
    - `work_done`         — `{ completed, total }` from assignments (status 6 or 7 = completed)

    **Transactions** — unified array sorted by date desc. Each item has
    `type`, `id`, `label`, `reference`, `amount`, `status`, `date`. Types:
    - `bill` — from local DB, fast
    - `payment` — fetched live from Zoho
    - `expense` — fetched live from Zoho
    - `vendor_credit` — fetched live from Zoho

    Use `?txn_type=bill,payment` (CSV) to limit which types are returned —
    skipping types you don't need also skips their Zoho calls (faster page load).

    `?debug=true` exposes `transactions_errors` if any Zoho fetches failed
    (kept hidden by default for clean production responses).
    """
    if not current_user.data:
        return current_user
    return get_vendor_by_id(
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
        vendor_id=id,
        txn_type=txn_type,
        debug=debug,
    )


@router.post("/assign-type/{id:int}", response_model=SuccessResponse)
def assign_vendor_type_route(
    id: int,
    payload: AssignVendorType,
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    Assign or unassign a vendor's type using a fixed enum code.

    **Body**: `{ "vendor_type_code": <int> }` or `{ "vendor_type_code": null }` to unassign.

    **Valid codes**:
    - 1 = Service (Subcontractor)
    - 2 = Transporter
    - 3 = Monthly Cab
    - 4 = Procurement (Material)
    - 5 = Time Activity (Resource)
    """
    if not current_user.data:
        return current_user
    return assign_vendor_type(
        vendor_id=id,
        vendor_type_code=payload.vendor_type_code,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.post("/toggle-login/{id:int}", response_model=SuccessResponse)
def toggle_vendor_login_route(
    id: int,
    payload: ToggleVendorLogin,
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    Enable or disable a vendor's product login.

    **Body**: `{ "is_enabled": true }` or `{ "is_enabled": false }`.

    **First time enabling (`is_enabled=true` on a vendor whose `auth_id` is null)**:
    - Validates `vendor.email` is present (else 400 "no email").
    - Generates a 20-char password.
    - Registers the vendor in Supabase Auth.
    - Persists the returned `auth_id`, sets `is_enabled=1`, stamps `enabled_at`.
    - Emails the credentials to `vendor.email`.

    **Disabling (`is_enabled=false`)**: just flips the flag. The Supabase user
    is preserved so re-enabling later keeps the same credentials.

    **Re-enabling (`is_enabled=true` on a vendor whose `auth_id` already exists)**:
    just flips the flag back. No new password, no new email.

    Allowed roles: pm, ops, finance, admin.
    """
    if not current_user.data:
        return current_user
    return toggle_vendor_login(
        vendor_id=id,
        is_enabled=payload.is_enabled,
        employees_db=employees_db,
        current_user=current_user.data,
    )


# ─── Vendor work assignment (mirrors employee /work routes) ───


@router.post("/work/assign", response_model=SuccessResponse)
def assign_vendor_work_route(
    payload: List[VendorAssignWorkRequest],
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "create")),
):
    """
    Assign work to one or more vendors. Mirrors the employee /work/assign shape.

    **Body** — array of assignment groups. Each group:
    ```
    {
      "po_id": <int>,
      "client_id": <int>,
      "project_id": <int>,
      "circle_id": <int>,
      "vendor": [
        {
          "id": <vendor_id>,
          "site": [{ "id": <site_id> }, ...],
          "type": [
            {
              "id": <type_id>,
              "activity": [{ "id": <activity_id> }, ...]
            }
          ]
        }
      ]
    }
    ```

    Each unique (vendor + site + activity) combination becomes one row in
    `vendor_work_assignments` at status 1 (PENDING_ACCEPTANCE).

    **Response** — array of created assignment summaries with their new ids.
    """
    if not current_user.data:
        return current_user
    return assign_vendor_work(
        payload=payload,
        employees_db=employees_db,
        projects_db=projects_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.get("/work/all", response_model=SuccessResponse)
def get_vendor_work_assignments_route(
    filters: VendorWorkAssignmentFilters = Depends(),
    employees_db: Session = Depends(get_employees_db),
    projects_db: Session = Depends(get_projects_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    List vendor work assignments. Records are grouped by (vendor + site) for
    display, but every activity inside `type[].activities[]` carries its own
    `vendor_work_assignment_id` — that's what you pass to lifecycle endpoints.

    **Status codes** (use with `status` filter, CSV-supported, e.g. `status=4,5`):
    - `1` = PENDING_ACCEPTANCE — vendor hasn't accepted yet
    - `2` = IN_PROGRESS — vendor accepted, work ongoing
    - `3` = READY_TO_SUBMIT — vendor finished, awaiting submission
    - `4` = L1_REVIEW — submitted, waiting for PM/Ops review
    - `5` = L1_APPROVED — PM approved, awaiting Finance L2
    - `6` = L2_ACCEPTED — final, ready for billing
    - `7` = BILLED — included in a generated vendor bill (drops out of approval views)

    **Filters** (all CSV-supported where noted):
    - `status` (CSV) — see codes above
    - `vendor_id` (CSV)
    - `assigned_by` (CSV — employee_id of assigner)
    - `project_id`, `site_id`, `type_id`, `activity_id` (CSV)
    - `po_id` (CSV)
    - `circle_code` (CSV)
    - `from_date` / `to_date` (YYYY-MM-DD) — assignment created_at range
    - `date` (YYYY-MM-DD) — exact date
    - `visit_no` — numeric filter (use with `visit_no_filter` JSON for ranges)
    - `search` — ILIKE across activity name, site name, type name, vendor name, project name
    - `columns` (CSV) — subset of fields to return
    - `is_all` (bool) — return all rows without pagination
    - `page`, `page_size` — pagination

    **Response** also includes `status_counts` (one count per code) for tab badges.
    """
    if not current_user.data:
        return current_user
    return get_vendor_work_assignments(
        filters=filters.dict(),
        attendance_db=attendance_db,
        employees_db=employees_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


# ─── Vendor work lifecycle: accept / end ───


@router.post("/work/accept", response_model=SuccessResponse)
def accept_vendor_work_route(
    payload: VendorWorkBatchAction,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    Vendor accepts assigned work. Moves status `1 (PENDING_ACCEPTANCE) → 2 (IN_PROGRESS)`.

    **Body**:
    ```
    { "vendor_work_assignment_ids": [<id>, ...], "remarks": "<optional>" }
    ```

    Per-assignment — only the IDs you send move; partial selections are supported.
    Also creates a `vendor_work_progress` row per accepted assignment.

    Errors per row come back in `data.errors`; succeeded ids in `data.succeeded_ids`.
    """
    if not current_user.data:
        return current_user
    return accept_vendor_work(
        vendor_work_assignment_ids=payload.vendor_work_assignment_ids,
        remarks=payload.remarks,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/work/end", response_model=SuccessResponse)
def end_vendor_work_route(
    payload: VendorWorkBatchAction,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    Vendor ends the work. Moves status `2 (IN_PROGRESS) → 3 (READY_TO_SUBMIT)`.

    **Body**:
    ```
    { "vendor_work_assignment_ids": [<id>, ...], "remarks": "<optional>" }
    ```

    Per-assignment. Stamps the latest `vendor_work_progress` row with `ended_at`.
    """
    if not current_user.data:
        return current_user
    return end_vendor_work(
        vendor_work_assignment_ids=payload.vendor_work_assignment_ids,
        remarks=payload.remarks,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


# ─── Vendor work approvals: submit-l1 / approve-l1 / accept-l2 ───


@router.post("/work-approvals/submit-l1", response_model=SuccessResponse)
def submit_l1_route(
    payload: VendorWorkBatchAction,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    Submit completed work for L1 review. Moves status `3 (READY_TO_SUBMIT) → 4 (L1_REVIEW)`.

    **Body**:
    ```
    { "vendor_work_assignment_ids": [<id>, ...], "remarks": "<optional>" }
    ```

    Per-assignment. Inserts one `vendor_work_approvals` row (status=0=pending) per
    assignment, tagging it with the submitter's role (admin/pm/ops/finance).

    Allowed roles: pm, ops, finance, admin.
    """
    if not current_user.data:
        return current_user
    return submit_for_l1_review(
        vendor_work_assignment_ids=payload.vendor_work_assignment_ids,
        remarks=payload.remarks,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/work-approvals/approve-l1", response_model=SuccessResponse)
def approve_l1_route(
    payload: VendorWorkBatchAction,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    L1 approval. Moves status `4 (L1_REVIEW) → 5 (L1_APPROVED)`.

    **Body**:
    ```
    { "vendor_work_assignment_ids": [<id>, ...], "remarks": "<optional>" }
    ```

    Per-assignment. Updates the existing pending approval row (matched by
    `vendor_work_assignment_id`), flips it to status=1=approved, stamps the
    approver's actual role and `approved_at`.

    Allowed roles: pm, ops, finance, admin.
    """
    if not current_user.data:
        return current_user
    return l1_approve(
        vendor_work_assignment_ids=payload.vendor_work_assignment_ids,
        remarks=payload.remarks,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


@router.post("/work-approvals/accept-l2", response_model=SuccessResponse)
def accept_l2_route(
    payload: VendorWorkBatchAction,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    L2 acceptance — final approval. Moves status `5 (L1_APPROVED) → 6 (L2_ACCEPTED)`.

    **Body**:
    ```
    { "vendor_work_assignment_ids": [<id>, ...], "remarks": "<optional>" }
    ```

    Per-assignment. Inserts a fresh `vendor_work_approvals` row tagged with the
    L2 approver's role (typically admin/finance). After this, the assignment is
    eligible to be billed via `POST /vendor/bills/generate`.

    Allowed roles: pm, ops, finance, admin.
    """
    if not current_user.data:
        return current_user
    return l2_accept(
        vendor_work_assignment_ids=payload.vendor_work_assignment_ids,
        remarks=payload.remarks,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
    )


# ─── Vendor bills (Zoho-backed) ───


@router.post("/bills/generate", response_model=SuccessResponse)
def generate_vendor_bill_route(
    payload: GenerateVendorBillRequest,
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    projects_db: Session = Depends(get_projects_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "create")),
):
    """
    Generate a vendor bill on Zoho Books from picked L2_ACCEPTED assignments.

    **Body**:
    ```
    {
      "vendor_work_assignment_ids": [<id>, ...],   // all must belong to ONE vendor at status=6
      "bill_number": "INV-VEN-9921",               // vendor's invoice number (Zoho Bill# field)
      "bill_date": "2026-04-30",                   // YYYY-MM-DD, required
      "due_date": "2026-05-30",                    // optional
      "notes": "April 1st half"                    // optional
    }
    ```

    Backend builds a Zoho /bills payload with one line item per assignment
    (rate from po_type_activities.amount, no tax — admin adds GST on Zoho).
    On success: persists the bill locally + flips all included assignments to
    status=7 (BILLED).

    `bill_number` must be unique per vendor. Allowed roles: pm, ops, finance, admin.
    """
    if not current_user.data:
        return current_user
    return generate_vendor_bill(
        vendor_work_assignment_ids=payload.vendor_work_assignment_ids,
        bill_number=payload.bill_number,
        bill_date=payload.bill_date,
        due_date=payload.due_date,
        notes=payload.notes,
        employees_db=employees_db,
        attendance_db=attendance_db,
        projects_db=projects_db,
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
    )


@router.get("/bills", response_model=SuccessResponse)
def list_vendor_bills_route(
    filters: VendorBillFilters = Depends(),
    employees_db: Session = Depends(get_employees_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    List vendor bills + 5 stat cards + status counts.

    **Status filter** (`status` param, CSV of int codes — single source of truth
    is Zoho's bill status, mapped to these 3 codes):
    - `1` = **Synced**          → bill synced from Zoho, unpaid (Zoho: open / overdue)
    - `2` = **Synced & Paid**   → bill fully paid               (Zoho: paid)
    - `3` = **Partially Paid**  → partial payment received      (Zoho: partially_paid)

    Pass e.g. `?status=1` for unpaid, `?status=1,3` for unpaid + partially paid.
    Omit to fetch all. Voided/deleted bills are soft-deleted and never returned.

    **Other filters**:
    - `vendor_id` (CSV)
    - `vendor_type` (CSV of int codes 1..5 OR names — Service / Transporter / etc.)
    - `from_date` / `to_date` (YYYY-MM-DD) — `bill_date` range
    - `period` — convenience preset: `this_month` | `last_month` | `last_30_days`
    - `search` — ILIKE on `bill_number` + vendor name/company name
    - `page`, `page_size` — pagination
    - `is_export` (bool) — return all rows flat for CSV/Excel (no pagination)
    - `columns` (CSV, only with is_export) — restrict to these column names

    **Stats** (5 cards, GLOBAL — don't change with filters):
    `total_bills`, `synced_amount`, `partially_paid_amount`, `paid_this_month`, `overdue_amount`

    **status_counts** (GLOBAL): `{ "all": N, "1": X, "2": Y, "3": Z }`.

    Each row's `status` is `{ code: <1|2|3|null>, label: "Synced"|"Synced & Paid"|"Partially Paid"|<raw label> }`.
    """
    if not current_user.data:
        return current_user
    return list_vendor_bills(
        filters=filters.dict(),
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
    )


@router.post("/bills/sync", response_model=SuccessResponse)
def sync_vendor_bills_route(
    employees_db: Session = Depends(get_employees_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    projects_db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "edit")),
):
    """
    "Sync Zoho" button on the Bills page. Refreshes every active local bill
    from Zoho — pulls latest `sub_total`, `tax_amount`, `billed_amount`,
    `balance`, `zoho_status`. Maps Zoho status to our 3 codes:
    open/overdue → 1 (Synced), paid → 2 (Synced & Paid),
    partially_paid → 3 (Partially Paid). Voided bills get soft-deleted.

    Also writes each bill's line_items[] into `inventory_bill_lines`
    (projects DB) so the Inventory Movement Log can show each item's most
    recent bill_number under the `reference` column.

    No body needed. Response carries `{updated, paid_now, voided_now, errors}`.

    Use this as a fallback when webhooks are missed (server downtime, network
    blip). Webhooks normally keep things fresh automatically.
    """
    if not current_user.data:
        return current_user
    return sync_vendor_bills_from_zoho(
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
        projects_db=projects_db,
        current_user=current_user.data,
    )


@router.get("/bills/{bill_id:int}", response_model=SuccessResponse)
def get_vendor_bill_detail_route(
    bill_id: int,
    employees_db: Session = Depends(get_employees_db),
    reimbursement_db: Session = Depends(get_reimbursement_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("vendor", "view")),
):
    """
    Bill detail. Header (totals, status, vendor, period, generated_by, etc.)
    comes from our local DB. Line items (`items[]`) are pulled live from
    Zoho on every call so they're always current.

    Each item is annotated with `vendor_work_assignment_id` from our link
    table so the frontend can navigate back to the source assignment.
    """
    if not current_user.data:
        return current_user
    return get_bills_by_id(
        bill_id=bill_id,
        employees_db=employees_db,
        reimbursement_db=reimbursement_db,
        current_user=current_user.data,
    )


