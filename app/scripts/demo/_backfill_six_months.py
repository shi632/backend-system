"""One-shot 6-month backfill for the demo schema.

Spreads completed work + WD submissions + claims across the six monthly
buckets used by the dashboard's LAST_6_MONTHS charts (Income vs Expense,
WD Plan vs Actual, Portfolio Health, Attendance Trend).

Idempotent on a per-month basis: rows already created by a previous run
are detected via a marker tag in ``claim_unique_id`` / ``po_number``.

Run with:
    ENV=demo ./env/bin/python -m app.scripts.demo._backfill_six_months
"""

from __future__ import annotations

import datetime as dt
import random
from typing import List, Tuple

# Activate env BEFORE any seed-side imports — _common.py refuses to load when
# DB_SCHEMA != "demo".
import app.config  # noqa: F401

from sqlalchemy import select, text

from app.models import model as D
from app.scripts.demo._common import nid


def _bulk_nid(emp_db, n: int) -> List[int]:
    """Generate N unique 12-digit IDs in a single round-trip per batch.

    nid() does 2 round-trips per call which is fatal for the 10k+ rows the
    daily backfill needs. We pre-generate in Python, dedupe against
    global_ids, and bulk-insert the survivors. Repeats until we have N IDs.
    """
    out: list[int] = []
    while len(out) < n:
        needed = n - len(out)
        cand = {random.randint(10**11, 10**12 - 1) for _ in range(needed * 2)}
        if not cand:
            continue
        existing_rows = emp_db.execute(text(
            "SELECT id FROM demo.global_ids WHERE id = ANY(:ids)"
        ), {"ids": list(cand)}).fetchall()
        existing = {r.id for r in existing_rows}
        fresh = sorted(cand - existing)[:needed]
        if not fresh:
            continue
        emp_db.execute(
            text("INSERT INTO demo.global_ids (id) VALUES (:id)"),
            [{"id": i} for i in fresh],
        )
        emp_db.commit()
        out.extend(fresh)
    return out


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------

TODAY = dt.date(2026, 6, 20)              # demo "now"
ANCHOR_END_MONTH = (TODAY.year, TODAY.month)


def _prev_month(y: int, m: int) -> tuple[int, int]:
    return (y - 1, 12) if m == 1 else (y, m - 1)


def _last_six_months() -> List[tuple[int, int]]:
    """Oldest → newest (Jan 2026 .. Jun 2026 for the demo)."""
    out: List[tuple[int, int]] = []
    y, m = ANCHOR_END_MONTH
    for _ in range(6):
        out.append((y, m))
        y, m = _prev_month(y, m)
    out.reverse()
    return out


def _utc(d: dt.datetime) -> dt.datetime:
    return d.replace(tzinfo=dt.timezone.utc) if d.tzinfo is None else d


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

MARKER = "6M-BF"        # marker substring in claim_unique_id / po_number


def _ensure_completed(att_db):
    """Bind ``completed_at`` to any AssignWork row that is already in a
    terminal status but missing a timestamp. Without this the
    Income-vs-Expense / Portfolio Health queries skip the site entirely
    (they bucket by MAX(completed_at)).
    """
    rows = list(att_db.execute(select(D.AssignWork).where(
        D.AssignWork.status == 5,
        D.AssignWork.completed_at.is_(None),
    )).scalars())
    if not rows:
        return 0
    # Anchor to the WorkSite.created_at so the bucket matches the site month.
    for r in rows:
        ws = att_db.get(D.WorkSite, r.work_site_id)
        anchor = _utc(ws.created_at) if ws and ws.created_at else _utc(
            dt.datetime(2026, 5, 1, 12, 0)
        )
        r.completed_at = anchor + dt.timedelta(days=2)
        r.started_at = r.started_at or (anchor - dt.timedelta(days=1))
    att_db.commit()
    return len(rows)


def _per_month_work(att_db, proj_db, admin_id: int):
    """For each of the 6 months, ensure ≥2 completed work_sites with a
    matching APPROVED WorkDoneSubmission and at least one WorkProgress.

    Re-runs are safe — we tag generated rows with the MARKER substring.
    """
    activity_rate = {}
    rows = proj_db.execute(text("""
        SELECT pta.id, pta.po_type_id, pta.activity_id, pta.amount,
               pt.purchase_order_id, pt.type_id
        FROM demo.po_type_activities pta
        JOIN demo.po_types pt ON pt.id = pta.po_type_id
        WHERE pta.amount IS NOT NULL AND pta.amount > 0
    """)).fetchall()
    by_po: dict[int, list] = {}
    for r in rows:
        by_po.setdefault(r.purchase_order_id, []).append(r)
        activity_rate[(r.purchase_order_id, r.type_id, r.activity_id)] = float(r.amount)

    # Pull existing PO'd project meta from work_sites (we only seed for the
    # 4 PO'd projects that already exist).
    site_pool = att_db.execute(text("""
        SELECT DISTINCT ws.purchase_order_id AS po, ws.project_id, ws.circle_id, ws.site_id
        FROM demo.work_sites ws
        ORDER BY ws.purchase_order_id, ws.site_id
    """)).fetchall()
    if not site_pool:
        print("  no PO'd projects with sites found — skipping per-month work")
        return 0, 0, 0

    # Round-robin so each month touches different project/site combos.
    months = _last_six_months()
    existing_tags = {row.id for row in att_db.execute(text(
        f"SELECT id FROM demo.work_sites WHERE created_at >= '2025-12-01'"
    )).fetchall()}

    ws_created = wd_created = wp_created = 0
    pool_idx = 0
    for m_i, (yr, mo) in enumerate(months):
        # Skip the current month — daily seed already produces work there.
        if (yr, mo) == ANCHOR_END_MONTH:
            continue
        # Check if this month already has a completed work_site (avoid dupes).
        existing = att_db.execute(text(
            """SELECT COUNT(*) FROM demo.work_sites ws
               JOIN demo.work_assignments wa ON wa.work_site_id = ws.id
               WHERE wa.status = 5 AND wa.completed_at IS NOT NULL
                 AND date_part('year', wa.completed_at) = :y
                 AND date_part('month', wa.completed_at) = :m"""
        ), {"y": yr, "m": mo}).scalar() or 0
        if existing >= 2:
            continue

        # Generate 2 work_sites for this month using next 2 pool entries.
        for k in range(2):
            sp = site_pool[pool_idx % len(site_pool)]
            pool_idx += 1
            po = sp.po
            pid = sp.project_id
            cid = sp.circle_id
            site_id = sp.site_id

            # Pick a real activity row for this PO so amount lookups resolve.
            pta_options = by_po.get(po, [])
            if not pta_options:
                continue
            pta = pta_options[(m_i + k) % len(pta_options)]
            ws_anchor = _utc(dt.datetime(yr, mo, 5 + k * 4, 9, 30))
            wa_completed_at = _utc(dt.datetime(yr, mo, 18 + k, 16, 0))
            wd_submitted_at = _utc(dt.datetime(yr, mo, 22 + k, 11, 0))

            wsid = nid()
            att_db.add(D.WorkSite(
                id=wsid, purchase_order_id=po, project_id=pid,
                circle_id=cid, site_id=site_id, status=1,
                started_at=ws_anchor,
                created_at=ws_anchor, updated_at=ws_anchor,
            ))
            att_db.flush()
            ws_created += 1

            wsaid = nid()
            att_db.add(D.WorkSiteActivity(
                id=wsaid, work_site_id=wsid,
                type_id=pta.type_id, activity_id=pta.activity_id,
                status=1, created_at=ws_anchor, updated_at=ws_anchor,
            ))
            att_db.flush()

            # Pick a worker (any) for the assignment + WP.
            eid_row = att_db.execute(text(
                "SELECT employee_id FROM demo.work_assignments LIMIT 1"
            )).fetchone()
            if not eid_row:
                continue
            eid = eid_row.employee_id

            waid = nid()
            att_db.add(D.AssignWork(
                id=waid, employee_id=eid, work_id=wsaid, work_site_id=wsid,
                status=5,
                wd_status=2, wcc_status=0, invoice_status=0,
                assigned_by=admin_id,
                started_at=ws_anchor + dt.timedelta(days=2),
                completed_at=wa_completed_at,
                created_at=ws_anchor, updated_at=wa_completed_at,
            ))
            att_db.flush()

            # WorkDoneSubmission (status=2 APPROVED — counts as income).
            qty = 4 + (m_i % 3)
            amount = round(qty * float(pta.amount), 2)
            sub_id = nid()
            att_db.add(D.WorkDoneSubmission(
                id=sub_id, work_assignment_id=waid, work_site_id=wsid,
                submitted_by=admin_id, submitted_role="ADMIN",
                status=2, amount=amount, submitted_at=wd_submitted_at,
                created_at=wd_submitted_at, updated_at=wd_submitted_at,
            ))
            att_db.flush()
            wd_created += 1

            # Two WorkProgress rows so manpower-cost queries find hours.
            for p_i in range(2):
                prog_start = ws_anchor + dt.timedelta(days=2 + p_i * 3, hours=0)
                prog_end = prog_start + dt.timedelta(hours=7)
                att_db.add(D.WorkProgress(
                    id=nid(), work_id=waid, work_site_id=wsid,
                    employee_id=eid, status=6,
                    started_at=prog_start, ended_at=prog_end,
                    created_at=prog_start, updated_at=prog_end,
                ))
                wp_created += 1

    att_db.commit()
    return ws_created, wd_created, wp_created


