"""Seed demo data into the `demo` schema.

Run ONLY against the demo environment:

    ENV=demo ./env/bin/python -m app.scripts.demo.seed                 # incremental seed
    ENV=demo ./env/bin/python -m app.scripts.demo.seed --wipe          # wipe all + full reseed
    ENV=demo ./env/bin/python -m app.scripts.demo.seed --only attendance        # wipe + reseed only attendance
    ENV=demo ./env/bin/python -m app.scripts.demo.seed --only attendance,salary # multiple modules

Selective reseeding (--only)
----------------------------
``--only`` truncates and re-seeds only the listed module(s). Dependent context
(roster, vendors, project_info, POs, etc.) is loaded from the un-wiped DBs via
``load_*`` helpers. Supported targets:

    employees, roles, projects, salary, attendance, geo, reimbursement

NOTE: employees/projects are foundational — reseeding them in isolation
re-generates IDs, which will desync the other DBs that still reference the
OLD IDs. Use ``--wipe`` (full reset) when changing those.

Login model (important)
-----------------------
Authentication is Supabase Auth (shared auth.users for the whole project), NOT
a table in our schema. The bridge is ``employees.id (UUID) == auth.users.id``.
Demo reuses the DEV Supabase project, so the dev admin's existing credentials
work on demo as long as a demo employee row carries the SAME UUID. We therefore
copy the dev admin's UUID + email into demo and grant it the admin role. Other
employees also get real auth users so they can log in (password DEMO_PASSWORD).

Module layout
-------------
* _common.py       — sessions, helpers (nid/make/auth), wipe(), DB_SCHEMA guard
* employees.py     — seed_employees(), load_employees()
* roles.py         — seed_roles()
* projects.py      — seed_projects(), seed_pos(), load_projects()
* attendance.py    — seed_attendance(), load_attendance_refs()
* salary.py        — seed_salary()
* geo_tracking.py  — seed_geo_tracking()
* reimbursement.py — seed_reimbursement()
* seed.py          — this file: argparse + orchestration only
"""

import argparse

# IMPORTANT: import _common first — it loads .env.demo via app.config before
# anything else reads os.getenv("DB_SCHEMA"), and it runs the safety guard.
from ._common import ALL_SESSIONS, wipe

from app.database import sqlalchemy_models as M
from app.models import budget as Bgt  # noqa: F401  (register projects budget tables)
from app.models import model as D  # noqa: F401  (register all ORM tables)

from .attendance import load_attendance_refs, seed_attendance
from .employees import load_employees, seed_employees, seed_employee_job_details
from .geo_tracking import seed_geo_tracking
from .projects import (
    load_projects,
    seed_inventory_and_budgets,
    seed_pos,
    seed_projects,
)
from .reimbursement import seed_reimbursement
from .roles import seed_roles
from .salary import seed_salary


MODULES = ("employees", "roles", "projects", "salary",
           "attendance", "geo", "reimbursement")


def _full_seed():
    roster, vendor_ids = seed_employees()
    seed_roles(roster)
    project_info, type_ids, activity_ids = seed_projects(roster)
    seed_employee_job_details(roster, project_info)
    po_by_project = seed_pos(roster, vendor_ids, project_info, type_ids, activity_ids)
    seed_inventory_and_budgets(roster, vendor_ids, project_info,
                                type_ids, activity_ids, po_by_project)
    ws_ids, vwa_ids, trip_ids = seed_attendance(
        roster, vendor_ids, project_info, po_by_project, type_ids, activity_ids)
    seed_salary(roster)
    seed_geo_tracking(roster)
    seed_reimbursement(roster, project_info, po_by_project,
                       ws_ids, vwa_ids, trip_ids, vendor_ids)


def _partial_seed(targets):
    """Wipe + reseed only the listed modules; load everything else from DB."""
    invalid = set(targets) - set(MODULES)
    if invalid:
        raise SystemExit(f"Unknown --only target(s): {sorted(invalid)}. "
                         f"Valid options: {list(MODULES)}")

    # Wipe ONLY the requested module DBs.
    wipe(only=targets)

    # Always need the roster — either freshly seeded or loaded.
    if "employees" in targets:
        roster, vendor_ids = seed_employees()
    else:
        roster, vendor_ids = load_employees()

    # Projects context: load (or reseed if requested).
    if "projects" in targets:
        project_info, type_ids, activity_ids = seed_projects(roster)
        po_by_project = seed_pos(roster, vendor_ids, project_info,
                                 type_ids, activity_ids)
        seed_inventory_and_budgets(roster, vendor_ids, project_info,
                                    type_ids, activity_ids, po_by_project)
    else:
        project_info, type_ids, activity_ids, po_by_project = load_projects()

    # job_details depends on both employees AND projects (circle_ids), so
    # reseed whenever either side is being reseeded.
    if "employees" in targets or "projects" in targets:
        seed_employee_job_details(roster, project_info)

    if "roles" in targets:
        seed_roles(roster)

    # Attendance produces ws/vwa/trip ids that reimbursement consumes.
    if "attendance" in targets:
        ws_ids, vwa_ids, trip_ids = seed_attendance(
            roster, vendor_ids, project_info, po_by_project,
            type_ids, activity_ids)
    elif "reimbursement" in targets:
        ws_ids, vwa_ids, trip_ids = load_attendance_refs()
    else:
        ws_ids = vwa_ids = trip_ids = None

    if "salary" in targets:
        seed_salary(roster)
    if "geo" in targets:
        seed_geo_tracking(roster)
    if "reimbursement" in targets:
        seed_reimbursement(roster, project_info, po_by_project,
                           ws_ids, vwa_ids, trip_ids, vendor_ids)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wipe", action="store_true",
                    help="Truncate every demo table before seeding (full reset).")
    ap.add_argument("--only", default=None,
                    help=("Comma-separated list of modules to wipe+reseed in "
                          f"isolation. Valid: {','.join(MODULES)}"))
    args = ap.parse_args()

    if args.wipe and args.only:
        raise SystemExit("--wipe and --only are mutually exclusive.")

    print(f"== Seeding demo (DB_SCHEMA={M.DB_SCHEMA}) ==")
    try:
        if args.only:
            targets = {t.strip() for t in args.only.split(",") if t.strip()}
            print(f"  --only mode: {sorted(targets)}")
            _partial_seed(targets)
        else:
            if args.wipe:
                wipe()
            _full_seed()
        print("== Done ==")
    finally:
        for s in ALL_SESSIONS:
            s.close()


if __name__ == "__main__":
    main()
