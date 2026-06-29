"""Seed the Employees DB: auth users, employees, vendors.

The ROSTER below is the canonical source of truth for "the demo workforce":
who they are, what region they belong to (matches the projects DB circle
code), where they live, and which primary site they normally work at.
Downstream modules (attendance, geo_tracking, reimbursement) import ROSTER
so every check-in coordinate, location ping and travel claim is consistent
with the worker's home and assigned site.
"""

import datetime as dt

from app.models import model as D

from ._common import (
    DEMO_PASSWORD,
    DEV_ADMIN_EMAIL,
    auth_email_to_id,
    emp,
    ensure_auth_user,
    make,
    nid,
)

# Each entry: home metro + region code + primary work-site coordinates.
# Region codes mirror projects.CIRCLES ("NE", "SE", "MW", "SW", "WC", "PNW").
# Workers in PO'd regions (NE / MW / SE) have site coords *at* a PO'd project
# site so on-site check-ins and project assignments line up.
ROSTER = [
    # NE — New York / Boston metros
    {"first": "John",        "last": "Anderson",  "city": "New York",      "state": "NY", "zip": 10013, "area": "212",
     "circle": "NE", "home": (40.7128, -74.0060),  "site": (40.7580, -73.9855),
     "site_name": "Times Square Macro",          "site_city": "New York, NY"},
    {"first": "Sarah",       "last": "Williams",  "city": "Brooklyn",      "state": "NY", "zip": 11201, "area": "718",
     "circle": "NE", "home": (40.6782, -73.9442),  "site": (40.7074, -74.0113),
     "site_name": "Wall Street Small Cell",      "site_city": "New York, NY"},
    # WC — Los Angeles / San Diego / San Francisco
    {"first": "Michael",     "last": "Brown",     "city": "Los Angeles",   "state": "CA", "zip": 90015, "area": "213",
     "circle": "WC", "home": (34.0522, -118.2437), "site": (34.0407, -118.2468),
     "site_name": "DTLA Arts District",          "site_city": "Los Angeles, CA"},
    {"first": "Emily",       "last": "Johnson",   "city": "San Diego",     "state": "CA", "zip": 92101, "area": "619",
     "circle": "WC", "home": (32.7157, -117.1611), "site": (34.0094, -118.4973),
     "site_name": "Santa Monica Pier",           "site_city": "Santa Monica, CA"},
    # MW — Chicago metro
    {"first": "David",       "last": "Miller",    "city": "Chicago",       "state": "IL", "zip": 60601, "area": "312",
     "circle": "MW", "home": (41.8781, -87.6298),  "site": (41.8789, -87.6359),
     "site_name": "Willis Tower Rooftop",        "site_city": "Chicago, IL"},
    {"first": "Jennifer",    "last": "Davis",     "city": "Naperville",    "state": "IL", "zip": 60540, "area": "630",
     "circle": "MW", "home": (41.7508, -88.1535),  "site": (41.8918, -87.6243),
     "site_name": "Magnificent Mile Node",       "site_city": "Chicago, IL"},
    # SE — Atlanta / Miami
    {"first": "Robert",      "last": "Wilson",    "city": "Atlanta",       "state": "GA", "zip": 30303, "area": "404",
     "circle": "SE", "home": (33.7490, -84.3880),  "site": (33.7838, -84.3833),
     "site_name": "Midtown Plaza",               "site_city": "Atlanta, GA"},
    {"first": "Jessica",     "last": "Garcia",    "city": "Miami",         "state": "FL", "zip": 33131, "area": "305",
     "circle": "SE", "home": (25.7617, -80.1918),  "site": (33.8410, -84.3759),
     "site_name": "Buckhead North",              "site_city": "Atlanta, GA"},
    # SW — Dallas / Houston / Denver / Phoenix
    {"first": "William",     "last": "Martinez",  "city": "Dallas",        "state": "TX", "zip": 75201, "area": "214",
     "circle": "SW", "home": (32.7767, -96.7970),  "site": (32.7820, -96.8004),
     "site_name": "Downtown Dallas",             "site_city": "Dallas, TX"},
    {"first": "Ashley",      "last": "Taylor",    "city": "Houston",       "state": "TX", "zip": 77002, "area": "713",
     "circle": "SW", "home": (29.7604, -95.3698),  "site": (32.8050, -96.8030),
     "site_name": "Uptown Crossing",             "site_city": "Dallas, TX"},
    # PNW — Seattle / Portland
    {"first": "James",       "last": "Thomas",    "city": "Seattle",       "state": "WA", "zip": 98101, "area": "206",
     "circle": "PNW", "home": (47.6062, -122.3321),"site": (47.6101, -122.3344),
     "site_name": "Downtown Seattle",            "site_city": "Seattle, WA"},
    {"first": "Amanda",      "last": "Hernandez", "city": "Portland",      "state": "OR", "zip": 97204, "area": "503",
     "circle": "PNW", "home": (45.5152, -122.6784),"site": (47.6149, -122.2032),
     "site_name": "Bellevue Square",             "site_city": "Bellevue, WA"},
    # SW — continued
    {"first": "Christopher", "last": "Lopez",     "city": "Denver",        "state": "CO", "zip": 80202, "area": "303",
     "circle": "SW", "home": (39.7392, -104.9903), "site": (39.5807, -104.8769),
     "site_name": "Denver Tech Center",          "site_city": "Denver, CO"},
    {"first": "Lauren",      "last": "Walker",    "city": "Phoenix",       "state": "AZ", "zip": 85003, "area": "602",
     "circle": "SW", "home": (33.4484, -112.0740), "site": (33.4373, -112.0078),
     "site_name": "Phoenix Sky Harbor Edge",     "site_city": "Phoenix, AZ"},
    # NE — Boston
    {"first": "Daniel",      "last": "Hall",      "city": "Boston",        "state": "MA", "zip":  2108, "area": "617",
     "circle": "NE", "home": (42.3601, -71.0589),  "site": (42.3505, -71.0810),
     "site_name": "Back Bay Hub",                "site_city": "Boston, MA"},
    # WC — San Francisco (routinely travels to LA)
    {"first": "Olivia",      "last": "Young",     "city": "San Francisco", "state": "CA", "zip": 94103, "area": "415",
     "circle": "WC", "home": (37.7749, -122.4194), "site": (34.0407, -118.2468),
     "site_name": "DTLA Arts District",          "site_city": "Los Angeles, CA"},
]