def _per_month_claims(reimb_db, project_info_rows, admin_id: int):
    """Create 4 claims per past month so the Claims aging / reimbursement
    expense series have monthly data.
    """
    months = _last_six_months()
    n_claims = n_exp = n_disb = 0
    # Pre-load worker employee_ids from existing claims (any employee_id present).
    eids = [r.employee_id for r in reimb_db.execute(
        text("SELECT DISTINCT employee_id FROM demo.claims LIMIT 20")
    ).fetchall()]
    if not eids:
        return 0, 0, 0

    rng = random.Random(42)
    for m_i, (yr, mo) in enumerate(months):
        if (yr, mo) == ANCHOR_END_MONTH:
            continue
        existing = reimb_db.execute(text(
            """SELECT COUNT(*) FROM demo.claims
               WHERE date_part('year', created_at) = :y
                 AND date_part('month', created_at) = :m"""
        ), {"y": yr, "m": mo}).scalar() or 0
        if existing >= 4:
            continue
        to_make = 4 - existing
        for k in range(to_make):
            eid = eids[(m_i * 4 + k) % len(eids)]
            day = 6 + k * 5
            claim_dt = dt.datetime(yr, mo, day, 14, 30, tzinfo=dt.timezone.utc)
            cid = nid()
            ctype = "single_site" if k % 2 == 0 else "general"
            category = ["Travel", "Food", "Accommodation", "Fuel"][k % 4]
            status_str = "Approved by ADMIN" if k % 3 != 2 else "Pending"
            reimb_db.add(D.Claims(
                id=cid,
                claim_unique_id=f"CLM-{MARKER}-{yr}{mo:02d}-{k+1:02d}",
                employee_id=eid,
                claim_category=category, claim_type=ctype,
                claim_date=claim_dt.date(), status=status_str,
                created_at=claim_dt, updated_at=claim_dt,
            ))
            reimb_db.flush()
            n_claims += 1

            # 1–3 expense lines.
            total = 0.0
            for j in range(1 + k % 3):
                amt = round(60 + rng.random() * 400, 2)
                total += amt
                exp = D.ClaimExpense(
                    id=nid(), claim_id=cid,
                    expense_type=("Local Transport", "Meals", "Hotel", "Fuel")[j % 4],
                    amount_of_expense=amt,
                    travelling_from=None, travelling_to=None,
                    created_at=claim_dt, updated_at=claim_dt,
                )
                reimb_db.add(exp)
                reimb_db.flush()
                n_exp += 1

            if status_str == "Approved by ADMIN":
                # PM + ADMIN approvals + disbursement.
                approved_at = claim_dt + dt.timedelta(days=3)
                reimb_db.add(D.ClaimApproval(
                    id=nid(), employee_id=eid, claim_id=cid,
                    step="PM", approver_id=admin_id, status=1,
                    approved_at=approved_at,
                    created_at=approved_at, updated_at=approved_at,
                ))
                reimb_db.add(D.ClaimApproval(
                    id=nid(), employee_id=eid, claim_id=cid,
                    step="ADMIN", approver_id=admin_id, status=1,
                    approved_at=approved_at + dt.timedelta(days=1),
                    created_at=approved_at + dt.timedelta(days=1),
                    updated_at=approved_at + dt.timedelta(days=1),
                ))
                disb_at = approved_at + dt.timedelta(days=2)
                reimb_db.add(D.Disbursement(
                    id=nid(), claim_id=cid, employee_id=eid,
                    amount_claimed=round(total, 2),
                    amount_disbursed=round(total, 2),
                    disbursed_by=admin_id, disbursed_at=disb_at,
                    created_at=disb_at, updated_at=disb_at,
                ))
                n_disb += 1
    reimb_db.commit()
    return n_claims, n_exp, n_disb


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Daily attendance + geo + per-day work_progress for Jan-Apr 2026
# ---------------------------------------------------------------------------

# Mirror of attendance.py status codes (AttendanceStatus enum).
ATT_P, ATT_A, ATT_L, ATT_IDLE, ATT_H, ATT_WO = 1, 2, 3, 4, 5, 6


