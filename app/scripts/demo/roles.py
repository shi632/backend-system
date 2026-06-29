"""Seed the Roles DB: copy reference tables + wire admin permissions/assignments."""

from sqlalchemy import text

from app.models import model as D

from ._common import make, nid, roles


def seed_roles(name_to_empid):
    print("Roles DB: copy roles/features/access verbatim, wire permissions ...")
    admin_empid = name_to_empid["Admin User"][0]

    # 1) Copy reference tables verbatim from public -> demo (same ids, same DB),
    #    so demo.roles / demo.features / demo.access_levels match dev exactly.
    roles.execute(text("INSERT INTO demo.access_levels SELECT * FROM public.access_levels"))
    roles.execute(text("INSERT INTO demo.features SELECT * FROM public.features"))
    roles.execute(text("INSERT INTO demo.roles SELECT * FROM public.roles"))
    roles.commit()

    role_id = {r[1]: r[0] for r in roles.execute(text("select id, role_name from roles"))}
    access_ids = [r[0] for r in roles.execute(text("select id from access_levels"))]
    feature_ids = [r[0] for r in roles.execute(text("select id from features"))]
    print(f"  copied roles={len(role_id)} features={len(feature_ids)} access_levels={len(access_ids)}")

    # 2) Admin role -> every access level on every feature. has_permission()
    #    matches the exact access_id the endpoint asks for ("View", "Create",
    #    "Edit", ...), so granting only "Full Access" would 403 every call.
    for fid in feature_ids:
        for aid in access_ids:
            make(roles, D.RolePermission, id=nid(), role_id=role_id["admin"],
                 feature_id=fid, access_id=aid, assigned_by=admin_empid)
    roles.commit()
    print(f"  admin granted {len(feature_ids) * len(access_ids)} permissions "
          f"({len(feature_ids)} features x {len(access_ids)} access levels)")

    # 3) Assign roles: admin -> admin, everyone else -> Employee.
    for name, (eid, role) in name_to_empid.items():
        make(roles, D.EmployeeRole, id=nid(), employee_id=eid,
             role_id=role_id[role], assigned_by=admin_empid)
    roles.commit()
    counts = {}
    for _, role in name_to_empid.values():
        counts[role] = counts.get(role, 0) + 1
    print(f"  role assignments: {counts}")
