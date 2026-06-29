"""Clean the demo schema, keeping only the admin user + RBAC reference data.

Run ONLY against the demo environment:

    ENV=demo ./env/bin/python -m app.scripts.demo.clean
    ENV=demo ./env/bin/python -m app.scripts.demo.clean --yes   # skip confirm

What is preserved
-----------------
* ``demo.employees`` row whose email is the dev admin (admin@yopmail.com)
  and its dependent rows (employee_details / addresses / job_details /
  notification_tokens / employee_official_location) for that employee_id.
* ``demo.roles``, ``demo.features``, ``demo.access_levels`` — full content.
* ``demo.role_permissions`` rows whose ``role_id`` = admin role.
* ``demo.employee_roles`` rows whose ``employee_id`` = admin's employee_id.
* ``demo.global_ids`` rows backing any of the above (so the registry stays
  consistent for IDs still in use).

Everything else in every demo DB is wiped (TRUNCATE ... RESTART IDENTITY
CASCADE on the per-DB table sets).
"""

import argparse
import sys

import app.config  # loads .env (must be .env.demo) before anything else  # noqa: F401
from sqlalchemy import text

from app.database import sqlalchemy_models as M
from app.models import budget as Bgt  # noqa: F401  (register projects budget tables)
from app.models import model as D  # noqa: F401  (register all ORM tables)

DEV_ADMIN_EMAIL = "admin@yopmail.com"

# ── Safety guard: never run outside the demo schema ──────────────────────────
if M.DB_SCHEMA != "demo":
    sys.exit(
        f"REFUSING TO RUN: DB_SCHEMA={M.DB_SCHEMA!r}. Cleaning is demo-only. "
        "Run with ENV=demo."
    )