def _backfill_months_range() -> List[dt.date]:
    """All weekdays Jan 1 → Apr 30 2026 (weekends excluded — handled separately)."""
    out: List[dt.date] = []
    d = dt.date(2026, 1, 1)
    end = dt.date(2026, 4, 30)
    while d <= end:
        out.append(d)
        d += dt.timedelta(days=1)
    return out


# Holidays for the extra 4-month window (kept short — drives the holiday tile).
HOLIDAYS = {
    dt.date(2026, 1, 1):  "New Year's Day",
    dt.date(2026, 1, 19): "Martin Luther King Jr. Day",
    dt.date(2026, 2, 16): "Presidents' Day",
}


def _daily_status(rng: random.Random, day: dt.date, leave_days: set, idx: int) -> int:
    if day in HOLIDAYS:
        return ATT_H
    if day.weekday() >= 5:
        return ATT_WO
    if day in leave_days:
        return ATT_L
    roll = rng.random()
    if roll < 0.92:
        return ATT_P
    if roll < 0.97:
        return ATT_A
    return ATT_IDLE


def _build_leave_plan(workers: list, rng: random.Random) -> dict:
    """Random 1-3 day leave events scattered through Jan-Apr per worker."""
    plan = {}
    months = [(2026, 1), (2026, 2), (2026, 3), (2026, 4)]
    kinds = ["Sick", "Personal", "Vacation"]
    for idx, _eid in enumerate(workers):
        events = []
        # Each worker gets 1-2 leave episodes across the 4 months.
        for _ in range(rng.randint(1, 2)):
            yr, mo = months[rng.randint(0, 3)]
            day = rng.randint(5, 25)
            length = rng.randint(1, 3)
            try:
                start = dt.date(yr, mo, day)
            except ValueError:
                continue
            events.append((start, start + dt.timedelta(days=length - 1),
                           kinds[rng.randint(0, 2)]))
        plan[idx] = events
    return plan


def _backfill_attendance_geo(att_db, geo_db, admin_id: int):
    """For each worker, generate daily attendance + geo pings + work_progress
    across Jan 1 – Apr 30 2026. Uses bulk inserts and commits per worker so
    it runs cleanly over the Supabase transaction pooler.
    """
    from app.scripts.demo.employees import ROSTER

    import app.database.sqlalchemy_models as M
    emp_db = M.EmployeesSessionLocal()
    rows = emp_db.execute(text(
        "SELECT employee_id, email FROM demo.employees ORDER BY employee_id"
    )).fetchall()
    email_to_eid = {r.email.lower(): r.employee_id for r in rows}
    emp_db.close()

    ordered_workers: List[Tuple[int, dict]] = []
    for r in ROSTER:
        email = f"{r['first']}.{r['last']}@yopmail.com".lower()
        eid = email_to_eid.get(email)
        if eid is None:
            continue
        ordered_workers.append((eid, r))

    if not ordered_workers:
        print("  could not map ROSTER → employee_ids; skipping")
        return 0, 0, 0, 0

    existing = att_db.execute(text("""
        SELECT employee_id,
               COALESCE(date(checkin_time), date(created_at)) AS d
        FROM demo.attendance
        WHERE COALESCE(date(checkin_time), date(created_at)) < '2026-05-01'
    """)).fetchall()
    have = {(r.employee_id, r.d) for r in existing}

    pairs_rows = att_db.execute(text("""
        SELECT employee_id, id AS wa_id, work_site_id
        FROM demo.work_assignments
        ORDER BY employee_id, id
    """)).fetchall()
    pairs_by_eid: dict[int, list[Tuple[int, int]]] = {}
    for r in pairs_rows:
        pairs_by_eid.setdefault(r.employee_id, []).append((r.wa_id, r.work_site_id))

    rng = random.Random(20260101)
    leave_plan = _build_leave_plan(ordered_workers, rng)
    days = _backfill_months_range()

    att_count = leave_count = wp_count = geo_count = 0

    # Pre-resolve mapped tables for raw inserts.
    T_ATT = D.Attendance.__table__
    T_LV = D.LeaveApplication.__table__
    T_WP = D.WorkProgress.__table__
    T_LOC = D.EmployeeLocation.__table__

    # ID pool — one batch per worker to avoid 1 round-trip per nid() call.
    emp_db_for_ids = M.EmployeesSessionLocal()

    for w_i, (eid, w) in enumerate(ordered_workers):
        # Worst-case per worker: ~85 weekdays × (1 att + 1 wp + 7 loc) = ~770 rows,
        # plus up to 2 leaves. Allocate a generous pool.
        id_pool = _bulk_nid(emp_db_for_ids, 1200)
        pop = id_pool.pop
        att_rows: list[dict] = []
        wp_rows: list[dict] = []
        lv_rows: list[dict] = []
        loc_rows: list[dict] = []

        leave_lookup: dict[dt.date, int] = {}
        leave_days: set = set()
        for fr, to, kind in leave_plan.get(w_i, []):
            la_id = pop()
            ts = dt.datetime.combine(fr, dt.time(9, 0))
            lv_rows.append(dict(
                id=la_id, employee_id=eid, type=kind,
                from_date=fr, to_date=to,
                reason=f"{kind} leave — backfill",
                created_at=ts, updated_at=ts,
            ))
            for d_off in range((to - fr).days + 1):
                d = fr + dt.timedelta(days=d_off)
                leave_days.add(d)
                leave_lookup[d] = la_id
        leave_count += len(lv_rows)

        home_lat, home_lon = w["home"]
        site_lat, site_lon = w["site"]
        pairs = pairs_by_eid.get(eid) or []

        for day in days:
            if (eid, day) in have:
                continue
            status = _daily_status(rng, day, leave_days, w_i)
            row_ts = dt.datetime.combine(day, dt.time(9, 0))
            row = dict(id=pop(), employee_id=eid, status=status,
                       created_at=row_ts, updated_at=row_ts,
                       checkin_time=None, checkout_time=None,
                       checkin_latitude=None, checkin_longitude=None,
                       checkout_latitude=None, checkout_longitude=None,
                       employee_remarks=None, leave_id=None, out_att_id=None)

            if status == ATT_P:
                ci = dt.datetime.combine(day, dt.time(8, 45)) \
                    + dt.timedelta(minutes=rng.randint(0, 45))
                co = dt.datetime.combine(day, dt.time(17, 30)) \
                    + dt.timedelta(minutes=rng.randint(30, 120))
                row["created_at"] = ci; row["updated_at"] = ci
                row["checkin_time"] = ci; row["checkout_time"] = co
                row["checkin_latitude"] = round(site_lat + rng.uniform(-0.002, 0.002), 6)
                row["checkin_longitude"] = round(site_lon + rng.uniform(-0.002, 0.002), 6)
                row["checkout_latitude"] = round(site_lat + rng.uniform(-0.002, 0.002), 6)
                row["checkout_longitude"] = round(site_lon + rng.uniform(-0.002, 0.002), 6)

                # 7 geo pings
                loc_rows.append(dict(id=pop(), employee_id=eid,
                    latitude=round(home_lat, 6), longitude=round(home_lon, 6),
                    created_at=dt.datetime.combine(day, dt.time(7, 30))))
                for k in range(5):
                    ts = dt.datetime.combine(day, dt.time(9, 30)) + dt.timedelta(hours=k * 2)
                    drift = 0.0012 * k * (1 if w_i % 2 == 0 else -1)
                    loc_rows.append(dict(id=pop(), employee_id=eid,
                        latitude=round(site_lat + drift, 6),
                        longitude=round(site_lon - drift, 6),
                        created_at=ts))
                loc_rows.append(dict(id=pop(), employee_id=eid,
                    latitude=round(home_lat, 6), longitude=round(home_lon, 6),
                    created_at=dt.datetime.combine(day, dt.time(19, 0))))

                if pairs:
                    waid, wsid = pairs[day.toordinal() % len(pairs)]
                    started = dt.datetime.combine(day, dt.time(9, 30))
                    ended = dt.datetime.combine(day, dt.time(16, 30))
                    wp_rows.append(dict(
                        id=pop(), work_id=waid, work_site_id=wsid,
                        employee_id=eid, status=6,
                        started_at=started, ended_at=ended,
                        start_latitude=round(site_lat + 0.0012, 6),
                        start_longitude=round(site_lon - 0.0012, 6),
                        ended_latitude=round(site_lat - 0.0009, 6),
                        ended_longitude=round(site_lon + 0.0009, 6),
                        remarks=f"Field work {day.isoformat()}",
                        filepath=None,
                        created_at=started, updated_at=ended,
                    ))
            elif status == ATT_IDLE:
                ci = dt.datetime.combine(day, dt.time(9, 5))
                row["created_at"] = ci; row["updated_at"] = ci
                row["checkin_time"] = ci
                row["checkin_latitude"] = round(home_lat + rng.uniform(-0.003, 0.003), 6)
                row["checkin_longitude"] = round(home_lon + rng.uniform(-0.003, 0.003), 6)
                row["employee_remarks"] = "Forgot to check out"
                for k in range(2):
                    ts = dt.datetime.combine(day, dt.time(9, 5)) + dt.timedelta(hours=k * 3)
                    loc_rows.append(dict(id=pop(), employee_id=eid,
                        latitude=round(home_lat + 0.001 * k, 6),
                        longitude=round(home_lon - 0.001 * k, 6),
                        created_at=ts))
            elif status == ATT_L:
                row["leave_id"] = leave_lookup.get(day)
                row["employee_remarks"] = "Leave (planned)"
            elif status == ATT_H:
                row["employee_remarks"] = HOLIDAYS[day]

            att_rows.append(row)

        # Bulk insert this worker's rows, then commit.
        if lv_rows:
            att_db.execute(T_LV.insert(), lv_rows)
        if att_rows:
            att_db.execute(T_ATT.insert(), att_rows)
            att_count += len(att_rows)
        if wp_rows:
            att_db.execute(T_WP.insert(), wp_rows)
            wp_count += len(wp_rows)
        if loc_rows:
            geo_db.execute(T_LOC.insert(), loc_rows)
            geo_count += len(loc_rows)
        att_db.commit()
        geo_db.commit()
        print(f"  [{w_i + 1}/{len(ordered_workers)}] {w['first']} {w['last']}: "
              f"att+={len(att_rows)} wp+={len(wp_rows)} loc+={len(loc_rows)}",
              flush=True)

    emp_db_for_ids.close()
    return att_count, leave_count, wp_count, geo_count