# US tower-infrastructure / OSP vendors. Index used by projects.py to match
# each PO'd project with a vendor that operates in the same region.
#   0 Corning (NY)        → NE projects (NYC fiber)
#   1 CommScope (NC)      → SE projects (Atlanta)
#   2 Crown Castle (TX)   → SW + MW projects (Dallas, Chicago)
#   3 American Tower (MA) → NE projects (Boston) + fallback
VENDORS = [
    ("Corning Incorporated",        "1 Riverfront Plaza, Corning, NY 14831"),
    ("CommScope Holding Company",   "1100 CommScope Place SE, Hickory, NC 28602"),
    ("Crown Castle International",  "8020 Katy Freeway, Houston, TX 77024"),
    ("American Tower Corporation",  "116 Huntington Ave, Boston, MA 02116"),
]


def _phone(area_code, idx):
    """Format a plausible US phone: +1 (AAA) PPP-NNNN, deterministic per index."""
    prefix = 200 + (idx * 17) % 700
    line = 1000 + (idx * 313) % 9000
    return f"+1 ({area_code}) {prefix:03d}-{line:04d}"


_STREETS = ["Main", "Oak", "Maple", "Cedar", "Elm", "Pine", "Lake", "Hill"]


def seed_employees():
    """Create auth users + employees (+ details/addresses/official location) + vendors.

    Returns (name->(empid, role), vendor_ids).
    """
    print("Employees DB: Supabase auth users + employees + vendors ...")
    auth_cache = auth_email_to_id()
    name_to_empid = {}

    # Admin: reuse the dev admin's Supabase auth user (its existing password works).
    admin_uuid = ensure_auth_user(DEV_ADMIN_EMAIL, DEMO_PASSWORD, auth_cache)
    admin_empid = nid()
    make(emp, D.Employee, id=admin_uuid, employee_id=admin_empid, employee_code="EMP1000",
         email=DEV_ADMIN_EMAIL, first_name="Admin", last_name="User", short_name="Admin",
         phone="+1 (212) 555-0100", is_active=1)
    make(emp, D.EmployeeDetails, employee_id=admin_empid,
         marital_status="Married", alternate_phone="+1 (212) 555-0199")
    make(emp, D.EmployeeAddress, employee_id=admin_empid,
         res_no="350", res_name="Park Ave Tower", road_street="Park Avenue",
         locality_area="Midtown", city="New York", state="NY",
         pincode=10022, type="permanent")
    make(emp, D.EmployeeOfficialLocation, id=nid(), employee_id=admin_empid,
         latitude=40.7580, longitude=-73.9855, is_active=1)
    name_to_empid["Admin User"] = (admin_empid, "admin")
    emp.commit()
    print(f"  admin: {DEV_ADMIN_EMAIL} uuid={admin_uuid} (uses the dev admin password)")

    # Roster: each worker gets a real Supabase auth user, address, and an
    # official work location matching their primary site.
    for i, w in enumerate(ROSTER, start=1):
        email = f"{w['first'].lower()}.{w['last'].lower()}@yopmail.com"
        uid = ensure_auth_user(email, DEMO_PASSWORD, auth_cache)
        eid = nid()
        make(emp, D.Employee, id=uid, employee_id=eid, employee_code=f"EMP{1000 + i}",
             email=email, first_name=w["first"], last_name=w["last"],
             short_name=f"{w['first']} {w['last'][0]}.",
             phone=_phone(w["area"], i), is_active=1)
        make(emp, D.EmployeeDetails, employee_id=eid,
             marital_status=("Single" if i % 3 == 0 else "Married"),
             alternate_phone=_phone(w["area"], i + 100))
        make(emp, D.EmployeeAddress, employee_id=eid,
             res_no=str(100 + i * 7),
             res_name=f"{w['first']} Residence",
             road_street=f"{_STREETS[i % len(_STREETS)]} Street",
             locality_area=f"{w['city']} Downtown",
             city=w["city"], state=w["state"], pincode=w["zip"], type="permanent")
        make(emp, D.EmployeeOfficialLocation, id=nid(), employee_id=eid,
             latitude=w["site"][0], longitude=w["site"][1], is_active=1)
        name_to_empid[f"{w['first']} {w['last']}"] = (eid, "Employee")
    emp.commit()
    print(f"  employees: {len(name_to_empid)} (all have logins; non-admin password = {DEMO_PASSWORD})")

    # Vendors (needed for purchase-order relations).
    vendor_ids = []
    # Region metadata used to populate vendor sub-tables (addresses /
    # contacts / bank accounts) — keeps demo vendor detail screens fully
    # hydrated instead of showing empty sub-sections.
    VENDOR_META = [
        # (street, city, state, state_code, zip, area_code, primary_first, primary_last,
        #  email_handle, designation, bank_name, branch, account_no, ifsc)
        ("1 Riverfront Plaza", "Corning", "New York",      "NY", "14831", "607",
         "Wendell", "Weeks",   "wendell.weeks",   "Chairman & CEO",
         "JPMorgan Chase",     "Corning Main",  "1100023401",     "CHASUS33"),
        ("1100 CommScope Place SE", "Hickory", "North Carolina", "NC", "28602", "828",
         "Charles", "Treadway", "charles.treadway", "President & CEO",
         "Bank of America",    "Hickory Branch","1100023402",     "BOFAUS3N"),
        ("8020 Katy Freeway", "Houston", "Texas",          "TX", "77024", "713",
         "Steven", "Moskowitz", "steven.moskowitz", "President & CEO",
         "Wells Fargo",        "Katy Freeway",  "1100023403",     "WFBIUS6S"),
        ("116 Huntington Ave", "Boston", "Massachusetts",  "MA", "02116", "617",
         "Steven", "Vondran",  "steven.vondran",  "President & CEO",
         "Citibank",           "Huntington Ave","1100023404",     "CITIUS33"),
    ]
    for i, (vname, _addr) in enumerate(VENDORS):
        vid = nid()
        meta = VENDOR_META[i]
        (street, city, state, state_code, zipc, area, pf, pl, em, desig,
         bank, branch, acct, ifsc) = meta
        make(emp, D.Vendor, id=vid, zoho_contact_id=f"DEMOVEND{i + 1}",
             vendor_code=f"VEN{100 + i}", display_name=vname,
             company_name=vname, added_by=admin_empid)
        # Billing + shipping address (Zoho mirrors both; demo uses the
        # company HQ as billing and a regional warehouse as shipping).
        make(emp, D.VendorAddress, id=nid(), vendor_id=vid, address_type=1,
             attention=f"{pf} {pl}", address_line_1=street,
             address_line_2="Suite 100", city=city, state=state,
             state_code=state_code, country="USA", zip_code=zipc,
             phone=_phone(area, i + 1), is_active=1)
        make(emp, D.VendorAddress, id=nid(), vendor_id=vid, address_type=2,
             attention="Receiving Dock", address_line_1=f"Warehouse {i + 1}",
             address_line_2=f"Bay {i + 2}", city=city, state=state,
             state_code=state_code, country="USA", zip_code=zipc,
             phone=_phone(area, i + 50), is_active=1)
        # Two contacts per vendor — primary (CEO) + AP.
        make(emp, D.VendorContactPerson, id=nid(), vendor_id=vid,
             zoho_contact_person_id=f"DEMOCP{i + 1}A",
             salutation="Mr.", first_name=pf, last_name=pl,
             email=f"{em}@{vname.split()[0].lower()}.com",
             work_phone_code="+1", work_phone=_phone(area, i + 10),
             mobile_code="+1", mobile=_phone(area, i + 11),
             designation=desig, is_primary=1, is_active=1)
        make(emp, D.VendorContactPerson, id=nid(), vendor_id=vid,
             zoho_contact_person_id=f"DEMOCP{i + 1}B",
             salutation="Ms.", first_name="Linda", last_name="Hayes",
             email=f"ap.{i + 1}@{vname.split()[0].lower()}.com",
             work_phone_code="+1", work_phone=_phone(area, i + 20),
             mobile_code="+1", mobile=_phone(area, i + 21),
             designation="Accounts Receivable Manager",
             is_primary=0, is_active=1)
        # Two bank accounts per vendor — primary current + secondary savings.
        make(emp, D.VendorBankAccount, id=nid(), vendor_id=vid,
             beneficiary_name=vname, account_number=acct,
             ifsc_code=ifsc, bank_name=bank, branch=branch,
             account_type="Current", is_primary=1, is_active=1)
        make(emp, D.VendorBankAccount, id=nid(), vendor_id=vid,
             beneficiary_name=vname, account_number=acct[:-1] + "9",
             ifsc_code=ifsc, bank_name=bank, branch=f"{branch} (2)",
             account_type="Savings", is_primary=0, is_active=1)
        vendor_ids.append(vid)
    emp.commit()
    print(f"  vendors: {len(vendor_ids)} "
          "(+ vendor_addresses, vendor_contact_persons, vendor_bank_accounts)")
    return name_to_empid, vendor_ids


