"""Seed the Projects DB: clients, circles, types, activities, projects, sites, POs."""

import datetime as dt

from app.models import model as D

from ._common import make, nid, proj

# US-themed master data: major carriers as clients, FCC-style regional codes
# as "circles", and realistic 5G / FTTH / fiber-backhaul rollout projects.
# (company_name, display, EIN-style tax id, HQ state)
CLIENTS = [
    ("AT&T Mobility LLC",            "AT&T",     "43-1301883", "Texas"),
    ("Verizon Communications Inc.",  "Verizon",  "23-2259884", "New York"),
    ("T-Mobile US, Inc.",            "T-Mobile", "20-0836269", "Washington"),
    ("Comcast Corporation",          "Xfinity",  "27-0000798", "Pennsylvania"),
    ("Lumen Technologies, Inc.",     "Lumen",    "72-0651161", "Louisiana"),
    ("DISH Wireless L.L.C.",         "DISH",     "88-0336997", "Colorado"),
]
# (code, region name) — FCC-style regional grouping used in US telecom rollouts.
CIRCLES = [
    ("NE", "Northeast"),
    ("SE", "Southeast"),
    ("MW", "Midwest"),
    ("SW", "Southwest"),
    ("WC", "West Coast"),
    ("PNW", "Pacific Northwest"),
]
# (project name, client index, circle index, [(site name, city)])
PROJECTS = [
    ("AT&T 5G C-Band Densification - NYC",    0, 0,
        [("Times Square Macro", "New York, NY"), ("Wall Street Small Cell", "New York, NY")]),
    ("Verizon FiOS GPON Expansion - Boston",  1, 0,
        [("Back Bay Hub", "Boston, MA"),         ("Cambridge Kendall", "Cambridge, MA")]),
    ("T-Mobile mid-band 5G - Chicago Loop",   2, 2,
        [("Willis Tower Rooftop", "Chicago, IL"),("Magnificent Mile Node", "Chicago, IL")]),
    ("Xfinity DOCSIS 4.0 Upgrade - Atlanta",  3, 1,
        [("Midtown Plaza", "Atlanta, GA"),       ("Buckhead North", "Atlanta, GA")]),
    ("AT&T FirstNet Tower Build - Dallas",    0, 3,
        [("Downtown Dallas", "Dallas, TX"),      ("Uptown Crossing", "Dallas, TX")]),
    ("Verizon Edge Compute - LA Metro",       1, 4,
        [("DTLA Arts District", "Los Angeles, CA"),("Santa Monica Pier", "Santa Monica, CA")]),
    ("Lumen Long-Haul Fiber - Denver Spur",   4, 3,
        [("Denver Tech Center", "Denver, CO"),   ("Cherry Creek", "Denver, CO")]),
    ("T-Mobile Small-Cell Deployment - Miami",2, 1,
        [("Brickell Avenue", "Miami, FL"),       ("South Beach", "Miami Beach, FL")]),
    ("DISH 5G Standalone - Seattle",          5, 5,
        [("Downtown Seattle", "Seattle, WA"),    ("Bellevue Square", "Bellevue, WA")]),
    ("Verizon Backhaul Refresh - Phoenix",    1, 3,
        [("Phoenix Sky Harbor Edge", "Phoenix, AZ"), ("Scottsdale North", "Scottsdale, AZ")]),
]