# ---------------------------------------------------------------------------
# WCC + Invoice + Credit Note chain per past month
# ---------------------------------------------------------------------------

def _backfill_wcc_chain(att_db, admin_id: int):
    """For each past month (Jan-May), build a WCC → Invoice (→ CreditNote)
    chain on top of the AssignWork rows the per-month-work pass created.
    """
    months = _last_six_months()
    n_wcc = n_inv = n_cn = 0

    # Pull all completed assignments with their site, grouped by (yr,mo).
    rows = att_db.execute(text("""
        SELECT wa.id AS wa_id, wa.work_site_id, wa.completed_at,
               to_char(wa.completed_at, 'YYYY-MM') AS mo
        FROM demo.work_assignments wa
        WHERE wa.status = 5 AND wa.completed_at IS NOT NULL
        ORDER BY wa.completed_at
    """)).fetchall()
    by_mo: dict[str, list] = {}
    for r in rows:
        by_mo.setdefault(r.mo, []).append(r)

    # Existing WCC by month so we don't double-count.
    existing_wcc = att_db.execute(text("""
        SELECT to_char(submitted_at, 'YYYY-MM') AS mo, COUNT(*) AS n
        FROM demo.wcc_submissions GROUP BY mo
    """)).fetchall()
    have_wcc = {r.mo: r.n for r in existing_wcc}

    for yr, mo in months:
        if (yr, mo) == ANCHOR_END_MONTH:
            continue
        key = f"{yr}-{mo:02d}"
        if have_wcc.get(key, 0) >= 2:
            continue
        bucket = by_mo.get(key, [])[:2]
        for i, r in enumerate(bucket):
            bundle = nid()
            sub_ts = _utc(r.completed_at + dt.timedelta(days=2))
            wcc_status = 3 if i % 2 == 0 else 2     # ACCEPTED vs SUBMITTED
            work_done_amt = 22500.0 + i * 3500
            recv = round(work_done_amt * 0.96, 2) if wcc_status == 3 else work_done_amt
            wcc_no = f"WCC-{MARKER}-{yr}{mo:02d}-{i + 1:02d}"
            inv_no = f"INV-{MARKER}-{yr}{mo:02d}-{i + 1:02d}"

            wcc = D.WCCSubmission(
                id=nid(), wcc_bundle_id=bundle,
                work_assignment_id=r.wa_id, work_site_id=r.work_site_id,
                wcc_no=wcc_no, wcc_status=wcc_status,
                work_done=work_done_amt, wcc_recieving_amt=recv,
                wcc_submit_date=sub_ts.date(),
                wcc_recieve_date=(sub_ts.date() + dt.timedelta(days=7)
                                  if wcc_status == 3 else None),
                wcc_sign_completion_dt=sub_ts.date() - dt.timedelta(days=2),
                invoice_no=inv_no,
                remarks=f"Bundle {yr}-{mo:02d} – client sign-off",
                submitted_by=admin_id, submitted_role="ADMIN",
                submitted_at=sub_ts, created_at=sub_ts, updated_at=sub_ts,
            )
            att_db.add(wcc)
            att_db.flush()
            n_wcc += 1

            # WCCEvent rows.
            for ev_i, (action, fr_s, to_s) in enumerate([
                ("CREATED", 0, 1), ("SUBMITTED", 1, 2),
                *( [("ACCEPTED", 2, 3)] if wcc_status == 3 else [] ),
            ]):
                ev_ts = sub_ts + dt.timedelta(hours=ev_i)
                att_db.add(D.WCCEvent(
                    id=nid(), wcc_submission_id=wcc.id, action=action,
                    from_status=fr_s, to_status=to_s,
                    actor_id=admin_id, actor_role="ADMIN",
                    created_at=ev_ts,
                ))

            # Invoice
            inv_status = 4 if i % 2 == 0 else 2       # PAID vs ACCEPTED
            inv = D.InvoiceSubmission(
                id=nid(), wcc_bundle_id=bundle, work_site_id=r.work_site_id,
                invoice_no=inv_no, invoice_date=sub_ts.date(),
                invoice_amount=18500.0 + i * 2750, invoice_status=inv_status,
                submitted_by=admin_id, submitted_role="ADMIN",
                submitted_at=sub_ts, created_at=sub_ts, updated_at=sub_ts,
            )
            att_db.add(inv)
            att_db.flush()
            n_inv += 1

            for action in ["CREATED", "SUBMITTED"] + (["ACCEPTED", "PAID"] if inv_status == 4 else ["ACCEPTED"]):
                att_db.add(D.InvoiceEvent(
                    id=nid(), invoice_submission_id=inv.id, action=action,
                    actor_id=admin_id, actor_role="ADMIN",
                    created_at=sub_ts,
                ))
            att_db.add(D.InvoiceFile(
                id=nid(), invoice_id=inv.id,
                file_path=f"/invoices/{yr}/{inv_no}.pdf",
                created_at=sub_ts, updated_at=sub_ts,
            ))

            # CreditNote on every 3rd invoice — small refund.
            if i == 0 and mo % 2 == 0:
                cn_date = sub_ts.date() + dt.timedelta(days=10)
                att_db.add(D.CreditNote(
                    id=nid(), invoice_id=inv.id,
                    credit_number=f"CN-{MARKER}-{yr}{mo:02d}-{i + 1:02d}",
                    credit_amount=round(inv.invoice_amount * 0.10, 2),
                    credit_date=cn_date, is_active=1,
                    created_at=dt.datetime.combine(cn_date, dt.time(12, 0)),
                    updated_at=dt.datetime.combine(cn_date, dt.time(12, 0)),
                ))
                n_cn += 1

    att_db.commit()
    return n_wcc, n_inv, n_cn


