"""Seed the Attendance DB.

Daily attendance for every worker from 2026-05-01 through 2026-06-19, plus
the downstream work-site / WCC / invoice / vendor-work pipelines.

Interrelation rules:
  * Region-aware assignment: workers are assigned to PO'd project work sites
    in their own region (employees.ROSTER[i]["circle"] == project circle_code).
  * On-site check-ins: present (status=P) check-in/out coordinates are placed
    at the worker's primary site (employees.ROSTER[i]["site"]) with small drift.
  * Outstation: long trips to project metros in a *different* region from the
    worker's home.
  * Leave: per-employee planned days off; status L rows reference the
    corresponding leave_applications row via leave_id.
"""

import datetime as dt
import random

from app.models import model as D

from ._common import att, make, nid
from .employees import ROSTER

# ── Calendar window ─────────────────────────────────────────────────────────
START_DATE = dt.date(2026, 5, 1)
END_DATE = dt.date(2026, 6, 19)        # demo "today" (treated as a normal working Friday)
US_HOLIDAYS = {
    dt.date(2026, 5, 25): "Memorial Day",
}

# ── Per-employee planned leave (index in workers list = ROSTER index) ──────
LEAVE_PLAN = {
    1:  [(dt.date(2026, 5, 18), dt.date(2026, 5, 22), "Vacation",
          "Family vacation – pre-approved")],
    4:  [(dt.date(2026, 6, 1),  dt.date(2026, 6, 3),  "Sick",
          "Influenza – doctor's note attached")],
    7:  [(dt.date(2026, 5, 14), dt.date(2026, 5, 14), "Sick",
          "Migraine – single-day rest")],
    10: [(dt.date(2026, 6, 8),  dt.date(2026, 6, 9),  "Personal",
          "House closing")],
    13: [(dt.date(2026, 5, 28), dt.date(2026, 5, 29), "Sick",
          "Post-procedure recovery")],
}
# Outstation: a worker travels to a project metro in a different region.
OUTSTATION_PLAN = {
    2:  [(dt.date(2026, 5, 11), dt.date(2026, 5, 15),
          "Dallas, TX – AT&T FirstNet C-Band tower commissioning")],
    6:  [(dt.date(2026, 6, 8),  dt.date(2026, 6, 12),
          "Seattle, WA – DISH 5G SA core install")],
    9:  [(dt.date(2026, 5, 26), dt.date(2026, 5, 29),
          "Atlanta, GA – Xfinity DOCSIS 4.0 field-engineer training")],
    11: [(dt.date(2026, 6, 15), dt.date(2026, 6, 18),
          "Phoenix, AZ – Verizon backhaul cutover")],
}

# AttendanceStatus enum values (avoids magic numbers downstream).
ATT_P, ATT_A, ATT_L, ATT_IDLE, ATT_H, ATT_WO, ATT_OUT = 1, 2, 3, 4, 5, 6, 9
ROLE_ADMIN = "ADMIN"
APPROVAL_STEPS = ["PM", "OPS", "ADMIN"]


def _leave_for(idx, day):
    for fr, to, kind, reason in LEAVE_PLAN.get(idx, []):
        if fr <= day <= to:
            return kind, reason
    return None


def _outstation_for(idx, day):
    for fr, to, loc in OUTSTATION_PLAN.get(idx, []):
        if fr <= day <= to:
            return loc
    return None


def _day_status(rng, idx, day):
    if day in US_HOLIDAYS:
        return ATT_H
    if day.weekday() >= 5:
        return ATT_WO
    if _leave_for(idx, day) is not None:
        return ATT_L
    if _outstation_for(idx, day) is not None:
        return ATT_OUT
    roll = rng.random()
    if roll < 0.93:
        return ATT_P
    if roll < 0.97:
        return ATT_A
    return ATT_IDLE