def seed_projects(name_to_empid):
    print("Projects DB: clients, circles, types, activities, projects, sites ...")
    admin = name_to_empid["Admin User"][0]

    client_ids = []
    for company, display, gst, state in CLIENTS:
        cid = nid()
        make(proj, D.Client, id=cid, company_name=company, display_name=display,
             gst_number=gst, state=state, address=f"{display} Corporate Office, {state}",
             added_by=admin)
        client_ids.append(cid)

    circle_ids = []
    for code, name in CIRCLES:
        cid = nid()
        make(proj, D.Circle, id=cid, code=code, name=name, added_by=admin)
        circle_ids.append(cid)

    type_ids = [make(proj, D.Type, id=nid(), name=n, added_by=admin).id
                for n in _TYPE_NAMES]
    activity_ids = [make(proj, D.Activity, id=nid(), name=n, added_by=admin).id
                    for n in _ACTIVITY_NAMES]
    proj.commit()

    project_info, n_site = [], 0
    for name, client_idx, circle_idx, site_specs in PROJECTS:
        pid = nid()
        circle = circle_ids[circle_idx]
        code = CIRCLES[circle_idx][0]
        primary_city = site_specs[0][1]  # e.g. "New York, NY"
        make(proj, D.Project, id=pid, name=name, client_id=client_ids[client_idx],
             is_active=1, added_by=admin)
        make(proj, D.ProjectCircle, id=nid(), project_id=pid, circle_id=circle, added_by=admin)
        site_ids_here = []
        for site_name, city in site_specs:
            n_site += 1
            sid = nid()
            make(proj, D.Site, id=sid, circle_id=circle,
                 site_id=f"{code}-{n_site:03d}", name=f"{site_name} BTS",
                 address=f"{site_name}, {city}", added_by=admin)
            proj.flush()  # site must exist before project_sites references it
            make(proj, D.ProjectSite, id=nid(), project_id=pid, site_id=sid, added_by=admin)
            site_ids_here.append(sid)
        project_info.append({
            "id": pid,
            "name": name,
            "client_id": client_ids[client_idx],
            "circle_id": circle,
            "circle_code": code,
            "primary_city": primary_city,
            "site_ids": site_ids_here,
        })
    proj.commit()
    print(f"  clients={len(client_ids)} circles={len(circle_ids)} "
          f"projects={len(project_info)} sites={n_site}")
    return project_info, type_ids, activity_ids