# ---------------------------------------------------------------------------
# Vendor work + vendor bills per past month
# ---------------------------------------------------------------------------

def _backfill_vendor_chain(att_db, reimb_db, admin_id: int):
    """One vendor work assignment + transport trip + 2 vendor bills per past
    month, region-aligned to an existing PO'd project site.
    """
    months = _last_six_months()
    # Vendors + a site pool to choose from.
    vendor_rows = att_db.execute(text("""
        SELECT DISTINCT vendor_id FROM demo.vendor_work_assignments
        ORDER BY vendor_id
    """)).fetchall()
    vendor_ids = [r.vendor_id for r in vendor_rows]
    if not vendor_ids:
        # Fallback: pull from vendors table directly.
        import app.database.sqlalchemy_models as M
        emp_db = M.EmployeesSessionLocal()
        vendor_ids = [r.id for r in emp_db.execute(
            text("SELECT id FROM demo.vendors ORDER BY id")
        ).fetchall()]
        emp_db.close()
    if not vendor_ids:
        return 0, 0, 0

    site_pool = att_db.execute(text("""
        SELECT ws.id AS ws_id, wsa.id AS wsa_id
        FROM demo.work_sites ws
        JOIN demo.work_site_activities wsa ON wsa.work_site_id = ws.id
        ORDER BY ws.id, wsa.id
    """)).fetchall()
    if not site_pool:
        return 0, 0, 0

    # Skip months that already have vendor work.
    existing_vw = att_db.execute(text("""
        SELECT to_char(created_at, 'YYYY-MM') AS mo, COUNT(*) AS n
        FROM demo.vendor_work_assignments GROUP BY mo
    """)).fetchall()
    have_vw = {r.mo: r.n for r in existing_vw}

    n_vwa = n_trip = n_bill = 0
    for i, (yr, mo) in enumerate(months):
        if (yr, mo) == ANCHOR_END_MONTH:
            continue
        key = f"{yr}-{mo:02d}"
        if have_vw.get(key, 0) >= 1:
            continue

        vid = vendor_ids[i % len(vendor_ids)]
        sp = site_pool[i % len(site_pool)]
        ws_id, wsa_id = sp.ws_id, sp.wsa_id

        assigned_at = dt.datetime(yr, mo, 6, 9, 0)
        completed_at = dt.datetime(yr, mo, 22, 17, 0)
        vwa = D.VendorWorkAssignment(
            id=nid(), vendor_id=vid, work_site_activity_id=wsa_id,
            work_site_id=ws_id, status=6, wd_status=2,
            wcc_status=2, invoice_status=2,
            assigned_by=admin_id,
            started_at=assigned_at + dt.timedelta(days=2),
            completed_at=completed_at,
            created_at=assigned_at, updated_at=completed_at,
        )
        att_db.add(vwa)
        att_db.flush()
        n_vwa += 1

        att_db.add(D.VendorWorkProgress(
            id=nid(), vendor_work_assignment_id=vwa.id,
            work_site_id=ws_id, vendor_id=vid, status=6,
            started_at=assigned_at + dt.timedelta(days=2),
            ended_at=completed_at,
            created_at=assigned_at, updated_at=completed_at,
        ))
        att_db.add(D.VendorWorkApproval(
            id=nid(), vendor_work_assignment_id=vwa.id,
            work_site_id=ws_id, type_id=1, vendor_id=vid,
            step="ADMIN", approver_id=admin_id, status=1,
            approved_at=completed_at + dt.timedelta(days=1),
            created_at=completed_at + dt.timedelta(days=1),
            updated_at=completed_at + dt.timedelta(days=1),
        ))

        # Transport trip
        trip_date = dt.date(yr, mo, 15)
        leg_km = 320.0 + i * 45.0
        total_km = leg_km * 2
        rate = 2.85 + i * 0.20
        trip_amt = round(total_km * rate, 2)
        trip = D.VendorTransportTrip(
            id=nid(), vendor_id=vid, trip_date=trip_date, status=6,
            vehicle_no=f"NY-{2000 + i * 11}-DM", vehicle_type="Box Truck",
            driver_name="Mark Reilly",
            total_km=total_km, rate_per_km=rate,
            trip_amount=trip_amt,
            cargo_details=f"Tower hardware bundle {yr}-{mo:02d}",
            weight_kg=round(1850.0 + i * 220.0, 2),
            remarks="On-time delivery",
            created_by=admin_id,
            created_at=dt.datetime.combine(trip_date, dt.time(8, 0)),
            updated_at=dt.datetime.combine(trip_date, dt.time(20, 0)),
        )
        att_db.add(trip)
        att_db.flush()
        n_trip += 1
        for leg_i in range(2):
            att_db.add(D.VendorTransportTripLeg(
                id=nid(), vendor_transport_trip_id=trip.id, leg_order=leg_i + 1,
                from_location="Warehouse" if leg_i == 0 else "Project Site",
                to_location="Project Site" if leg_i == 0 else "Warehouse",
                leg_km=leg_km,
            ))

        # Vendor bills: 1 service + 1 transport, both in the Reimbursement DB.
        bill_date = dt.date(yr, mo, 28)
        bill_amount = 28500.0 + i * 4500
        svc_bill = D.VendorBill(
            id=nid(),
            zoho_bill_id=f"DEMO-{MARKER}-SVC-{yr}{mo:02d}",
            bill_number=f"VBILL-{MARKER}-{yr}{mo:02d}-SVC",
            vendor_id=vid, bill_type="service",
            bill_date=bill_date,
            due_date=bill_date + dt.timedelta(days=30),
            period_start=bill_date - dt.timedelta(days=29),
            period_end=bill_date,
            actual_amount=bill_amount, billed_amount=bill_amount,
            amount_difference=0.0, status=2,
            generated_by=admin_id, is_active=1,
            generated_at=dt.datetime.combine(bill_date, dt.time(15, 0)),
            created_at=dt.datetime.combine(bill_date, dt.time(15, 0)),
            updated_at=dt.datetime.combine(bill_date, dt.time(15, 0)),
        )
        reimb_db.add(svc_bill)
        reimb_db.flush()
        reimb_db.add(D.VendorBillAssignment(
            id=nid(), vendor_bill_id=svc_bill.id,
            vendor_work_assignment_id=vwa.id, expected_amount=bill_amount,
            created_at=dt.datetime.combine(bill_date, dt.time(15, 0)),
        ))
        n_bill += 1

        trp_bill = D.VendorBill(
            id=nid(),
            zoho_bill_id=f"DEMO-{MARKER}-TRP-{yr}{mo:02d}",
            bill_number=f"VBILL-{MARKER}-{yr}{mo:02d}-TRP",
            vendor_id=vid, bill_type="transport",
            bill_date=bill_date,
            due_date=bill_date + dt.timedelta(days=30),
            period_start=bill_date - dt.timedelta(days=14),
            period_end=bill_date,
            actual_amount=trip_amt, billed_amount=trip_amt,
            amount_difference=0.0, status=1,
            generated_by=admin_id, is_active=1,
            generated_at=dt.datetime.combine(bill_date, dt.time(16, 0)),
            created_at=dt.datetime.combine(bill_date, dt.time(16, 0)),
            updated_at=dt.datetime.combine(bill_date, dt.time(16, 0)),
        )
        reimb_db.add(trp_bill)
        reimb_db.flush()
        reimb_db.add(D.VendorBillTrip(
            id=nid(), vendor_bill_id=trp_bill.id,
            vendor_transport_trip_id=trip.id, expected_amount=trip_amt,
            created_at=dt.datetime.combine(bill_date, dt.time(16, 0)),
        ))
        n_bill += 1

    att_db.commit()
    reimb_db.commit()
    return n_vwa, n_trip, n_bill


