"""Database queries that hydrate the per-bucket cost numbers used by the
Work Done module.

Each fetcher is intentionally small and returns a plain mapping so the
caller (``work_done_records`` / ``work_done_submissions``) can join the
pieces together in Python without forcing cross-database SQL joins.

Buckets covered here:
    - salary    -> per (work_site_id, employee_id)
    - material  -> per work_site_id (inventory OUT consumption value)
    - vendor    -> per work_site_id (vendor service bills)
    - transport -> per work_site_id (vendor transport trip bills)

Claims are still fetched by ``data_fetchers.fetch_claims_disbursement_data``
because that path was already in production. The two sit side-by-side.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.crud.work_done.calculations import (
    SALARY_HOURS_PER_DAY,
    calculate_inventory_material_cost,
    calculate_salary_cost,
    calculate_vendor_service_cost,
    calculate_vendor_transport_cost,
)
from app.models.model import (
    AssignWork,
    EmployeeSalary,
    InventoryItem,
    InventoryItemMovement,
    VendorBill,
    VendorBillAssignment,
    VendorBillTrip,
    VendorTransportTrip,
    VendorTransportTripLeg,
    VendorWorkAssignment,
    WorkProgress,
    WorkSite,
)


# ---------------------------------------------------------------------------
# 1. Salary cost
# ---------------------------------------------------------------------------


def _decrypt_monthly_ctc_map(
    salary_db: Session,
    employee_ids: Iterable[int],
) -> Dict[int, float]:
    """Return ``{employee_id: monthly_ctc_float}`` for the latest active salary.

    Mirrors the pattern used by the workforce-cost report — a failure to
    decrypt one row never blanks the rest (silent zero).
    """
    ids = list({int(e) for e in employee_ids if e is not None})
    if not ids:
        return {}

    rows = (
        salary_db.query(EmployeeSalary)
        .filter(
            EmployeeSalary.employee_id.in_(ids),
            EmployeeSalary.is_active == 1,
        )
        .all()
    )

    # Pick the latest effective row per employee.
    latest: Dict[int, EmployeeSalary] = {}
    for r in rows:
        existing = latest.get(int(r.employee_id))
        if existing is None or r.effective_from > existing.effective_from:
            latest[int(r.employee_id)] = r

    if not latest:
        return {}

    # Decrypt only when actually needed (KMS unwrap is the expensive op).
    from app.utils.encryption import get_encryption_service

    enc = get_encryption_service()

    def _decrypt_one(item):
        emp_id, rec = item
        try:
            dek = enc.unwrap_dek(rec.dek_wrapped)
            plaintext = enc.decrypt_field(rec.ctc_monthly_enc, dek)
            return emp_id, float(Decimal(str(plaintext)))
        except Exception:
            return emp_id, 0.0

    # In KMS mode each ``unwrap_dek`` is a network round-trip to AWS, so
    # decrypting N rows serially adds N * RTT to the request. Each row has
    # its own DEK (per-record envelope), so caching can't help -- but the
    # calls are independent and I/O-bound, which is exactly what a small
    # thread pool is for. Local mode short-circuits in unwrap_dek (pure CPU)
    # so the pool overhead is negligible there.
    items = list(latest.items())
    out: Dict[int, float] = {}
    if not items:
        return out

    max_workers = min(16, len(items))
    if max_workers <= 1:
        emp_id, value = _decrypt_one(items[0])
        out[emp_id] = value
        return out

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for emp_id, value in pool.map(_decrypt_one, items):
            out[emp_id] = value
    return out


def fetch_hours_worked_per_employee_site(
    attendance_db: Session,
    work_site_ids: Iterable[int],
) -> Dict[Tuple[int, int], float]:
    """Return ``{(work_site_id, employee_id): hours_worked}`` from WorkProgress.

    For each progress row:
        seconds = LEAST(
            EXTRACT(EPOCH FROM (COALESCE(ended_at, now()) - started_at)),
            SALARY_HOURS_PER_DAY * 3600
        )

    Why the COALESCE:
        Sessions where the engineer never clicks "End Work" stay with
        ``ended_at = NULL``. Dropping those would silently zero out the
        salary cost for sites where work happened but wasn't closed out.
        We count time up to ``now()`` so the cost reflects reality.

    Why the LEAST cap:
        A forgotten open session would otherwise charge days/weeks of
        salary against one site. Capping at the standard 8-hour day keeps
        the number sane and matches how the workforce_cost report bills
        labour for partial-attendance days.

    Rows with ``started_at IS NULL`` (rare end-only recovery records)
    contribute 0 — we have no anchor to bill from.
    """
    ids = list(work_site_ids)
    if not ids:
        return {}

    cap_seconds = int(SALARY_HOURS_PER_DAY * 3600)
    raw_seconds = func.extract(
        "epoch",
        func.coalesce(WorkProgress.ended_at, func.now()) - WorkProgress.started_at,
    )
    session_seconds = func.least(raw_seconds, cap_seconds)

    rows = (
        attendance_db.query(
            WorkProgress.work_site_id,
            WorkProgress.employee_id,
            func.coalesce(func.sum(session_seconds), 0).label("seconds_total"),
        )
        .filter(
            WorkProgress.work_site_id.in_(ids),
            WorkProgress.started_at.isnot(None),
        )
        .group_by(WorkProgress.work_site_id, WorkProgress.employee_id)
        .all()
    )

    out: Dict[Tuple[int, int], float] = {}
    for ws_id, emp_id, secs in rows:
        if not secs or float(secs) <= 0:
            continue
        out[(int(ws_id), int(emp_id))] = float(secs) / 3600.0
    return out


def fetch_salary_cost_per_employee_site(
    *,
    attendance_db: Session,
    salary_db: Session,
    work_site_ids: Iterable[int],
    employee_ids: Iterable[int],
) -> Dict[Tuple[int, int], float]:
    """Return ``{(work_site_id, employee_id): salary_cost}``.

    Combines :func:`fetch_hours_worked_per_employee_site` with the
    decrypted CTC map via :func:`calculate_salary_cost`.
    """
    ws_ids = list(work_site_ids)
    if not ws_ids:
        return {}

    hours_map = fetch_hours_worked_per_employee_site(attendance_db, ws_ids)
    if not hours_map:
        return {}

    # Only need CTC for employees that actually have hours on these sites.
    needed_emp_ids = {eid for (_ws, eid) in hours_map.keys()}
    # Union with caller-supplied ids so an explicit list still drives the
    # decrypt batch (useful if caller knows about employees with 0 hours).
    needed_emp_ids.update(int(e) for e in employee_ids if e is not None)

    ctc_map = _decrypt_monthly_ctc_map(salary_db, needed_emp_ids)
    if not ctc_map:
        return {}

    out: Dict[Tuple[int, int], float] = {}
    for (ws_id, emp_id), hours in hours_map.items():
        ctc = ctc_map.get(emp_id, 0.0)
        cost = calculate_salary_cost(ctc, hours)
        if cost:
            out[(ws_id, emp_id)] = cost
    return out


def aggregate_salary_cost_per_site(
    salary_by_pair: Dict[Tuple[int, int], float],
) -> Dict[int, float]:
    """Reduce per-(site, employee) salaries to per-site totals."""
    out: Dict[int, float] = defaultdict(float)
    for (ws_id, _emp_id), cost in salary_by_pair.items():
        out[ws_id] += cost
    return {ws_id: round(v, 2) for ws_id, v in out.items()}


# ---------------------------------------------------------------------------
# 2. Material cost (inventory)
# ---------------------------------------------------------------------------


# Movement type constants — mirror the InventoryItemMovement.movement_type
# column comment. Kept local so callers don't have to import them.
INVENTORY_MOVEMENT_IN = 1
INVENTORY_MOVEMENT_OUT = 2


def fetch_inventory_cost_per_site(
    *,
    projects_db: Session,
    attendance_db: Session,
    work_site_ids: Iterable[int],
) -> Tuple[Dict[int, float], Dict[Tuple[int, int], float]]:
    """Return material cost maps for the supplied work sites.

    Inventory movements are stored against ``(project_id, site_id)`` and,
    when known, ``work_assignment_id``. We attribute movements to a
    ``work_site_id`` in two ways:

    1. **Direct attribution** via ``work_assignment_id`` -> ``AssignWork.work_site_id``
       (most accurate; used when the OUT movement records the assignment).
    2. **Site-level fallback** via the (project_id, site_id) of the WorkSite
       for movements with no work_assignment_id (or pointing to a vendor
       assignment we can't resolve here).

    Returns:
        ``(site_total_map, employee_site_total_map)``
        - site_total_map: ``{work_site_id: material_cost}``
        - employee_site_total_map: ``{(work_site_id, employee_id): material_cost}``
          built from movements that have both ``work_assignment_id`` and an
          ``employee_id`` value. Used by the per-assignee breakdown.

    Note:
        A single physical site (project_id, site_id) can be used by multiple
        WorkSites (different POs). The fallback bucket is attributed to each
        WorkSite sharing that pair — so site-level numbers stay correct from
        a single-site perspective, but a global sum across WorkSites with
        overlapping sites can over-count. The most accurate column is the
        per-assignment attribution.
    """
    ws_ids = list(work_site_ids)
    if not ws_ids:
        return {}, {}

    work_sites: List[WorkSite] = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(ws_ids)).all()
    )
    if not work_sites:
        return {}, {}

    # (project_id, site_id) -> list[work_site_id]
    pair_to_ws_ids: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for ws in work_sites:
        pair_to_ws_ids[(int(ws.project_id), int(ws.site_id))].append(int(ws.id))

    # Scope the OUT-movements pull to the exact (project_id, site_id) pairs
    # we have WorkSites for. Using two separate IN clauses gives a cartesian
    # product (e.g. 5 projects x 10 sites = 50 combinations) which can pull
    # in movements from project/site pairs we don't actually care about.
    pair_tuples = list(pair_to_ws_ids.keys())

    from sqlalchemy import tuple_ as _tuple

    movements: List[InventoryItemMovement] = (
        projects_db.query(InventoryItemMovement)
        .filter(
            InventoryItemMovement.movement_type == INVENTORY_MOVEMENT_OUT,
            _tuple(
                InventoryItemMovement.project_id,
                InventoryItemMovement.site_id,
            ).in_(pair_tuples),
        )
        .all()
    )
    if not movements:
        return {}, {}

    item_ids = {int(m.item_id) for m in movements if m.item_id is not None}
    unit_costs: Dict[int, float] = {}
    if item_ids:
        for iid, cost in (
            projects_db.query(InventoryItem.id, InventoryItem.unit_cost)
            .filter(InventoryItem.id.in_(item_ids))
            .all()
        ):
            unit_costs[int(iid)] = float(cost or 0.0)

    # Resolve work_assignment_id -> (work_site_id, employee_id) for the
    # subset of movements that carry it. We restrict to AssignWork (employee
    # assignments) — vendor assignment IDs in the same column won't match
    # this filter and naturally fall into the site-level fallback bucket.
    assign_ids = {
        int(m.work_assignment_id)
        for m in movements
        if m.work_assignment_id is not None
    }
    assign_to_pair: Dict[int, Tuple[int, int]] = {}
    if assign_ids:
        for a_id, ws_id, emp_id in (
            attendance_db.query(
                AssignWork.id, AssignWork.work_site_id, AssignWork.employee_id
            )
            .filter(AssignWork.id.in_(assign_ids))
            .all()
        ):
            assign_to_pair[int(a_id)] = (int(ws_id), int(emp_id))

    site_total: Dict[int, float] = defaultdict(float)
    emp_site_total: Dict[Tuple[int, int], float] = defaultdict(float)

    # Group movements that fell back to (project_id, site_id) attribution so
    # we can apply the per-WorkSite fan-out in one place.
    fallback_per_pair: Dict[Tuple[int, int], List[InventoryItemMovement]] = defaultdict(list)

    for m in movements:
        # Direct attribution via work_assignment_id.
        if m.work_assignment_id is not None:
            pair = assign_to_pair.get(int(m.work_assignment_id))
            if pair is not None:
                ws_id, emp_id = pair
                # Compute cost for this single movement.
                cost = calculate_inventory_material_cost([m], unit_costs)
                if cost:
                    site_total[ws_id] += cost
                    emp_site_total[(ws_id, emp_id)] += cost
                continue
        # Fallback: attribute to all WorkSites sharing (project_id, site_id).
        fallback_per_pair[(int(m.project_id), int(m.site_id))].append(m)

    for pair, ms in fallback_per_pair.items():
        bucket_cost = calculate_inventory_material_cost(ms, unit_costs)
        if not bucket_cost:
            continue
        for ws_id in pair_to_ws_ids.get(pair, ()):
            site_total[ws_id] += bucket_cost

    return (
        {k: round(v, 2) for k, v in site_total.items() if v},
        {k: round(v, 2) for k, v in emp_site_total.items() if v},
    )


# ---------------------------------------------------------------------------
# 3. Vendor service cost
# ---------------------------------------------------------------------------


def fetch_vendor_service_cost_per_site(
    *,
    reimbursement_db: Session,
    attendance_db: Session,
    work_site_ids: Iterable[int],
) -> Dict[int, float]:
    """Return ``{work_site_id: vendor_service_cost}``.

    Sums ``VendorBillAssignment.expected_amount`` per work site by
    resolving ``vendor_work_assignment_id -> VendorWorkAssignment.work_site_id``.
    Only bills on active rows contribute (``VendorBill.is_active = 1``).
    """
    ws_ids = list(work_site_ids)
    if not ws_ids:
        return {}

    # 1. Resolve vendor_work_assignment_id -> work_site_id for the work_sites
    #    we care about. Doing this first lets us narrow the reimbursement_db
    #    query (cross-DB; we cannot join) instead of loading every active
    #    VendorBillAssignment in the system.
    assign_to_ws: Dict[int, int] = {
        int(a_id): int(ws_id)
        for a_id, ws_id in attendance_db.query(
            VendorWorkAssignment.id,
            VendorWorkAssignment.work_site_id,
        )
        .filter(VendorWorkAssignment.work_site_id.in_(ws_ids))
        .all()
    }
    if not assign_to_ws:
        return {}

    # 2. Pull only the (vendor_work_assignment_id, expected_amount) rows on an
    #    active bill that belong to those assignments.
    bill_rows = (
        reimbursement_db.query(
            VendorBillAssignment.vendor_work_assignment_id,
            VendorBillAssignment.expected_amount,
        )
        .join(VendorBill, VendorBill.id == VendorBillAssignment.vendor_bill_id)
        .filter(
            VendorBill.is_active == 1,
            VendorBillAssignment.vendor_work_assignment_id.in_(assign_to_ws.keys()),
        )
        .all()
    )
    if not bill_rows:
        return {}

    # 3. Group amounts by work_site_id.
    amounts_by_site: Dict[int, List[float]] = defaultdict(list)
    for assign_id, amount in bill_rows:
        ws_id = assign_to_ws.get(int(assign_id))
        if ws_id is None:
            continue
        amounts_by_site[ws_id].append(amount)

    return {
        ws_id: calculate_vendor_service_cost(amts)
        for ws_id, amts in amounts_by_site.items()
        if amts
    }


# ---------------------------------------------------------------------------
# 4. Vendor transport cost
# ---------------------------------------------------------------------------


def fetch_vendor_transport_cost_per_site(
    *,
    reimbursement_db: Session,
    attendance_db: Session,
    work_site_ids: Iterable[int],
    site_date_ranges: Optional[Dict[int, Tuple[date, date]]] = None,
) -> Dict[int, float]:
    """Return ``{work_site_id: vendor_transport_cost}``.

    Algorithm:
        1. Pull every billed transport trip (those with a row in
           ``vendor_bill_trips``), capture its billed ``expected_amount``
           and ``trip_date``.
        2. For each trip, collect the distinct ``site_id`` values from its
           legs (``from_site_id`` + ``to_site_id``).
        3. Compute ``site_share = expected_amount / distinct_site_count``
           so a multi-stop trip doesn't charge every site the full amount.
        4. Map physical ``site_id`` -> ``[work_site_id, ...]`` (a single
           physical site can belong to several WorkSites — one per PO) and
           attribute the share to each work_site we care about.
        5. Optionally restrict each work_site's contribution to trips whose
           ``trip_date`` falls inside ``site_date_ranges[work_site_id]``.

    Trips not yet billed (no ``vendor_bill_trips`` row) are ignored —
    they have no committed cost.
    """
    ws_ids = list(work_site_ids)
    if not ws_ids:
        return {}

    work_sites: List[WorkSite] = (
        attendance_db.query(WorkSite).filter(WorkSite.id.in_(ws_ids)).all()
    )
    if not work_sites:
        return {}

    # site_id (projects DB) -> list[work_site_id] that uses it.
    site_to_ws_ids: Dict[int, List[int]] = defaultdict(list)
    for ws in work_sites:
        site_to_ws_ids[int(ws.site_id)].append(int(ws.id))

    ws_site_ids = list(site_to_ws_ids.keys())

    # Pre-resolve the candidate trip IDs whose legs touch any of our
    # work_sites' physical site_ids. This bounds the reimbursement_db query
    # below (which would otherwise pull every active billed trip in the
    # system). We must NOT use these rows for the per-trip site-count
    # denominator -- they only contain the legs that match our scope, while
    # the denominator must reflect ALL distinct sites touched by the trip.
    candidate_trip_ids: Set[int] = {
        int(tid)
        for (tid,) in attendance_db.query(
            VendorTransportTripLeg.vendor_transport_trip_id
        )
        .filter(
            or_(
                VendorTransportTripLeg.from_site_id.in_(ws_site_ids),
                VendorTransportTripLeg.to_site_id.in_(ws_site_ids),
            )
        )
        .distinct()
        .all()
    }
    if not candidate_trip_ids:
        return {}

    # 1. Billed trips with their site share -- restricted to the candidates.
    bill_rows = (
        reimbursement_db.query(
            VendorBillTrip.vendor_transport_trip_id,
            VendorBillTrip.expected_amount,
        )
        .join(VendorBill, VendorBill.id == VendorBillTrip.vendor_bill_id)
        .filter(
            VendorBill.is_active == 1,
            VendorBillTrip.vendor_transport_trip_id.in_(candidate_trip_ids),
        )
        .all()
    )
    if not bill_rows:
        return {}

    trip_amount: Dict[int, float] = {
        int(tid): float(amt or 0.0) for tid, amt in bill_rows
    }
    if not trip_amount:
        return {}

    # 2. Trip dates (for optional period filtering).
    trip_dates: Dict[int, date] = {}
    if site_date_ranges:
        for tid, trip_date in (
            attendance_db.query(VendorTransportTrip.id, VendorTransportTrip.trip_date)
            .filter(VendorTransportTrip.id.in_(trip_amount.keys()))
            .all()
        ):
            if trip_date is not None:
                trip_dates[int(tid)] = trip_date

    # 3. Collect ALL distinct site_ids touched per billed trip from the legs
    #    -- including legs whose endpoints fall outside our scope. The
    #    denominator (distinct_sites_touched) must reflect the full trip;
    #    only the attribution step below restricts to our work_sites.
    leg_rows = (
        attendance_db.query(
            VendorTransportTripLeg.vendor_transport_trip_id,
            VendorTransportTripLeg.from_site_id,
            VendorTransportTripLeg.to_site_id,
        )
        .filter(VendorTransportTripLeg.vendor_transport_trip_id.in_(trip_amount.keys()))
        .all()
    )
    trip_to_sites: Dict[int, Set[int]] = defaultdict(set)
    for trip_id, from_sid, to_sid in leg_rows:
        tid = int(trip_id)
        if from_sid is not None:
            trip_to_sites[tid].add(int(from_sid))
        if to_sid is not None:
            trip_to_sites[tid].add(int(to_sid))

    # 4. Attribute per work_site, summing shares.
    per_site_amounts: Dict[int, List[float]] = defaultdict(list)
    for trip_id, total_amt in trip_amount.items():
        sites = trip_to_sites.get(trip_id)
        if not sites:
            # Trip with no legs (shouldn't happen, but skip safely).
            continue
        share = total_amt / float(len(sites))
        trip_date = trip_dates.get(trip_id)

        for site_id in sites:
            for ws_id in site_to_ws_ids.get(site_id, ()):
                # Optional period filter — keep trips inside the work_site lifetime.
                if site_date_ranges is not None and trip_date is not None:
                    rng = site_date_ranges.get(ws_id)
                    if rng is not None:
                        start_d, end_d = rng
                        if start_d and trip_date < start_d:
                            continue
                        if end_d and trip_date > end_d:
                            continue
                per_site_amounts[ws_id].append(share)

    return {
        ws_id: calculate_vendor_transport_cost(amts)
        for ws_id, amts in per_site_amounts.items()
        if amts
    }
