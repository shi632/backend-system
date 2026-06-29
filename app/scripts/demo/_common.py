"""Shared setup for the demo seed modules.

Importing this module:
  * loads the demo .env (via ``app.config``)
  * enforces the ``DB_SCHEMA == "demo"`` safety guard (aborts otherwise)
  * opens one SQLAlchemy session per database
  * exposes the helpers used across all seed_* modules
"""

import datetime as dt
import sys
from decimal import Decimal

import app.config  # loads .env (must be .env.demo) before anything else  # noqa: F401
from app.database import sqlalchemy_models as M
from app.utils.utils import generate_random_digit_id

# ── Safety guard: never run outside the demo schema ──────────────────────────
if M.DB_SCHEMA != "demo":
    sys.exit(
        f"REFUSING TO RUN: DB_SCHEMA={M.DB_SCHEMA!r}. Seeding is demo-only. "
        "Run with ENV=demo."
    )

# ── Sessions (one per DB) shared across all seed_* modules ───────────────────
emp = M.EmployeesSessionLocal()
roles = M.RolesSessionLocal()
proj = M.ProjectsSessionLocal()
sal = M.SalarySessionLocal()
att = M.AttendanceSessionLocal()
geo = M.GeoTrackingSessionLocal()
reimb = M.ReimbursementSessionLocal()

ALL_SESSIONS = (emp, roles, proj, sal, att, geo, reimb)

# ── Constants ────────────────────────────────────────────────────────────────
DEV_ADMIN_EMAIL = "admin@yopmail.com"  # dev admin whose credentials we reuse
DEMO_PASSWORD = "Demo@12345"           # login password for the seeded (non-admin) users


# ── ID generation ────────────────────────────────────────────────────────────
def nid() -> int:
    """Generate the next unique 12-digit id from the shared global_ids registry."""
    return generate_random_digit_id(emp)


# ── Supabase Auth (shared with the dev project) ──────────────────────────────
def auth_email_to_id():
    """Map existing Supabase auth users: lower(email) -> uuid (paginated)."""
    from app.database.supabase_models import supabase_employees

    admin = supabase_employees.auth.admin
    out, page = {}, 1
    while True:
        users = admin.list_users(page=page, per_page=1000)
        if not users:
            break
        for u in users:
            if getattr(u, "email", None):
                out[u.email.lower()] = u.id
        if len(users) < 1000:
            break
        page += 1
    return out


def ensure_auth_user(email, password, cache):
    """Return the auth UUID for email; create the Supabase user if missing.

    Idempotent: reseeds reuse the existing user (so demo.employees keeps the
    same UUID and login keeps working). New employees created later in the UI
    go through the app's own register_supabase_user, same as production.
    """
    from app.database.supabase_models import supabase_employees

    key = email.lower()
    if key in cache:
        return cache[key]
    res = supabase_employees.auth.admin.create_user(
        {"email": email, "password": password, "email_confirm": True}
    )
    cache[key] = res.user.id
    return res.user.id


# ── Generic row factory ──────────────────────────────────────────────────────
def make(session, Model, **explicit):
    """Create + add a Model row; auto-fill any unset NOT-NULL column by type."""

    def _default(col):
        try:
            pt = col.type.python_type
        except (NotImplementedError, AttributeError):
            return "demo"
        return {
            str: f"demo-{col.name}", bool: True, int: 1, float: 0.0,
            Decimal: Decimal("0"), dt.date: dt.date.today(),
            dt.datetime: dt.datetime.utcnow(), bytes: b"",
        }.get(pt, "demo")

    vals = dict(explicit)
    for c in Model.__table__.columns:
        if c.name in vals or c.nullable:
            continue
        if c.default is not None or c.server_default is not None:
            continue
        if c.primary_key and c.autoincrement is True:
            continue
        vals[c.name] = _default(c)
    obj = Model(**vals)
    session.add(obj)
    return obj


# ── Schema-wide wipe (every table in every demo DB) ──────────────────────────
# (session, base, label) — label is the --only module name the DB belongs to.
_WIPE_TARGETS = [
    (emp,   M.EmployeesBase,     "employees"),
    (roles, M.RolesBase,         "roles"),
    (proj,  M.ProjectsBase,      "projects"),
    (sal,   M.SalaryBase,        "salary"),
    (att,   M.AttendanceBase,    "attendance"),
    (geo,   M.GeoTrackingBase,   "geo"),
    (reimb, M.ReimbursementBase, "reimbursement"),
]


def wipe(only=None):
    """TRUNCATE demo tables.

    only: optional iterable of module labels to wipe (e.g. {"attendance"}).
          When None (default), wipes everything.
    """
    from sqlalchemy import text

    targets = [t for t in _WIPE_TARGETS if only is None or t[2] in only]
    labels = ", ".join(t[2] for t in targets)
    print(f"Wiping demo data ({labels}) ...")
    for session, base, _label in targets:
        names = ", ".join(f'demo."{t.name}"' for t in base.metadata.sorted_tables)
        session.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        session.commit()
    print("  done.")