# ---------------------------------------------------------------------------
# Dashboard-gap pass:
#   - backdate ACTIVE budgets so Plan vs Actual covers Jan-Jun
#   - June completed work_sites for /stats/expenses
#   - June WIP assignments for /stats/wd
#   - Pending WCCs (wcc_status=READY_FOR_SUBMISSION) for WCC aging
# ---------------------------------------------------------------------------

def _backdate_active_budgets(proj_db):
    """ACTIVE budgets seeded by the projects script start 2026-05-01 with
    a 6-month duration, so Plan vs Actual only contributes May/Jun. Stretch
    the window back to 2026-01-01 (duration 12) so Plan spans all six
    LAST_6_MONTHS buckets.
    """
    res = proj_db.execute(text("""
        UPDATE demo.project_budgets
           SET start_date = DATE '2026-01-01',
               duration_months = 12
         WHERE status = 4
           AND (start_date IS NULL OR start_date > DATE '2026-01-01')
        RETURNING id
    """)).fetchall()
    proj_db.commit()
    return len(res)


def _backfill_june_completions(att_db, proj_db, admin_id: int):
    """Two June work_sites whose only assignment is COMPLETED inside June.

    Powers ``/stats/expenses`` (derived-completed sites with anchor in the
    current MTD window) and feeds the Jun-2026 bar on Income vs Expense.
    """
    # Skip if June already has completed sites.
    have = att_db.execute(text("""
        SELECT COUNT(*) FROM demo.work_assignments
        WHERE status = 5 AND completed_at IS NOT NULL
          AND completed_at >= DATE '2026-06-01'
          AND completed_at <  DATE '2026-07-01'
    """)).scalar() or 0
    if have >= 2:
        return 0, 0

    # Reuse the same PO/activity catalog the per-month pass uses.
    pta_rows = proj_db.execute(text("""
        SELECT pta.id, pta.po_type_id, pta.activity_id, pta.amount,
               pt.purchase_order_id, pt.type_id
        FROM demo.po_type_activities pta
        JOIN demo.po_types pt ON pt.id = pta.po_type_id
        WHERE pta.amount IS NOT NULL AND pta.amount > 0
    """)).fetchall()
    by_po: dict[int, list] = {}
    for r in pta_rows:
        by_po.setdefault(r.purchase_order_id, []).append(r)

    site_pool = att_db.execute(text("""
        SELECT DISTINCT ws.purchase_order_id AS po, ws.project_id,
               ws.circle_id, ws.site_id
        FROM demo.work_sites ws
        WHERE ws.purchase_order_id IS NOT NULL
        ORDER BY ws.purchase_order_id, ws.site_id
    """)).fetchall()
    if not site_pool:
        return 0, 0

    eid_row = att_db.execute(text(
        "SELECT employee_id FROM demo.work_assignments LIMIT 1"
    )).fetchone()
    if not eid_row:
        return 0, 0
    eid = eid_row.employee_id

    ws_created = wd_created = 0
    for k in range(2 - have):
        sp = site_pool[k % len(site_pool)]
        pta_options = by_po.get(sp.po, [])
        if not pta_options:
            continue
        pta = pta_options[k % len(pta_options)]

        ws_anchor = _utc(dt.datetime(2026, 6, 2 + k * 4, 9, 30))
        wa_completed_at = _utc(dt.datetime(2026, 6, 8 + k * 4, 16, 0))
        wd_submitted_at = _utc(dt.datetime(2026, 6, 10 + k * 4, 11, 0))

        wsid = nid()
        att_db.add(D.WorkSite(
            id=wsid, purchase_order_id=sp.po, project_id=sp.project_id,
            circle_id=sp.circle_id, site_id=sp.site_id, status=1,
            started_at=ws_anchor,
            created_at=ws_anchor, updated_at=ws_anchor,
        ))
        att_db.flush()

        wsaid = nid()
        att_db.add(D.WorkSiteActivity(
            id=wsaid, work_site_id=wsid,
            type_id=pta.type_id, activity_id=pta.activity_id,
            status=1, created_at=ws_anchor, updated_at=ws_anchor,
        ))
        att_db.flush()

        waid = nid()
        att_db.add(D.AssignWork(
            id=waid, employee_id=eid, work_id=wsaid, work_site_id=wsid,
            status=5, wd_status=2, wcc_status=0, invoice_status=0,
            assigned_by=admin_id,
            started_at=ws_anchor + dt.timedelta(days=1),
            completed_at=wa_completed_at,
            created_at=ws_anchor, updated_at=wa_completed_at,
        ))
        att_db.flush()

        qty = 5 + k
        amount = round(qty * float(pta.amount), 2)
        att_db.add(D.WorkDoneSubmission(
            id=nid(), work_assignment_id=waid, work_site_id=wsid,
            submitted_by=admin_id, submitted_role="ADMIN",
            status=2, amount=amount,
            po_type_activity_id=pta.id,
            submitted_at=wd_submitted_at,
            created_at=wd_submitted_at, updated_at=wd_submitted_at,
        ))
        ws_created += 1
        wd_created += 1

        # WorkProgress rows so the manpower-cost calculator picks up this
        # site (it counts distinct work-days per employee × site).
        for p_i in range(3):
            prog_start = ws_anchor + dt.timedelta(days=1 + p_i, hours=0)
            prog_end = prog_start + dt.timedelta(hours=7)
            att_db.add(D.WorkProgress(
                id=nid(), work_id=waid, work_site_id=wsid,
                employee_id=eid, status=6,
                started_at=prog_start, ended_at=prog_end,
                created_at=prog_start, updated_at=prog_end,
            ))

    att_db.commit()
    return ws_created, wd_created