def load_employees():
    """Re-derive (name_to_empid, vendor_ids) from existing demo rows.

    Used by selective reseeding (--only): downstream modules need the same
    shape that seed_employees() returns, without re-creating the data.
    """
    from sqlalchemy import select

    name_to_empid = {}
    admin = emp.execute(
        select(D.Employee).where(D.Employee.email == DEV_ADMIN_EMAIL)
    ).scalar_one()
    name_to_empid["Admin User"] = (admin.employee_id, "admin")

    # Workers in ROSTER insertion order — LEAVE_PLAN / OUTSTATION_PLAN are
    # indexed by position, so order must match the original seed.
    for w in ROSTER:
        email = f"{w['first'].lower()}.{w['last'].lower()}@yopmail.com"
        row = emp.execute(
            select(D.Employee).where(D.Employee.email == email)
        ).scalar_one()
        name_to_empid[f"{w['first']} {w['last']}"] = (row.employee_id, "Employee")

    vendor_ids = [
        r.id for r in emp.execute(
            select(D.Vendor).order_by(D.Vendor.vendor_code)
        ).scalars()
    ]
    return name_to_empid, vendor_ids


def seed_employee_job_details(name_to_empid, project_info):
    """Seed the `job_details` table for admin + every roster worker.

    Must run AFTER seed_projects so circle ids exist. The
    /work/sites/{employee_id} endpoint inner-joins employees → job_details,
    so without this every drill-down returns 404 "Employee not found".
    """
    from sqlalchemy import select as _select
    import app.database.sqlalchemy_models as _M
    from app.models.model import Circle as _Circle
    prj = _M.ProjectsSessionLocal()
    try:
        circles_by_code = {
            c.code: c.id for c in prj.execute(_select(_Circle)).scalars()
        }
    finally:
        prj.close()

    DESIGNATIONS = ["Field Engineer", "Site Technician", "Senior Engineer",
                    "Crew Lead", "Project Coordinator"]
    DEPARTMENTS  = ["Field Ops", "Network Deployment", "Site Construction"]
    BRANCHES     = {"NE": "Northeast Hub", "SE": "Southeast Hub", "MW": "Midwest Hub",
                    "SW": "Southwest Hub", "WC": "West Coast Hub", "PNW": "Pacific NW Hub"}

    admin_empid, _ = name_to_empid["Admin User"]
    admin_circle = circles_by_code.get("NE") or next(iter(circles_by_code.values()))
    make(emp, D.EmployeeJobDetail, employee_id=admin_empid,
         designation="System Administrator",
         circle_id=admin_circle,
         branch="HQ", department="Administration", division="IT",
         reporting_manager=None,
         date_of_joining=dt.date(2024, 1, 1), is_active=1)

    n = 1
    for i, w in enumerate(ROSTER, start=1):
        name_key = f"{w['first']} {w['last']}"
        eid, _ = name_to_empid[name_key]
        cid = circles_by_code.get(w["circle"]) or admin_circle
        make(emp, D.EmployeeJobDetail, employee_id=eid,
             designation=DESIGNATIONS[i % len(DESIGNATIONS)],
             circle_id=cid,
             branch=BRANCHES.get(w["circle"], "Field Hub"),
             department=DEPARTMENTS[i % len(DEPARTMENTS)],
             division="Field Operations",
             reporting_manager=admin_empid,
             date_of_joining=dt.date(2024, 6, 1) + dt.timedelta(days=i * 7),
             is_active=1)
        n += 1
    emp.commit()
    print(f"  job_details: {n} rows (admin + {n - 1} workers, circle-mapped)")