def seed_pos(name_to_empid, vendor_ids, project_info, type_ids, activity_ids):
    print("Projects DB: purchase orders (client + vendor) + PO junction tables ...")
    admin = name_to_empid["Admin User"][0]
    # Vendor index per PO'd project — chosen so the vendor's HQ region matches
    # the project's region (NYC↔Corning NY, Boston↔American Tower MA,
    # Chicago↔Crown Castle, Atlanta↔CommScope NC).
    PROJECT_VENDOR_IDX = [0, 3, 2, 1]
    # Per-activity rate (USD) used both as the PO's commercial rate and as
    # the snapshot dashboards/budget chart read.  Realistic 5G build pricing.
    PO_ACTIVITY_RATE = [9500.00, 11250.00, 8750.00, 12750.00]
    # Per-line-item rate × quantity for client/vendor POs (line totals
    # populate the PO summary screen and the income-vs-expense charts).
    CLIENT_LINE_ITEMS = [
        ("Site survey & RF planning",       12, 4250.00),
        ("Tower civil + foundation works",   6, 18500.00),
    ]
    VENDOR_LINE_ITEMS = [
        ("Tower hardware & antennas",        4, 14750.00),
        ("Cabling, fiber & terminations",   10, 3850.00),
    ]
    # CHECK ck_purchase_orders_kind_exclusive: exactly one of client_id/vendor_id.
    n_client = n_vendor = 0
    po_by_project = {}
    for k in range(4):
        info = project_info[k]
        rate = PO_ACTIVITY_RATE[k % len(PO_ACTIVITY_RATE)]

        # Client PO (client_id set, vendor_id NULL) + its junction/detail rows.
        cpo = nid()
        po_by_project[info["id"]] = cpo
        make(proj, D.PurchaseOrder, id=cpo, po_number=f"PO-2026-{k + 1:04d}",
             project_id=info["id"], client_id=info["client_id"], vendor_id=None)
        proj.flush()
        make(proj, D.POCircle, id=nid(), purchase_order_id=cpo, circle_id=info["circle_id"])
        # Seed a po_type for every type_id so any WorkSiteActivity (which
        # rotates across type_ids[0..1]) can resolve its rate via the
        # (po_id, type_id, activity_id) chain. Without this, lookups fall
        # back to None and the Work Done UI shows 0 for those activities.
        _ACTIVITY_MULTIPLIERS = [1.00, 1.15, 0.85, 1.30, 0.95]
        for ti, tid in enumerate(type_ids):
            potype = make(proj, D.POType, id=nid(), purchase_order_id=cpo, type_id=tid)
            proj.flush()
            type_rate = round(rate * (1.0 + 0.05 * ti), 2)
            for ai, aid in enumerate(activity_ids):
                make(proj, D.POTypeActivity, id=nid(), po_type_id=potype.id,
                     activity_id=aid,
                     amount=round(type_rate * _ACTIVITY_MULTIPLIERS[ai % len(_ACTIVITY_MULTIPLIERS)], 2))
        for li_i, (name, qty, line_rate) in enumerate(CLIENT_LINE_ITEMS):
            make(proj, D.POLineItem, id=nid(), purchase_order_id=cpo,
                 zoho_line_item_id=f"DEMO-LI-{k + 1:02d}-C{li_i + 1}",
                 item_name=name, description=f"{name} — {info['circle_code']} circle",
                 quantity=qty, rate=line_rate, amount=round(qty * line_rate, 2),
                 is_active=1)
        make(proj, D.POApproval, id=nid(), po_id=cpo, step="L1", approver_id=admin)
        n_client += 1

        # Vendor PO child — vendor chosen by region (see PROJECT_VENDOR_IDX above).
        vidx = PROJECT_VENDOR_IDX[k]
        vpo = nid()
        make(proj, D.PurchaseOrder, id=vpo, po_number=f"VPO-2026-{k + 1:04d}",
             project_id=info["id"], client_id=None,
             vendor_id=vendor_ids[vidx], parent_client_po_id=cpo)
        proj.flush()
        for li_i, (name, qty, line_rate) in enumerate(VENDOR_LINE_ITEMS):
            make(proj, D.POLineItem, id=nid(), purchase_order_id=vpo,
                 zoho_line_item_id=f"DEMO-LI-{k + 1:02d}-V{li_i + 1}",
                 item_name=name, description=f"{name} — supplied to {info['circle_code']}",
                 quantity=qty, rate=line_rate, amount=round(qty * line_rate, 2),
                 is_active=1)
        n_vendor += 1
    proj.commit()
    print(f"  client_POs={n_client} vendor_POs={n_vendor} "
          "(+ po_circles, po_types, po_type_activities, po_line_items, po_approvals)")
    return po_by_project


# Master-data names — declared here so loaders preserve the same ordering as
# seed_projects(), which downstream modules rely on for deterministic indexing.
_TYPE_NAMES = ["Civil Construction", "Power & Electrical", "RF Survey",
               "Equipment Installation"]
_ACTIVITY_NAMES = ["Trenching", "Fiber Splicing", "OTDR Testing",
                   "Cell Commissioning", "Preventive Maintenance"]