def _backfill_june_wip(att_db, proj_db, admin_id: int):
    """A few WIP assignments started in June so ``/stats/wd`` (MTD WIP
    PO-activity total) returns a non-zero value.
    """
    have = att_db.execute(text("""
        SELECT COUNT(*) FROM demo.work_assignments
        WHERE status = 3 AND started_at IS NOT NULL
          AND started_at >= DATE '2026-06-01'
          AND started_at <  DATE '2026-07-01'
    """)).scalar() or 0
    if have >= 3:
        return 0

    # Pick existing work_site + activity pairs whose PO actually has a
    # PO-activity rate so the WIP total resolves to >0.
    candidates = att_db.execute(text("""
        SELECT wsa.id AS wsa_id, wsa.work_site_id, wsa.type_id, wsa.activity_id,
               ws.purchase_order_id
        FROM demo.work_site_activities wsa
        JOIN demo.work_sites ws ON ws.id = wsa.work_site_id
        WHERE ws.purchase_order_id IS NOT NULL
        ORDER BY wsa.id
    """)).fetchall()
    if not candidates:
        return 0

    # Filter to those whose (po, type, activity) actually have an amount.
    pta_keys = {
        (r.purchase_order_id, r.type_id, r.activity_id): float(r.amount or 0)
        for r in proj_db.execute(text("""
            SELECT pt.purchase_order_id, pt.type_id,
                   pta.activity_id, pta.amount
            FROM demo.po_type_activities pta
            JOIN demo.po_types pt ON pt.id = pta.po_type_id
            WHERE pta.is_active = 1 AND pta.amount > 0
        """)).fetchall()
    }
    usable = [
        c for c in candidates
        if (c.purchase_order_id, c.type_id, c.activity_id) in pta_keys
    ]
    if not usable:
        return 0

    eid_row = att_db.execute(text(
        "SELECT employee_id FROM demo.work_assignments LIMIT 1"
    )).fetchone()
    if not eid_row:
        return 0
    eid = eid_row.employee_id

    n = 0
    to_make = 3 - have
    for k in range(to_make):
        c = usable[k % len(usable)]
        started_at = _utc(dt.datetime(2026, 6, 3 + k * 4, 9, 0))
        att_db.add(D.AssignWork(
            id=nid(), employee_id=eid, work_id=c.wsa_id,
            work_site_id=c.work_site_id,
            status=3, wd_status=0, wcc_status=0, invoice_status=0,
            assigned_by=admin_id,
            started_at=started_at,
            created_at=started_at - dt.timedelta(hours=1),
            updated_at=started_at,
        ))
        n += 1

    att_db.commit()
    return n


def _ensure_june_workprogress(att_db):
    """Idempotently attach a small WorkProgress trail to every June 2026
    completed assignment that has none yet, so the manpower-cost path
    contributes to ``/stats/expenses`` and Income-vs-Expense June.
    """
    rows = att_db.execute(text("""
        SELECT wa.id AS waid, wa.work_site_id AS wsid,
               wa.employee_id AS eid, wa.completed_at AS done_at
        FROM demo.work_assignments wa
        LEFT JOIN demo.work_progress wp
               ON wp.work_id = wa.id
        WHERE wa.status = 5
          AND wa.completed_at >= DATE '2026-06-01'
          AND wa.completed_at <  DATE '2026-07-01'
          AND wa.employee_id IS NOT NULL
        GROUP BY wa.id, wa.work_site_id, wa.employee_id, wa.completed_at
        HAVING COUNT(wp.id) = 0
    """)).fetchall()
    if not rows:
        return 0

    created = 0
    for r in rows:
        anchor = r.done_at - dt.timedelta(days=3)
        for p_i in range(3):
            ps = anchor + dt.timedelta(days=p_i, hours=0)
            pe = ps + dt.timedelta(hours=7)
            att_db.add(D.WorkProgress(
                id=nid(), work_id=r.waid, work_site_id=r.wsid,
                employee_id=r.eid, status=6,
                started_at=ps, ended_at=pe,
                created_at=ps, updated_at=pe,
            ))
            created += 1
    att_db.commit()
    return created