def _truncate_all(session, base, label):
    tables = list(base.metadata.sorted_tables)
    if not tables:
        print(f"  {label}: no tables registered, skipping")
        return
    names = ", ".join(f'demo."{t.name}"' for t in tables)
    session.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    session.commit()
    print(f"  {label}: truncated {len(tables)} tables")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true",
                    help="Skip the interactive confirmation prompt.")
    args = ap.parse_args()

    print(f"== Clean demo (DB_SCHEMA={M.DB_SCHEMA}) ==")
    print("This will wipe ALL demo data except:")
    print(f"  - admin user ({DEV_ADMIN_EMAIL}) in employees DB")
    print("  - admin's role assignment + role permissions in roles DB")
    print("  - roles / features / access_levels tables (kept as-is)")

    if not args.yes:
        ans = input("\nType 'CLEAN' to proceed: ").strip()
        if ans != "CLEAN":
            sys.exit("Aborted.")

    emp = M.EmployeesSessionLocal()
    roles = M.RolesSessionLocal()
    proj = M.ProjectsSessionLocal()
    sal = M.SalarySessionLocal()
    att = M.AttendanceSessionLocal()
    geo = M.GeoTrackingSessionLocal()
    reimb = M.ReimbursementSessionLocal()

    try:
        # 1) Resolve the admin's identifiers up front so we can target deletes.
        admin_row = emp.execute(
            text("SELECT id, employee_id FROM demo.employees WHERE email = :e"),
            {"e": DEV_ADMIN_EMAIL},
        ).first()
        if admin_row is None:
            sys.exit(
                f"Admin user {DEV_ADMIN_EMAIL!r} not found in demo.employees. "
                "Run `app.scripts.demo.seed` first (optionally with --wipe)."
            )
        admin_uuid, admin_emp_id = admin_row[0], admin_row[1]
        print(f"  admin: uuid={admin_uuid} employee_id={admin_emp_id}")

        admin_role_id = roles.execute(
            text("SELECT id FROM demo.roles WHERE role_name = 'admin'")
        ).scalar()
        if admin_role_id is None:
            sys.exit("'admin' role not found in demo.roles. Cannot proceed safely.")
        print(f"  admin role_id: {admin_role_id}")

        # 2) Full-wipe DBs — nothing here is preserved.
        print("\nTruncating downstream DBs ...")
        _truncate_all(reimb, M.ReimbursementBase, "reimbursement")
        _truncate_all(geo, M.GeoTrackingBase, "geo_tracking")
        _truncate_all(att, M.AttendanceBase, "attendance")
        _truncate_all(sal, M.SalaryBase, "salary")
        _truncate_all(proj, M.ProjectsBase, "projects")

        # 3) Roles DB — keep reference tables intact; trim permissions + assignments.
        print("\nRoles DB: trim non-admin permissions and assignments ...")
        r_perm = roles.execute(
            text("DELETE FROM demo.role_permissions WHERE role_id <> :rid"),
            {"rid": admin_role_id},
        ).rowcount
        r_emp_roles = roles.execute(
            text("DELETE FROM demo.employee_roles WHERE employee_id <> :eid"),
            {"eid": admin_emp_id},
        ).rowcount
        roles.commit()
        print(f"  removed role_permissions={r_perm} employee_roles={r_emp_roles}")
        print("  kept: roles, features, access_levels (untouched)")

        # 4) Employees DB — wipe vendors + non-admin employees and their children.
        print("\nEmployees DB: wipe vendors + non-admin employees ...")
        # Vendor side has no admin row to preserve — truncate the whole subtree.
        emp.execute(text(
            "TRUNCATE demo.vendor_contact_persons, demo.vendor_addresses, "
            "demo.vendor_bank_accounts, demo.vendor_zoho_sync_logs, "
            "demo.vendors RESTART IDENTITY CASCADE"
        ))
        # Zoho integration creds are environment-bound demo state — drop them.
        emp.execute(text("TRUNCATE demo.zoho_credentials RESTART IDENTITY CASCADE"))

        # Child tables of employees: delete rows that don't belong to admin.
        # (FKs in the ORM don't declare ON DELETE CASCADE, so do this explicitly
        # before touching the parent row.)
        child_deletes = [
            "DELETE FROM demo.notification_tokens WHERE employee_id <> :eid",
            "DELETE FROM demo.job_details WHERE employee_id <> :eid OR "
            "(reporting_manager IS NOT NULL AND reporting_manager <> :eid)",
            "DELETE FROM demo.employee_official_location WHERE employee_id <> :eid",
            "DELETE FROM demo.addresses WHERE employee_id <> :eid",
            "DELETE FROM demo.employee_details WHERE employee_id <> :eid",
        ]
        totals = {}
        for sql in child_deletes:
            res = emp.execute(text(sql), {"eid": admin_emp_id})
            totals[sql.split()[2]] = res.rowcount
        # Now the parent row — anyone who is not the admin.
        emp_deleted = emp.execute(
            text("DELETE FROM demo.employees WHERE employee_id <> :eid"),
            {"eid": admin_emp_id},
        ).rowcount
        emp.commit()
        for tbl, n in totals.items():
            print(f"  removed {tbl}={n}")
        print(f"  removed employees={emp_deleted}")

        # 5) global_ids registry — keep only IDs still referenced.
        #    Surviving IDs: admin's employee_id + admin's role_permission ids +
        #    admin's employee_role ids (those rows kept above also hold ids).
        keep_ids = {admin_emp_id}
        for (rid,) in roles.execute(text("SELECT id FROM demo.role_permissions")):
            keep_ids.add(rid)
        for (rid,) in roles.execute(text("SELECT id FROM demo.employee_roles")):
            keep_ids.add(rid)
        gid_before = emp.execute(text("SELECT COUNT(*) FROM demo.global_ids")).scalar()
        # ANY (:ids) accepts a list parameter on psycopg2 without tuple binding pitfalls.
        gid_deleted = emp.execute(
            text("DELETE FROM demo.global_ids WHERE id <> ALL(:ids)"),
            {"ids": list(keep_ids)},
        ).rowcount
        emp.commit()
        print(f"\nglobal_ids: had {gid_before}, removed {gid_deleted}, "
              f"kept {len(keep_ids)}")

        print("\n== Done ==")
    finally:
        for s in (emp, roles, proj, sal, att, geo, reimb):
            s.close()


if __name__ == "__main__":
    main()