def seed_attendance(name_to_empid, vendor_ids, project_info, po_by_project,
                    type_ids, activity_ids):
    print(f"Attendance DB: daily records {START_DATE} → {END_DATE} for all workers ...")
    admin = name_to_empid["Admin User"][0]
    # name_to_empid preserves ROSTER insertion order; the worker list is in
    # ROSTER order (admin filtered out at index 0).
    workers = [eid for _, (eid, role) in name_to_empid.items() if role != "admin"]
    rng = random.Random(20260501)

    days = [START_DATE + dt.timedelta(days=d)
            for d in range((END_DATE - START_DATE).days + 1)]

    # ── 1) Leave / outstation supporting rows, then daily attendance ────────
    leave_lookup = {}      # (eid, day) -> leave_application_id
    out_lookup = {}        # (eid, day) -> outstation_log_id
    att_rows = []          # (att_id, eid, day, status)
    counts = {ATT_P: 0, ATT_A: 0, ATT_L: 0, ATT_OUT: 0,
              ATT_IDLE: 0, ATT_H: 0, ATT_WO: 0}

    for idx, eid in enumerate(workers):
        w = ROSTER[idx]
        site_lat, site_lon = w["site"]
        home_lat, home_lon = w["home"]

        for fr, to, kind, reason in LEAVE_PLAN.get(idx, []):
            ts = dt.datetime.combine(fr, dt.time(9, 0))
            la = make(att, D.LeaveApplication, id=nid(), employee_id=eid,
                      type=kind, from_date=fr, to_date=to, reason=reason,
                      created_at=ts, updated_at=ts)
            att.flush()
            for d in range((to - fr).days + 1):
                leave_lookup[(eid, fr + dt.timedelta(days=d))] = la.id

        for fr, to, loc in OUTSTATION_PLAN.get(idx, []):
            ts = dt.datetime.combine(fr, dt.time(8, 0))
            os_row = make(att, D.OutStationAttendanceLogs, id=nid(),
                          employee_id=eid, from_date=fr, to_date=to, location=loc,
                          created_at=ts, updated_at=ts)
            att.flush()
            for d in range((to - fr).days + 1):
                out_lookup[(eid, fr + dt.timedelta(days=d))] = os_row.id

        for day in days:
            status = _day_status(rng, idx, day)
            # Default row-day timestamp (used for created_at when there is no
            # checkin); 09:00 local for working-day non-present rows, midnight
            # for week-offs/holidays so they sort naturally.
            row_ts = dt.datetime.combine(day, dt.time(9, 0))
            kw = dict(id=nid(), employee_id=eid, status=status)

            if status == ATT_P:
                # On-site check-in/out: coordinates at the worker's primary
                # site (not home), with small drift.
                ci = dt.datetime.combine(day, dt.time(8, 45)) \
                    + dt.timedelta(minutes=rng.randint(0, 45))
                co = dt.datetime.combine(day, dt.time(17, 30)) \
                    + dt.timedelta(minutes=rng.randint(30, 120))
                row_ts = ci
                kw.update(checkin_time=ci, checkout_time=co,
                          checkin_latitude=round(site_lat + rng.uniform(-0.002, 0.002), 6),
                          checkin_longitude=round(site_lon + rng.uniform(-0.002, 0.002), 6),
                          checkout_latitude=round(site_lat + rng.uniform(-0.002, 0.002), 6),
                          checkout_longitude=round(site_lon + rng.uniform(-0.002, 0.002), 6))

            elif status == ATT_IDLE:
                ci = dt.datetime.combine(day, dt.time(9, 5))
                row_ts = ci
                kw.update(checkin_time=ci,
                          checkin_latitude=round(home_lat + rng.uniform(-0.003, 0.003), 6),
                          checkin_longitude=round(home_lon + rng.uniform(-0.003, 0.003), 6),
                          employee_remarks="Forgot to check out")

            elif status == ATT_OUT:
                # Out-of-region trip: coords shifted significantly from home.
                ci = dt.datetime.combine(day, dt.time(8, 30))
                co = ci + dt.timedelta(hours=10)
                row_ts = ci
                kw.update(checkin_time=ci, checkout_time=co,
                          checkin_latitude=round(home_lat + 1.2, 6),
                          checkin_longitude=round(home_lon - 1.5, 6),
                          checkout_latitude=round(home_lat + 1.2, 6),
                          checkout_longitude=round(home_lon - 1.5, 6),
                          employee_remarks=_outstation_for(idx, day),
                          out_att_id=out_lookup.get((eid, day)))

            elif status == ATT_L:
                kind, reason = _leave_for(idx, day)
                kw.update(employee_remarks=f"{kind}: {reason}",
                          leave_id=leave_lookup.get((eid, day)))

            elif status == ATT_H:
                kw["employee_remarks"] = US_HOLIDAYS[day]

            # Anchor the row's creation timestamp to the attendance day so
            # WO/H/A/L rows are queryable by date (the schema has no explicit
            # attendance_date column).
            kw["created_at"] = row_ts
            kw["updated_at"] = row_ts

            a = make(att, D.Attendance, **kw)
            att.flush()
            att_rows.append((a.id, eid, day, status))
            counts[status] += 1

    att.commit()
    print(f"  attendance rows: {len(att_rows)}  "
          f"[P={counts[ATT_P]} A={counts[ATT_A]} L={counts[ATT_L]} "
          f"OUT={counts[ATT_OUT]} IDLE={counts[ATT_IDLE]} "
          f"H={counts[ATT_H]} WO={counts[ATT_WO]}]")

    # ── 2) Approvals: approve everything older than 2 weeks ago ────────────
    cutoff = END_DATE - dt.timedelta(days=14)
    approved = 0
    for aid, eid, day, status in att_rows:
        if status != ATT_P or day > cutoff:
            continue
        for step in APPROVAL_STEPS:
            make(att, D.AttendanceApproval, id=nid(), attendance_id=aid,
                 employee_id=eid, approver_id=admin, status=1, step=step)
        approved += 1
    att.commit()
    print(f"  attendance approvals: {approved * len(APPROVAL_STEPS)} "
          f"({approved} rows × {len(APPROVAL_STEPS)} steps)")

    # ── 3) Work sites + activities for the 4 PO'd projects ─────────────────
    # wsa_pool keeps each entry's project circle so step 4 can pick workers
    # from the matching region.
    # WorkSite.created_at / started_at are aligned to the canonical "start
    # date" the UI computes from WorkProgress (MIN(started_at) per site, which
    # is dt.datetime.combine(START_DATE, time(9,30))). Aligning them means
    # the displayed start_date == created_at, and the list sorts cleanly in
    # descending order. A per-site second offset keeps the sort deterministic.
    ws_list, wsa_pool = [], []
    ws_anchor = dt.datetime.combine(START_DATE, dt.time(9, 30))
    ws_counter = 0
    for info in project_info[:4]:
        po = po_by_project[info["id"]]
        for sid in info["site_ids"]:
            ws_ts = ws_anchor + dt.timedelta(seconds=ws_counter)
            ws_counter += 1
            ws = make(att, D.WorkSite, id=nid(), purchase_order_id=po,
                      project_id=info["id"], circle_id=info["circle_id"],
                      site_id=sid, status=1,
                      started_at=ws_ts,
                      created_at=ws_ts, updated_at=ws_ts)
            att.flush()
            ws_list.append(ws.id)
            for t in range(2):
                wsa = make(att, D.WorkSiteActivity, id=nid(), work_site_id=ws.id,
                           type_id=type_ids[t % len(type_ids)],
                           activity_id=activity_ids[t % len(activity_ids)], status=1,
                           created_at=ws_ts, updated_at=ws_ts)
                att.flush()
                wsa_pool.append((info["circle_code"], ws.id, wsa.id))
    att.commit()

    # Group worker employee_ids by region for region-aware assignment.
    workers_by_circle = {}
    for idx, eid in enumerate(workers):
        workers_by_circle.setdefault(ROSTER[idx]["circle"], []).append(eid)

    # ── 4) Assignments + work-done + work-progress ──────────────────────────
    WA_POOL   = [1, 2, 3, 5, 6, 2, 3, 5]
    WD_POOL   = [2, 2, 1, 3]
    WP_POOL   = [3, 5, 6]
    WAPP_POOL = [1, 1, 0, 2]
    WCC_POOL  = [2, 3, 2, 4]
    INV_POOL  = [1, 2, 4, 3]

    half = max(1, len(wsa_pool) // 2)
    assignments = []
    base_sub = dt.datetime(2026, 5, 8, 10, 0)
    per_circle_idx = {}        # circle_code -> running counter

    for i, (pcode, wsid, wsaid) in enumerate(wsa_pool):
        # Pick a worker in the project's region; fall back to any worker.
        pool = workers_by_circle.get(pcode) or workers
        j = per_circle_idx.get(pcode, 0)
        eid = pool[j % len(pool)]
        per_circle_idx[pcode] = j + 1

        wd_status = WD_POOL[i % len(WD_POOL)] if i < half else 0
        wa = make(att, D.AssignWork, id=nid(), employee_id=eid, work_id=wsaid,
                  work_site_id=wsid, status=WA_POOL[i % len(WA_POOL)],
                  wd_status=wd_status,
                  wcc_status=(WCC_POOL[i % len(WCC_POOL)] if i < 4 else 0),
                  invoice_status=(INV_POOL[i % len(INV_POOL)] if i < 4 else 0),
                  assigned_by=admin)
        att.flush()
        assignments.append((wa.id, wsid, eid))

    for i, (waid, wsid, eid) in enumerate(assignments[:half]):
        sub_ts = base_sub + dt.timedelta(days=i * 3)
        wd = WD_POOL[i % len(WD_POOL)]
        # Anchor created_at to submitted_at so list views that sort by
        # created_at DESC return the most recent submission first.
        sub = make(att, D.WorkDoneSubmission, id=nid(), work_assignment_id=waid,
                   work_site_id=wsid, submitted_by=admin, submitted_role=ROLE_ADMIN,
                   status=wd, amount=12500.0 + i * 750, submitted_at=sub_ts,
                   created_at=sub_ts, updated_at=sub_ts)
        att.flush()
        evs = [("CREATED", 0, 1)]
        if wd in (2, 3):
            evs.append(("SUBMITTED", 1, 2))
        if wd == 3:
            evs.append(("REVERTED", 2, 3))
        for ev_i, (action, fr, to) in enumerate(evs):
            ev_ts = sub_ts + dt.timedelta(hours=ev_i)
            make(att, D.WorkDoneSubmissionEvent, id=nid(), submission_id=sub.id,
                 action=action, from_status=fr, to_status=to,
                 actor_id=admin, actor_role=ROLE_ADMIN,
                 created_at=ev_ts)
        make(att, D.WorkProgress, id=nid(), work_id=waid, work_site_id=wsid,
             employee_id=eid, status=WP_POOL[i % len(WP_POOL)],
             started_at=sub_ts, ended_at=sub_ts + dt.timedelta(hours=6),
             created_at=sub_ts, updated_at=sub_ts)

    for i, wsid in enumerate(ws_list):
        make(att, D.WorkApproval, id=nid(), work_site_id=wsid, type_id=type_ids[0],
             employee_id=admin, step=APPROVAL_STEPS[i % 3], approver_id=admin,
             status=WAPP_POOL[i % len(WAPP_POOL)])
    att.commit()

    # ── 4b) Coverage pass: ensure EVERY worker has at least one assignment so
    # the /work/sites/{employee_id}?date drill-down returns data when the user
    # clicks any attendance row. Workers not picked in the regional rotation
    # above get a synthetic assignment on a wsa from their own region (or any
    # wsa as fallback when their region has no PO'd project).
    assignments_by_eid = {}
    for waid, wsid, eid in assignments:
        assignments_by_eid.setdefault(eid, []).append((waid, wsid))
    worker_idx_by_eid = {eid: idx for idx, eid in enumerate(workers)}
    fill_added = 0
    for idx, eid in enumerate(workers):
        if eid in assignments_by_eid:
            continue
        pcode = ROSTER[idx]["circle"]
        regional = [t for t in wsa_pool if t[0] == pcode] or wsa_pool
        _, wsid, wsaid = regional[idx % len(regional)]
        wa = make(att, D.AssignWork, id=nid(), employee_id=eid, work_id=wsaid,
                  work_site_id=wsid, status=2, wd_status=0,
                  wcc_status=0, invoice_status=0, assigned_by=admin)
        att.flush()
        assignments_by_eid.setdefault(eid, []).append((wa.id, wsid))
        fill_added += 1
    att.commit()
    print(f"  assignments by region: "
          f"{ {c: per_circle_idx.get(c, 0) for c in workers_by_circle if per_circle_idx.get(c)} }"
          f"  (+ {fill_added} coverage fill-ins)")

    # ── 4c) Daily WorkProgress: one progress row per worker per present-day so
    # /work/sites/{employee_id}?date and /work/site/progress/{ws_id} return
    # data on every date the user marked attendance. The chosen assignment
    # rotates across the worker's owned (waid, wsid) pairs so multi-site
    # workers exercise more than one site over the month.
    wp_per_day = 0
    for aid, eid, day, status in att_rows:
        if status != ATT_P:
            continue
        pairs = assignments_by_eid.get(eid)
        if not pairs:
            continue
        waid, wsid = pairs[day.toordinal() % len(pairs)]
        idx = worker_idx_by_eid[eid]
        slat, slon = ROSTER[idx]["site"]
        started = dt.datetime.combine(day, dt.time(9, 30))
        ended = dt.datetime.combine(day, dt.time(16, 30))
        make(att, D.WorkProgress, id=nid(), work_id=waid, work_site_id=wsid,
             employee_id=eid, status=6,
             started_at=started, ended_at=ended,
             start_latitude=round(slat + 0.0012, 6),
             start_longitude=round(slon - 0.0012, 6),
             ended_latitude=round(slat - 0.0009, 6),
             ended_longitude=round(slon + 0.0009, 6),
             remarks=f"Field work {day.isoformat()} — visit logged on-site",
             created_at=started, updated_at=ended)
        wp_per_day += 1
    att.commit()
    print(f"  daily work_progress rows: {wp_per_day} (one per present-day per worker)")

    # ── 5) WCC + invoice (+ files / credit notes) — USD amounts ────────────
    n_wcc = n_inv = 0
    for i, (waid, wsid, eid) in enumerate(assignments[:4]):
        bundle = nid()
        wcc_status = WCC_POOL[i % len(WCC_POOL)]
        sub_ts = base_sub + dt.timedelta(days=i * 5)
        n_wcc += 1
        # Realistic WCC values: snapshot work-done amount + the receivable
        # the client agreed to (slightly less than work-done for accepted /
        # equal for in-flight). Dashboards (WCC pipeline / aging) and the
        # WCC detail screen rely on these to display dollar figures.
        wcc_work_done = 22500.0 + i * 3500
        if wcc_status == 3:        # ACCEPTED — receivable confirmed slightly below work-done
            wcc_recv = round(wcc_work_done * 0.96, 2)
        elif wcc_status == 4:      # REJECTED — receivable zero per accounting policy
            wcc_recv = 0.0
        else:                      # SUBMITTED / READY — expected = work-done
            wcc_recv = wcc_work_done
        wcc = make(att, D.WCCSubmission, id=nid(), wcc_bundle_id=bundle,
                   work_assignment_id=waid, work_site_id=wsid,
                   wcc_no=f"WCC-2026-{n_wcc:04d}", wcc_status=wcc_status,
                   work_done=wcc_work_done, wcc_recieving_amt=wcc_recv,
                   wcc_submit_date=sub_ts.date(),
                   wcc_recieve_date=(sub_ts.date() + dt.timedelta(days=7)
                                     if wcc_status in (3, 4) else None),
                   wcc_sign_completion_dt=sub_ts.date() - dt.timedelta(days=2),
                   invoice_no=f"INV-2026-{n_inv + 1:04d}",
                   remarks=f"Bundle {n_wcc} — site work signed off by client PM",
                   submitted_by=admin, submitted_role=ROLE_ADMIN, submitted_at=sub_ts,
                   created_at=sub_ts, updated_at=sub_ts)
        att.flush()
        wcc_evs = [("CREATED", 0, 1), ("SUBMITTED", 1, 2)]
        if wcc_status == 3:
            wcc_evs.append(("ACCEPTED", 2, 3))
        elif wcc_status == 4:
            wcc_evs.append(("REJECTED", 2, 4))
        for action, fr, to in wcc_evs:
            make(att, D.WCCEvent, id=nid(), wcc_submission_id=wcc.id, action=action,
                 from_status=fr, to_status=to, actor_id=admin, actor_role=ROLE_ADMIN)

        inv_status = INV_POOL[i % len(INV_POOL)]
        n_inv += 1
        inv = make(att, D.InvoiceSubmission, id=nid(), wcc_bundle_id=bundle,
                   work_site_id=wsid, invoice_no=f"INV-2026-{n_inv:04d}",
                   invoice_date=sub_ts.date(),
                   invoice_amount=18500.0 + i * 2750, invoice_status=inv_status,
                   submitted_by=admin, submitted_role=ROLE_ADMIN, submitted_at=sub_ts)
        att.flush()
        inv_actions = ["CREATED", "SUBMITTED"]
        inv_actions += {2: ["ACCEPTED"], 3: ["REJECTED"],
                        4: ["ACCEPTED", "PAID"]}.get(inv_status, [])
        for action in inv_actions:
            make(att, D.InvoiceEvent, id=nid(), invoice_submission_id=inv.id,
                 action=action, actor_id=admin, actor_role=ROLE_ADMIN)
        make(att, D.InvoiceFile, id=nid(), invoice_id=inv.id,
             file_path=f"/invoices/2026/INV-2026-{n_inv:04d}.pdf")
        if inv_status == 3:
            make(att, D.CreditNote, id=nid(), invoice_id=inv.id,
                 credit_number=f"CN-2026-{n_inv:04d}",
                 credit_amount=1850.0, is_active=1)
    att.commit()

    # ── 6) Vendor work + transport trips, region-aligned ──────────────────
    # Vendor index per PO'd project — matches projects.PROJECT_VENDOR_IDX so
    # the vendor handling each project's vendor PO also gets a vendor work
    # assignment on a site of that same project.
    PROJECT_VENDOR_IDX = [0, 3, 2, 1]
    VW_POOL   = [1, 2, 3, 6]
    VWP_POOL  = [3, 5]
    vwa_ids, trip_ids = [], []
    # One vendor work assignment per PO'd project — pick the first WSA of
    # each project (project k owns wsa_pool[k*4 : k*4 + 4]).
    sites_per_project = 4  # 2 sites × 2 activities
    for k in range(4):
        pcode, wsid, wsaid = wsa_pool[k * sites_per_project]
        vid = vendor_ids[PROJECT_VENDOR_IDX[k]]
        vwa = make(att, D.VendorWorkAssignment, id=nid(), vendor_id=vid,
                   work_site_activity_id=wsaid, work_site_id=wsid,
                   status=VW_POOL[k % len(VW_POOL)], assigned_by=admin)
        att.flush()
        make(att, D.VendorWorkProgress, id=nid(), vendor_work_assignment_id=vwa.id,
             work_site_id=wsid, vendor_id=vid, status=VWP_POOL[k % len(VWP_POOL)])
        make(att, D.VendorWorkApproval, id=nid(), vendor_work_assignment_id=vwa.id,
             work_site_id=wsid, vendor_id=vid, step=APPROVAL_STEPS[k % 3],
             approver_id=admin, status=WAPP_POOL[k % len(WAPP_POOL)])
        vwa_ids.append(vwa.id)

    # Transport trips for the regional vendors — each leg uses the vendor's
    # warehouse city and the matching project's primary site.
    TRIP_DATES = [dt.date(2026, 5, 6),  dt.date(2026, 5, 19),
                  dt.date(2026, 6, 2),  dt.date(2026, 6, 16)]
    VT_POOL = [1, 3, 6, 7]
    VENDOR_WAREHOUSE = {
        0: "Corning Plant – Corning, NY",
        1: "CommScope Warehouse – Hickory, NC",
        2: "Crown Castle Yard – Houston, TX",
        3: "American Tower DC – Boston, MA",
    }
    for k in range(4):
        vidx = PROJECT_VENDOR_IDX[k]
        vid = vendor_ids[vidx]
        warehouse = VENDOR_WAREHOUSE[vidx]
        site_addr = f"{project_info[k]['name']} – {project_info[k]['primary_city']}"
        # Per-leg distance + agreed rate → trip_amount; populates trip table
        # and the transport spend widget.
        leg_km_out = 320.0 + k * 45.0
        leg_km_back = leg_km_out
        total_km = round(leg_km_out + leg_km_back, 2)
        rate_per_km = 2.85 + k * 0.20            # USD per km
        trip_amount = round(total_km * rate_per_km, 2)
        trip = make(att, D.VendorTransportTrip, id=nid(), vendor_id=vid,
                    trip_date=TRIP_DATES[k], status=VT_POOL[k % len(VT_POOL)],
                    vehicle_no=f"NY-{2000 + k * 11}-DM", vehicle_type="Box Truck",
                    driver_name=["Mark Reilly", "Susan Park", "Carlos Diaz", "Henry Wu"][k],
                    total_km=total_km, rate_per_km=rate_per_km,
                    trip_amount=trip_amount,
                    cargo_details=f"Tower hardware bundle {k + 1}",
                    weight_kg=round(1850.0 + k * 220.0, 2),
                    remarks="On-time delivery; signed off by site supervisor",
                    created_by=admin)
        att.flush()
        make(att, D.VendorTransportTripLeg, id=nid(),
             vendor_transport_trip_id=trip.id, leg_order=1,
             from_location=warehouse, to_location=site_addr,
             leg_km=leg_km_out)
        make(att, D.VendorTransportTripLeg, id=nid(),
             vendor_transport_trip_id=trip.id, leg_order=2,
             from_location=site_addr, to_location=warehouse,
             leg_km=leg_km_back)
        trip_ids.append(trip.id)
    att.commit()
    print(f"  work_sites={len(ws_list)} activities={len(wsa_pool)} "
          f"assignments={len(assignments)} wcc={n_wcc} invoices={n_inv} "
          f"vendor_work={len(vwa_ids)} transport_trips={len(trip_ids)}")
    return ws_list, vwa_ids, trip_ids


def load_attendance_refs():
    """Re-derive (ws_ids, vwa_ids, trip_ids) from existing demo Attendance DB.

    Used by selective reseeding so reimbursement can run without reseeding
    attendance.
    """
    from sqlalchemy import select

    ws_ids = [r.id for r in att.execute(
        select(D.WorkSite).order_by(D.WorkSite.id)
    ).scalars()]
    vwa_ids = [r.id for r in att.execute(
        select(D.VendorWorkAssignment).order_by(D.VendorWorkAssignment.id)
    ).scalars()]
    trip_ids = [r.id for r in att.execute(
        select(D.VendorTransportTrip).order_by(D.VendorTransportTrip.id)
    ).scalars()]
    return ws_ids, vwa_ids, trip_ids