def _finalize_may_sites(att_db):
    """Make every May 2026 work-site derived-complete by retiring any
    non-terminal assignment on it (status 1/2/3/4/6/7 -> 8 REASSIGNED).

    Income vs Expense only counts a site once *all* its assignments are
    terminal (5/8/9) AND at least one is COMPLETED. The May seed left
    several extra in-flight assignments on the same sites, blocking the
    rollup. We never invent a fake completion: existing COMPLETED rows
    carry the anchor; mixed-status siblings just transition to
    REASSIGNED so the rollup unblocks.
    """
    # Sites that already have at least one COMPLETED assignment in May.
    may_sites = [r.work_site_id for r in att_db.execute(text("""
        SELECT DISTINCT wa.work_site_id
        FROM demo.work_assignments wa
        WHERE wa.status = 5
          AND wa.completed_at >= DATE '2026-05-01'
          AND wa.completed_at <  DATE '2026-06-01'
    """)).fetchall()]
    if not may_sites:
        return 0
    res = att_db.execute(text("""
        UPDATE demo.work_assignments
           SET status = 8,
               cancelled_at = COALESCE(cancelled_at, NOW()),
               updated_at = NOW()
         WHERE work_site_id = ANY(:ids)
           AND status NOT IN (5, 8, 9)
        RETURNING id
    """), {"ids": may_sites}).fetchall()
    att_db.commit()
    return len(res)


def _backfill_pending_wccs(att_db, admin_id: int):
    """Seed ``wcc_status = READY_FOR_SUBMISSION (1)`` assignments with an
    APPROVED Work-Done attached, scattered across the WCC-aging buckets
    (0-7, 8-14, 15-30, 31-60, 60+ days).
    """
    have = att_db.execute(text("""
        SELECT COUNT(*) FROM demo.work_assignments
        WHERE wcc_status = 1
    """)).scalar() or 0
    if have >= 8:
        return 0

    site_rows = att_db.execute(text("""
        SELECT DISTINCT ws.id AS work_site_id, wsa.id AS wsa_id
        FROM demo.work_sites ws
        JOIN demo.work_site_activities wsa ON wsa.work_site_id = ws.id
        ORDER BY ws.id, wsa.id
    """)).fetchall()
    if not site_rows:
        return 0

    eid_row = att_db.execute(text(
        "SELECT employee_id FROM demo.work_assignments LIMIT 1"
    )).fetchone()
    if not eid_row:
        return 0
    eid = eid_row.employee_id

    today = TODAY
    # (days_ago, n)
    plan = [(3, 2), (10, 2), (22, 2), (45, 1), (75, 1)]
    n = 0
    for days_ago, count in plan:
        for k in range(count):
            submitted_at = _utc(dt.datetime.combine(
                today - dt.timedelta(days=days_ago),
                dt.time(11, 30 + k * 5),
            ))
            sp = site_rows[(n + k) % len(site_rows)]
            waid = nid()
            att_db.add(D.AssignWork(
                id=waid, employee_id=eid, work_id=sp.wsa_id,
                work_site_id=sp.work_site_id,
                # READY_FOR_SUBMISSION on WCC + APPROVED on WD.
                status=5, wd_status=2, wcc_status=1, invoice_status=0,
                assigned_by=admin_id,
                started_at=submitted_at - dt.timedelta(days=2),
                completed_at=submitted_at - dt.timedelta(hours=2),
                created_at=submitted_at - dt.timedelta(days=2),
                updated_at=submitted_at,
            ))
            att_db.flush()

            att_db.add(D.WorkDoneSubmission(
                id=nid(), work_assignment_id=waid,
                work_site_id=sp.work_site_id,
                submitted_by=admin_id, submitted_role="ADMIN",
                # status=2 -> APPROVED in the model's column comment,
                # which is what the pending-WCC query joins on.
                status=2, amount=15000.0 + n * 1750,
                submitted_at=submitted_at,
                decided_at=submitted_at + dt.timedelta(hours=2),
                decided_by=admin_id,
                created_at=submitted_at, updated_at=submitted_at,
            ))
            n += 1

    att_db.commit()
    return n


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    import app.config  # noqa: F401 — env activation side-effect
    import app.database.sqlalchemy_models as M

    att = M.AttendanceSessionLocal()
    proj = M.ProjectsSessionLocal()
    reimb = M.ReimbursementSessionLocal()
    geo = M.GeoTrackingSessionLocal()

    admin_employees = M.EmployeesSessionLocal()
    admin = admin_employees.execute(text(
        "SELECT employee_id FROM demo.employees WHERE email = 'admin@yopmail.com'"
    )).scalar()
    admin_employees.close()
    if not admin:
        raise RuntimeError("Could not find admin employee_id")

    print("== 6-month interrelated backfill ==")
    print("LAST_6_MONTHS buckets:", _last_six_months())
    print(f"admin employee_id = {admin}")

    fixed = _ensure_completed(att)
    print(f"[1/5] back-stamped completed_at on {fixed} terminal assignments")

    ws_n, wd_n, wp_n = _per_month_work(att, proj, admin)
    print(f"[2/5] per-month work: work_sites={ws_n} wd_submissions={wd_n} work_progress={wp_n}")

    c_n, e_n, d_n = _per_month_claims(reimb, None, admin)
    print(f"[3/5] per-month claims: claims={c_n} expenses={e_n} disbursements={d_n}")

    wcc_n, inv_n, cn_n = _backfill_wcc_chain(att, admin)
    print(f"[4/5] WCC chain: wcc={wcc_n} invoices={inv_n} credit_notes={cn_n}")

    vwa_n, trip_n, vbill_n = _backfill_vendor_chain(att, reimb, admin)
    print(f"[4/5] Vendor chain: vwa={vwa_n} trips={trip_n} vendor_bills={vbill_n}")

    att_n, lv_n, dwp_n, geo_n = _backfill_attendance_geo(att, geo, admin)
    print(f"[5/6] Daily attendance: attendance={att_n} leaves={lv_n} "
          f"daily_work_progress={dwp_n} geo_pings={geo_n}")

    bud_n = _backdate_active_budgets(proj)
    june_ws, june_wd = _backfill_june_completions(att, proj, admin)
    june_wip = _backfill_june_wip(att, proj, admin)
    pend_wcc = _backfill_pending_wccs(att, admin)
    may_finalized = _finalize_may_sites(att)
    june_wp = _ensure_june_workprogress(att)
    print(f"[6/6] Dashboard gaps: active_budgets_backdated={bud_n} "
          f"june_completed_ws={june_ws} june_wd={june_wd} "
          f"june_wip_assignments={june_wip} pending_wccs={pend_wcc} "
          f"may_assignments_finalized={may_finalized} "
          f"june_workprogress_added={june_wp}")
    att.close(); proj.close(); reimb.close(); geo.close()
    print("== done ==")


if __name__ == "__main__":
    main()
