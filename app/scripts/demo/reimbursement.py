"""Seed the Reimbursement DB: claims, expenses, approvals, disbursements, vendor bills.

Claims are tied to real workers and real project sites:
  * Travel claims route from the worker's home city to a project city the
    worker actually has a tie to (or a sensible cross-region destination).
  * Claim sites link to the project's first site so the claim "belongs" to
    that PO'd project.
"""

import datetime as dt

from app.models import model as D

from ._common import make, nid, reimb
from .employees import ROSTER


def seed_reimbursement(name_to_empid, project_info, po_by_project,
                       ws_ids, vwa_ids, trip_ids, vendor_ids):
    print("Reimbursement DB: claims, expenses, approvals, disbursements, vendor bills ...")
    admin = name_to_empid["Admin User"][0]
    workers = [(eid, name) for name, (eid, role) in name_to_empid.items()
               if role != "admin"]

    # 10 claims spread across May–June 2026 with realistic categories/statuses.
    # (offset_days_from_may1, worker_idx, project_idx, category, type, status,
    #  expenses[(type, amt)])
    CLAIMS = [
        # Sarah Williams (NE/NYC) — short trip to NYC project. Approved.
        (5,  1, 0, "Travel",        "single_site",  "Approved by ADMIN",
            [("Local Transport", 88.25), ("Meals", 47.10)]),
        # Michael Brown (WC/LA) — on outstation to Dallas project May 11–15.
        (8,  2, 4, "Travel",        "single_site",  "Approved by ADMIN",
            [("Flight", 425.50), ("Hotel", 540.00), ("Meals", 142.30)]),
        # David Miller (MW/Chicago) — multi-day at Chicago PO'd project.
        (12, 4, 2, "Accommodation", "multiple_site", "Approved by PM",
            [("Hotel", 410.00), ("Local Transport", 72.30)]),
        # Robert Wilson (SE/Atlanta) — Atlanta PO'd project, single-site travel.
        (15, 6, 3, "Travel",        "single_site",  "Approved by ADMIN",
            [("Flight", 388.00), ("Local Transport", 95.00), ("Meals", 96.40)]),
        # Daniel Hall (NE/Boston) — meals during Back Bay site work.
        (19, 14, 1, "Food",         "general",      "Approved by ADMIN",
            [("Meals", 47.85), ("Meals", 53.10)]),
        # Christopher Lopez (SW/Denver) — fuel for site visits.
        (22, 12, None, "Fuel",      "general",      "Approved by ADMIN",
            [("Fuel", 71.20)]),
        # Ashley Taylor (SW/Houston) — outstation to Atlanta May 26–29. Rejected for missing receipt.
        (26, 9, 3, "General",       "general",      "Rejected",
            [("Miscellaneous", 230.00)]),
        # John Anderson (NE/NYC) — multi-site, NYC project. Approved.
        (30, 0, 0, "Travel",        "multiple_site","Approved by ADMIN",
            [("Local Transport", 165.40), ("Meals", 110.25)]),
        # Amanda Hernandez (PNW/Portland) — outstation to Phoenix Jun 15–18. Pending.
        (38, 11, 9, "Travel",       "single_site",  "Pending",
            [("Flight", 295.00), ("Hotel", 215.00)]),
        # Jennifer Davis (MW/Naperville) — accommodation for Chicago project. Pending.
        (44, 5, 2, "Accommodation", "single_site",  "Pending",
            [("Hotel", 380.00), ("Meals", 64.50)]),
    ]

    claim_records = []
    claim_to_pidx = {}
    for i, (off, widx, pidx, category, ctype, status, expenses) in enumerate(CLAIMS):
        eid, _ = workers[widx]
        worker = ROSTER[widx]
        cid = nid()
        claim_date = dt.date(2026, 5, 1) + dt.timedelta(days=off)
        make(reimb, D.Claims, id=cid, claim_unique_id=f"CLM-2026-{i + 1:04d}",
             employee_id=eid, claim_category=category,
             claim_type=ctype, claim_date=claim_date, status=status)
        reimb.flush()

        expense_ids, total = [], 0.0
        # Destination city: project's primary city when linked, else worker's site city.
        dest_city = (project_info[pidx]["primary_city"] if pidx is not None
                     else worker["site_city"])
        from_city = f"{worker['city']}, {worker['state']}"

        for j, (etype, amt) in enumerate(expenses):
            total += amt
            is_travel = etype in ("Flight", "Local Transport")
            exp = make(reimb, D.ClaimExpense, id=nid(), claim_id=cid,
                       expense_type=etype, amount_of_expense=amt,
                       travelling_from=from_city if is_travel else None,
                       travelling_to=dest_city if is_travel else None)
            reimb.flush()
            expense_ids.append(exp.id)
            make(reimb, D.ClaimFile, id=nid(), expense_id=exp.id,
                 file_path=f"/claims/2026/CLM-2026-{i + 1:04d}/receipt_{j + 1}.jpg")
            if is_travel:
                # Companion is another worker on the same project's region (or next worker).
                companion_eid = workers[(widx + 1) % len(workers)][0]
                make(reimb, D.ExpenseTravelCompanion, id=nid(), expense_id=exp.id,
                     employee_id=companion_eid)

        # claim_site link: every claim that names a project gets at least one
        # row so /claim/by-site returns the claim when the matching site is
        # browsed. multiple_site claims attach 2 sites, work_site_id is only
        # populated when the project is among the 4 PO'd projects.
        if ctype in ("single_site", "multiple_site") and pidx is not None:
            info = project_info[pidx]
            wsid = ws_ids[pidx] if pidx < len(ws_ids) else None
            n_sites = 2 if ctype == "multiple_site" else 1
            sites_to_link = info["site_ids"][:n_sites]
            if sites_to_link:
                split = round(total * 0.6 / len(sites_to_link), 2)
                for s_i, site_id in enumerate(sites_to_link):
                    make(reimb, D.ClaimSite, id=nid(), claim_id=cid, site_id=site_id,
                         project_id=info["id"],
                         purchase_order_id=po_by_project.get(info["id"]),
                         work_site_id=wsid if s_i == 0 else None,
                         amount_site=split)

        claim_records.append((cid, eid, status, round(total, 2)))
        claim_to_pidx[cid] = pidx
    reimb.commit()

    # Coverage pass: every site_id on the 4 PO'd projects must have at least
    # one claim_site so /claim/by-site/{site_id} returns rows for any site a
    # worker can be marked present at via the attendance drill-down.
    linked_sites = {
        sid for (sid,) in reimb.query(D.ClaimSite.site_id).distinct().all()
    }
    project_claims = {}
    for cid_, _, _, _ in claim_records:
        p_idx = claim_to_pidx.get(cid_)
        if p_idx is not None and p_idx < 4:
            project_claims.setdefault(project_info[p_idx]["id"], []).append(cid_)
    fallback_cid = claim_records[0][0]
    n_fill = 0
    for pidx, info in enumerate(project_info[:4]):
        pid = info["id"]
        wsid = ws_ids[pidx] if pidx < len(ws_ids) else None
        for site_id in info["site_ids"]:
            if site_id in linked_sites:
                continue
            host_cid = (project_claims.get(pid) or [fallback_cid])[0]
            make(reimb, D.ClaimSite, id=nid(), claim_id=host_cid, site_id=site_id,
                 project_id=pid,
                 purchase_order_id=po_by_project.get(pid),
                 work_site_id=wsid,
                 amount_site=50.0)
            linked_sites.add(site_id)
            n_fill += 1
    if n_fill:
        reimb.commit()
        print(f"  claim_site coverage fill: +{n_fill} (every PO'd site now has a claim)")

    # Approvals + disbursements for non-pending claims.
    for i, (cid, eid, status, total) in enumerate(claim_records):
        if status == "Pending":
            continue
        is_rejected = "Rejected" in status
        if is_rejected:
            steps = ["PM"]
        elif "PM" in status and "ADMIN" not in status:
            steps = ["PM"]
        else:
            steps = ["PM", "ADMIN"]
        for j, step in enumerate(steps):
            app_status = 2 if (is_rejected and j == len(steps) - 1) else 1
            make(reimb, D.ClaimApproval, id=nid(), employee_id=eid, claim_id=cid,
                 step=step, approver_id=admin, status=app_status)
        if "Approved by ADMIN" in status:
            make(reimb, D.Disbursement, id=nid(), claim_id=cid, employee_id=eid,
                 amount_claimed=total, amount_disbursed=total, disbursed_by=admin)
    reimb.commit()

    # Vendor bills — region-aligned: each PO'd project's regional vendor gets
    # a service bill linked to its vendor work assignment, and the same
    # vendor gets a transport bill for its trip.
    PROJECT_VENDOR_IDX = [0, 3, 2, 1]   # mirrors projects.py / attendance.py
    n_bills = 0
    for k, vwa_id in enumerate(vwa_ids[:3]):
        vidx = PROJECT_VENDOR_IDX[k]
        vid = vendor_ids[vidx]
        bill_amount = 28500.0 + k * 4500
        bill_date = dt.date(2026, 5, 30) + dt.timedelta(days=k * 7)
        bill = make(reimb, D.VendorBill, id=nid(),
                    zoho_bill_id=f"DEMO-ZBILL-SVC-{k + 1:04d}",
                    bill_number=f"VENDOR-INV-2026-{k + 1:04d}",
                    vendor_id=vid, bill_type="service",
                    bill_date=bill_date, due_date=bill_date + dt.timedelta(days=30),
                    period_start=bill_date - dt.timedelta(days=29),
                    period_end=bill_date,
                    actual_amount=bill_amount, billed_amount=bill_amount,
                    amount_difference=0.0, status=[1, 2, 1][k % 3],
                    generated_by=admin, is_active=1)
        reimb.flush()
        make(reimb, D.VendorBillAssignment, id=nid(), vendor_bill_id=bill.id,
             vendor_work_assignment_id=vwa_id, expected_amount=bill_amount)
        n_bills += 1

    for k, tid in enumerate(trip_ids[:2]):
        vidx = PROJECT_VENDOR_IDX[k]
        vid = vendor_ids[vidx]
        trip_amount = 4250.0 + k * 850
        bill_date = dt.date(2026, 6, 1) + dt.timedelta(days=k * 7)
        tbill = make(reimb, D.VendorBill, id=nid(),
                     zoho_bill_id=f"DEMO-ZBILL-TRP-{k + 1:04d}",
                     bill_number=f"TRIP-202606-{k + 1:03d}",
                     vendor_id=vid, bill_type="transport",
                     bill_date=bill_date,
                     due_date=bill_date + dt.timedelta(days=30),
                     period_start=bill_date - dt.timedelta(days=14),
                     period_end=bill_date,
                     actual_amount=trip_amount, billed_amount=trip_amount,
                     amount_difference=0.0, status=1,
                     generated_by=admin, is_active=1)
        reimb.flush()
        make(reimb, D.VendorBillTrip, id=nid(), vendor_bill_id=tbill.id,
             vendor_transport_trip_id=tid, expected_amount=trip_amount)
        n_bills += 1
    reimb.commit()
    print(f"  claims={len(claim_records)} vendor_bills={n_bills}")