def load_projects():
    """Re-derive (project_info, type_ids, activity_ids, po_by_project) from DB.

    Used by selective reseeding (--only) so attendance/reimbursement can run
    against an already-seeded Projects DB without rebuilding it.
    """
    from sqlalchemy import select

    circle_by_code = {
        r.code: r.id for r in proj.execute(select(D.Circle)).scalars()
    }
    project_info = []
    for name, client_idx, circle_idx, site_specs in PROJECTS:
        p = proj.execute(
            select(D.Project).where(D.Project.name == name)
        ).scalar_one()
        code = CIRCLES[circle_idx][0]
        site_rows = proj.execute(
            select(D.Site)
            .join(D.ProjectSite, D.ProjectSite.site_id == D.Site.id)
            .where(D.ProjectSite.project_id == p.id)
            .order_by(D.Site.site_id)
        ).scalars().all()
        project_info.append({
            "id": p.id,
            "name": name,
            "client_id": p.client_id,
            "circle_id": circle_by_code[code],
            "circle_code": code,
            "primary_city": site_specs[0][1],
            "site_ids": [s.id for s in site_rows],
        })

    type_lookup = {
        r.name: r.id for r in proj.execute(
            select(D.Type).where(D.Type.name.in_(_TYPE_NAMES))
        ).scalars()
    }
    type_ids = [type_lookup[n] for n in _TYPE_NAMES]
    activity_lookup = {
        r.name: r.id for r in proj.execute(
            select(D.Activity).where(D.Activity.name.in_(_ACTIVITY_NAMES))
        ).scalars()
    }
    activity_ids = [activity_lookup[n] for n in _ACTIVITY_NAMES]

    # Client POs (vendor_id NULL) — 4 of them, one per PO'd project.
    po_by_project = {}
    for info in project_info[:4]:
        po = proj.execute(
            select(D.PurchaseOrder).where(
                D.PurchaseOrder.project_id == info["id"],
                D.PurchaseOrder.client_id.isnot(None),
                D.PurchaseOrder.vendor_id.is_(None),
            )
        ).scalars().first()
        if po is not None:
            po_by_project[info["id"]] = po.id

    return project_info, type_ids, activity_ids, po_by_project


# ─────────────────────────────────────────────────────────────────────────
# Inventory master + project assignments + IN/OUT movements
# ─────────────────────────────────────────────────────────────────────────
# (name, sku, category_code, unit, unit_cost, opening_stock)
#   category 1=Electrical 2=Civil 3=Mechanical 4=Safety 5=General
_INVENTORY_ITEMS = [
    ("12-strand SM Fiber Cable",        "FIB-12-SM",   1, "Meter",  4.85,    8500.0),
    ("Tower Anchor Bolt Set (M24)",      "ANC-M24-S",   2, "Set",    32.50,   420.0),
    ("Outdoor RRU 4T4R 3.5GHz",          "RRU-3500-4T", 3, "Nos",    4250.00, 24.0),
    ("Cable Management Tray 600mm",      "TRY-600",     2, "Meter",  18.40,   1800.0),
    ("Diesel Generator 25kVA",           "GEN-25KVA",   3, "Nos",    7850.00, 6.0),
    ("Climbing Harness + Lanyard",       "PPE-HRN-2",   4, "Set",    275.00,  35.0),
    ("OTDR Patch Cord 1m SC/APC",        "OTDR-PC-1M",  1, "Nos",    14.20,   240.0),
    ("PVC Conduit 50mm",                 "CON-50",      2, "Meter",  3.10,    3600.0),
]


def seed_inventory_and_budgets(name_to_empid, vendor_ids, project_info,
                                type_ids, activity_ids, po_by_project):
    """Seed inventory master + per-project budgets (with full child rows).

    Populates the Projects DB tables that drive the inventory dashboard
    (items, site assignments, movements) and the portfolio-health dashboard
    (project_budgets at ACTIVE status with non-zero snapshot revenue/cost
    figures and full child rows). Designed to run after seed_pos so the
    real PO ids and po_type_activity rates are available.
    """
    from sqlalchemy import select

    print("Projects DB: inventory master + project budgets ...")
    admin = name_to_empid["Admin User"][0]

    # ── 1) Inventory master + per-project assignment + IN movement ─────
    item_rows = []
    for i, (name, sku, cat, unit, unit_cost, opening) in enumerate(_INVENTORY_ITEMS):
        iid = nid()
        make(proj, D.InventoryItem, id=iid,
             zoho_item_id=f"DEMOITEM{i + 1:03d}",
             name=name, sku=sku, product_type="goods",
             item_type="inventory", track_inventory=1,
             category_code=cat, unit=unit,
             unit_cost=unit_cost, stock_on_hand=opening,
             available_stock=opening,
             stock_value_zoho=round(unit_cost * opening, 2),
             description=f"{name} — standard procurement item",
             is_active=1)
        item_rows.append((iid, name, unit_cost, opening))
    proj.flush()

    # Assign each item to 2 projects (the first 4 PO'd projects in rotation)
    # and log an opening IN movement on the project's primary site so the
    # inventory dashboard's "Last received" + "On hand" widgets show data.
    n_assign = n_move = 0
    for i, (iid, _name, unit_cost, opening) in enumerate(item_rows):
        for k in range(2):
            pidx = (i + k) % 4
            info = project_info[pidx]
            site_id = info["site_ids"][0]
            make(proj, D.InventoryItemSiteAssignment, id=nid(),
                 item_id=iid, project_id=info["id"], site_id=site_id,
                 min_stock_threshold=round(opening * 0.15, 2),
                 assigned_by=admin, is_active=1)
            n_assign += 1
            # IN movement: opening receipt (~60% of opening qty) + a
            # smaller OUT consumption two weeks later for ledger realism.
            in_qty = round(opening * 0.6, 2)
            out_qty = round(opening * 0.15, 2)
            make(proj, D.InventoryItemMovement, id=nid(),
                 item_id=iid, project_id=info["id"], site_id=site_id,
                 movement_type=1, quantity=in_qty,
                 movement_date=dt.date(2026, 5, 5 + i),
                 notes=f"Opening receipt — bill INV-{i + 1:04d}",
                 zoho_synced=1, created_by=admin)
            make(proj, D.InventoryItemMovement, id=nid(),
                 item_id=iid, project_id=info["id"], site_id=site_id,
                 movement_type=2, quantity=out_qty, employee_id=admin,
                 movement_date=dt.date(2026, 5, 18 + i),
                 notes=f"Site consumption — work-exit",
                 zoho_synced=0, created_by=admin)
            n_move += 2
    proj.commit()
    print(f"  inventory_items={len(item_rows)} assignments={n_assign} "
          f"movements={n_move}")

    # ── 2) Project budgets — one ACTIVE budget per PO'd project ────────
    # Keys to make the dashboard happy:
    #   * status=4 (BUDGET_STATUS_ACTIVE per dashboard constants)
    #   * non-zero snapshot fields (projected_revenue / cost / margin)
    #   * total_project_sites >0 so plan-vs-actual % math works
    #   * full child rows (team / sites / pos / activities / materials /
    #     vendors / misc / approvals) so detail screens render.
    PROJECT_VENDOR_IDX = [0, 3, 2, 1]
    # Per-role planned monthly cost (USD) — used here to set
    # projected_manpower_cost; encryption columns left NULL for the demo
    # (legacy rows are accepted by the recompute logic).
    ROLE_MONTHLY_COST = {
        "DELIVERY_HEAD":   18000.0,
        "CIRCLE_HEAD":     14000.0,
        "PROJECT_MANAGER": 11000.0,
        "TEAM_LEAD":        8500.0,
        "EMPLOYEE":         6500.0,
    }
    # Pick deterministic real employees for each role so the budget detail
    # team panel is fully resolved.
    roster = list(name_to_empid.items())
    # Skip admin; pick first non-admin for each role.
    pickable = [(n, eid) for n, (eid, _r) in roster if n != "Admin User"]
    # Resolve PO type/activity rows that seed_pos created so we can snapshot
    # their rates onto budget_po_activities.
    pta_by_po = {}
    rows = proj.execute(
        select(D.POType, D.POTypeActivity)
        .join(D.POTypeActivity, D.POTypeActivity.po_type_id == D.POType.id)
    ).all()
    for pt, pta in rows:
        pta_by_po.setdefault(pt.purchase_order_id, []).append(pta)

    n_bgt = n_team = n_site_target = n_bpo = n_bpa = 0
    n_bvend = n_bmat = n_bmisc = n_bapp = 0
    duration_months = 6
    submitted_ts = dt.datetime(2026, 5, 1, 10, 0)
    l1_ts = dt.datetime(2026, 5, 2, 14, 30)
    admin_ts = dt.datetime(2026, 5, 3, 17, 0)

    for k in range(4):
        info = project_info[k]
        client_po = po_by_project.get(info["id"])
        if client_po is None:
            continue
        pta_list = pta_by_po.get(client_po, [])
        if not pta_list:
            continue
        sites = max(len(info["site_ids"]), 2)
        # Per-site activity revenue from PO snapshot rates.
        per_site_subtotal = 0.0
        budget_id = nid()
        for pta in pta_list:
            qty = 5  # 5 units of each activity per site
            rate = float(pta.amount or 0)
            per_site_subtotal += qty * rate
        total_revenue = per_site_subtotal * sites

        # Cost composition (deterministic, realistic):
        team_roles = [
            ("DELIVERY_HEAD",   1),
            ("CIRCLE_HEAD",     1),
            ("PROJECT_MANAGER", 1),
            ("TEAM_LEAD",       2),
            ("EMPLOYEE",        3),
        ]
        # Pre-compute all costs (no inserts yet) so the header can be
        # written first with the correct snapshot — children FK to it.
        emp_iter = iter(pickable)
        team_plan = []                       # [(tm_id, role, eid, name)]
        manpower_cost = 0.0
        for role, head_count in team_roles:
            for _ in range(head_count):
                try:
                    nm, eid = next(emp_iter)
                except StopIteration:
                    nm, eid = ("Placeholder", None)
                team_plan.append((nid(), role, eid, nm))
                manpower_cost += ROLE_MONTHLY_COST[role] * duration_months

        v_rate = 4500.0 + k * 350.0
        v_sites = sites
        vendor_cost = v_rate * v_sites

        materials_plan = []                  # [(item_id, name, unit_cost, qty, total)]
        material_cost = 0.0
        for j in range(3):
            iid, iname, unit_cost, _open = item_rows[(k * 2 + j) % len(item_rows)]
            qty = 40 + j * 10
            line_total = round(unit_cost * qty, 2)
            materials_plan.append((iid, iname, unit_cost, qty, line_total))
            material_cost += line_total

        misc_lines = [
            ("Site mobilisation & demobilisation", 6500.0),
            ("Travel + lodging for circle staff",  4250.0),
            ("Permits / municipal fees",           3100.0),
        ]
        misc_cost = sum(a for _, a in misc_lines)

        total_cost = manpower_cost + vendor_cost + material_cost + misc_cost
        margin = total_revenue - total_cost
        margin_pct = (margin / total_revenue * 100) if total_revenue > 0 else 0

        # 1. Insert header first — children FK to project_budgets.id.
        make(proj, D.ProjectBudget, id=budget_id, budget_group_id=budget_id,
             version=1, name=f"Budget v1 — {info['name']}",
             project_id=info["id"], client_id=info["client_id"],
             circle_id=info["circle_id"], duration_months=duration_months,
             start_date=dt.date(2026, 5, 1), currency="USD",
             status=4,                                # 4 = ACTIVE per dashboard constants
             projected_revenue=round(total_revenue, 2),
             projected_manpower_cost=round(manpower_cost, 2),
             projected_vendor_cost=round(vendor_cost, 2),
             projected_material_cost=round(material_cost, 2),
             projected_misc_cost=round(misc_cost, 2),
             projected_total_cost=round(total_cost, 2),
             projected_margin=round(margin, 2),
             margin_percentage=round(margin_pct, 2),
             total_headcount=sum(c for _, c in team_roles),
             total_sites_per_month=2 * sum(c for _, c in team_roles),
             total_project_sites=sites,
             notes="Demo seed — execution baseline for portfolio dashboard",
             submitted_at=submitted_ts, submitted_by=admin,
             l1_approved_at=l1_ts, l1_approved_by=admin,
             approved_at=admin_ts, approved_by=admin,
             added_by=admin, is_active=1)
        proj.flush()
        n_bgt += 1

        # 2. Team members + per-member site targets.
        for tm_id, role, eid, nm in team_plan:
            make(proj, D.BudgetTeamMember, id=tm_id, budget_id=budget_id,
                 role_type=role, employee_id=eid,
                 name=(None if eid else nm),
                 utilisation_percentage=100,
                 added_by=admin, is_active=1)
            n_team += 1
        proj.flush()
        for tm_id, _role, eid, _nm in team_plan:
            make(proj, D.BudgetSiteTarget, id=nid(), budget_id=budget_id,
                 budget_team_member_id=tm_id, employee_id=eid,
                 sites_per_month=2, added_by=admin, is_active=1)
            n_site_target += 1

        # 3. Vendor scope.
        make(proj, D.BudgetVendor, id=nid(), budget_id=budget_id,
             vendor_type="Subcontractor",
             vendor_id=vendor_ids[PROJECT_VENDOR_IDX[k]],
             rate=v_rate, number_of_sites=v_sites, total_cost=vendor_cost,
             notes="Tower civil + cabling subcontract",
             added_by=admin, is_active=1)
        n_bvend += 1

        # 4. Materials.
        for iid, iname, unit_cost, qty, line_total in materials_plan:
            make(proj, D.BudgetMaterial, id=nid(), budget_id=budget_id,
                 material_id=iid,
                 item_name=iname, unit="Nos", quantity=qty,
                 unit_cost=unit_cost, total_cost=line_total,
                 vendor_id=vendor_ids[PROJECT_VENDOR_IDX[k]],
                 notes="Per-site procurement plan",
                 added_by=admin, is_active=1)
            n_bmat += 1

        # 5. Misc.
        for desc, amt in misc_lines:
            make(proj, D.BudgetMiscCost, id=nid(), budget_id=budget_id,
                 description=desc, amount=amt,
                 remarks="Recurring per-project overhead",
                 added_by=admin, is_active=1)
            n_bmisc += 1

        # 6. Budget PO + activity child rows (snapshot from po_type_activities).
        bpo_id = nid()
        make(proj, D.BudgetPO, id=bpo_id, budget_id=budget_id,
             purchase_order_id=client_po,
             per_site_subtotal=round(per_site_subtotal, 2),
             total_revenue=round(total_revenue, 2),
             added_by=admin, is_active=1)
        n_bpo += 1
        proj.flush()
        for pta in pta_list:
            qty = 5
            rate = float(pta.amount or 0)
            make(proj, D.BudgetPOActivity, id=nid(), budget_po_id=bpo_id,
                 po_activity_id=pta.id, quantity=qty,
                 rate_per_activity=rate,
                 per_site_total=round(qty * rate, 2),
                 added_by=admin, is_active=1)
            n_bpa += 1

        # 7. Approval audit trail — L1 + ADMIN approve.
        make(proj, D.BudgetApproval, id=nid(), budget_id=budget_id,
             level="OPS", action=1, approver_id=admin, approver_role="OPS",
             comments="L1 review: scope and rates verified.",
             acted_at=l1_ts)
        make(proj, D.BudgetApproval, id=nid(), budget_id=budget_id,
             level="ADMIN", action=1, approver_id=admin, approver_role="ADMIN",
             comments="Final approval — promoted to ACTIVE.",
             acted_at=admin_ts)
        n_bapp += 2
    proj.commit()
    print(f"  budgets={n_bgt} team_members={n_team} site_targets={n_site_target} "
          f"budget_pos={n_bpo} po_activities={n_bpa} vendors={n_bvend} "
          f"materials={n_bmat} misc={n_bmisc} approvals={n_bapp}")
