import os

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

# Employees DB connection string
EMPLOYEES_DB_HOST = os.getenv("EMPLOYEES_DB_HOST")
EMPLOYEES_DB_PORT = os.getenv("EMPLOYEES_DB_PORT", "6543")
EMPLOYEES_DB_USER = os.getenv("EMPLOYEES_DB_USER")
EMPLOYEES_DB_PASSWORD = os.getenv("EMPLOYEES_DB_PASSWORD")
EMPLOYEES_DB_NAME = os.getenv("EMPLOYEES_DB_NAME")

if all(
    [
        EMPLOYEES_DB_HOST,
        EMPLOYEES_DB_PORT,
        EMPLOYEES_DB_USER,
        EMPLOYEES_DB_PASSWORD,
        EMPLOYEES_DB_NAME,
    ]
):
    EMPLOYEES_DB_URL = f"postgresql://{EMPLOYEES_DB_USER}:{EMPLOYEES_DB_PASSWORD}@{EMPLOYEES_DB_HOST}:{EMPLOYEES_DB_PORT}/{EMPLOYEES_DB_NAME}"
else:
    EMPLOYEES_DB_URL = None

# Roles DB connection string
ROLES_DB_HOST = os.getenv("ROLES_DB_HOST")
ROLES_DB_PORT = os.getenv("ROLES_DB_PORT", "6543")
ROLES_DB_USER = os.getenv("ROLES_DB_USER")
ROLES_DB_PASSWORD = os.getenv("ROLES_DB_PASSWORD")
ROLES_DB_NAME = os.getenv("ROLES_DB_NAME")
if all([ROLES_DB_HOST, ROLES_DB_PORT, ROLES_DB_USER, ROLES_DB_PASSWORD, ROLES_DB_NAME]):
    ROLES_DB_URL = f"postgresql://{ROLES_DB_USER}:{ROLES_DB_PASSWORD}@{ROLES_DB_HOST}:{ROLES_DB_PORT}/{ROLES_DB_NAME}"
else:
    ROLES_DB_URL = None

# Projects DB connection string
PROJECTS_DB_HOST = os.getenv("PROJECTS_DB_HOST")
PROJECTS_DB_PORT = os.getenv("PROJECTS_DB_PORT", "6543")
PROJECTS_DB_USER = os.getenv("PROJECTS_DB_USER")
PROJECTS_DB_PASSWORD = os.getenv("PROJECTS_DB_PASSWORD")
PROJECTS_DB_NAME = os.getenv("PROJECTS_DB_NAME")
if all(
    [
        PROJECTS_DB_HOST,
        PROJECTS_DB_PORT,
        PROJECTS_DB_USER,
        PROJECTS_DB_PASSWORD,
        PROJECTS_DB_NAME,
    ]
):
    PROJECTS_DB_URL = f"postgresql://{PROJECTS_DB_USER}:{PROJECTS_DB_PASSWORD}@{PROJECTS_DB_HOST}:{PROJECTS_DB_PORT}/{PROJECTS_DB_NAME}"
else:
    PROJECTS_DB_URL = None


# Attendance DB connection string
ATTENDANCE_DB_HOST = os.getenv("ATTENDANCE_DB_HOST")
ATTENDANCE_DB_PORT = os.getenv("ATTENDANCE_DB_PORT", "6543")
ATTENDANCE_DB_USER = os.getenv("ATTENDANCE_DB_USER")
ATTENDANCE_DB_PASSWORD = os.getenv("ATTENDANCE_DB_PASSWORD")
ATTENDANCE_DB_NAME = os.getenv("ATTENDANCE_DB_NAME")
if all(
    [
        ATTENDANCE_DB_HOST,
        ATTENDANCE_DB_PORT,
        ATTENDANCE_DB_USER,
        ATTENDANCE_DB_PASSWORD,
        ATTENDANCE_DB_NAME,
    ]
):
    ATTENDANCE_DB_URL = f"postgresql://{ATTENDANCE_DB_USER}:{ATTENDANCE_DB_PASSWORD}@{ATTENDANCE_DB_HOST}:{ATTENDANCE_DB_PORT}/{ATTENDANCE_DB_NAME}"
else:
    ATTENDANCE_DB_URL = None

# Reimbursement DB connection string
REIMBURSEMENT_DB_HOST = os.getenv("REIMBURSEMENT_DB_HOST")
REIMBURSEMENT_DB_PORT = os.getenv("REIMBURSEMENT_DB_PORT", "6543")
REIMBURSEMENT_DB_USER = os.getenv("REIMBURSEMENT_DB_USER")
REIMBURSEMENT_DB_PASSWORD = os.getenv("REIMBURSEMENT_DB_PASSWORD")
REIMBURSEMENT_DB_NAME = os.getenv("REIMBURSEMENT_DB_NAME")
if all(
    [
        REIMBURSEMENT_DB_HOST,
        REIMBURSEMENT_DB_PORT,
        REIMBURSEMENT_DB_USER,
        REIMBURSEMENT_DB_PASSWORD,
        REIMBURSEMENT_DB_NAME,
    ]
):
    REIMBURSEMENT_DB_URL = f"postgresql://{REIMBURSEMENT_DB_USER}:{REIMBURSEMENT_DB_PASSWORD}@{REIMBURSEMENT_DB_HOST}:{REIMBURSEMENT_DB_PORT}/{REIMBURSEMENT_DB_NAME}"
else:
    REIMBURSEMENT_DB_URL = None

# Reimbursement DB connection string
GEO_TRACKING_DB_HOST = os.getenv("GEO_TRACKING_DB_HOST")
GEO_TRACKING_DB_PORT = os.getenv("GEO_TRACKING_DB_PORT", "6543")
GEO_TRACKING_DB_USER = os.getenv("GEO_TRACKING_DB_USER")
GEO_TRACKING_DB_PASSWORD = os.getenv("GEO_TRACKING_DB_PASSWORD")
GEO_TRACKING_DB_NAME = os.getenv("GEO_TRACKING_DB_NAME")
if all(
    [
        GEO_TRACKING_DB_HOST,
        GEO_TRACKING_DB_PORT,
        GEO_TRACKING_DB_USER,
        GEO_TRACKING_DB_PASSWORD,
        GEO_TRACKING_DB_NAME,
    ]
):
    GEO_TRACKING_DB_URL = f"postgresql://{GEO_TRACKING_DB_USER}:{GEO_TRACKING_DB_PASSWORD}@{GEO_TRACKING_DB_HOST}:{GEO_TRACKING_DB_PORT}/{GEO_TRACKING_DB_NAME}"
else:
    GEO_TRACKING_DB_URL = None

# Salary DB connection string
SALARY_DB_HOST = os.getenv("SALARY_DB_HOST")
SALARY_DB_PORT = os.getenv("SALARY_DB_PORT", "6543")
SALARY_DB_USER = os.getenv("SALARY_DB_USER")
SALARY_DB_PASSWORD = os.getenv("SALARY_DB_PASSWORD")
SALARY_DB_NAME = os.getenv("SALARY_DB_NAME")
if all(
    [
        SALARY_DB_HOST,
        SALARY_DB_PORT,
        SALARY_DB_USER,
        SALARY_DB_PASSWORD,
        SALARY_DB_NAME,
    ]
):
    SALARY_DB_URL = f"postgresql://{SALARY_DB_USER}:{SALARY_DB_PASSWORD}@{SALARY_DB_HOST}:{SALARY_DB_PORT}/{SALARY_DB_NAME}"
else:
    SALARY_DB_URL = None


# Standard pool size settings
POOL_SIZE = 10
MAX_OVERFLOW = 20


# ── Environment schema selection ──
# Which Postgres schema this process serves: "public" for prod/beta/dev,
# "demo" for the demo environment. The demo env reuses the SAME databases as
# dev — only the schema (a folder inside the database) differs. Controlled by
# the DB_SCHEMA env var loaded from the active .env file.
DB_SCHEMA = os.getenv("DB_SCHEMA", "public")

# search_path to pin each connection to. "public" gets the normal path;
# any other schema is searched first, with public/extensions as fallback for
# shared functions and extensions.
if DB_SCHEMA == "public":
    _SEARCH_PATH = "public, extensions"
else:
    _SEARCH_PATH = f"{DB_SCHEMA}, public, extensions"


def register_search_path(engine):
    """Pin every transaction on ``engine`` to the active DB_SCHEMA.

    The app talks to Supabase through the transaction pooler (port 6543),
    which shares one physical server connection across many clients on the
    same role and does NOT reset session state between them. A plain
    ``SET search_path`` would therefore leak into other connections/processes
    (e.g. the demo process could poison the dev process). So we issue
    ``SET LOCAL`` at the start of each transaction: it is transaction-scoped,
    overrides any value left behind by a previous client, and auto-resets on
    commit/rollback — leaving the pooled connection clean. Applied to every
    engine (including public) so each environment is explicit and immune to
    leaks from the others.
    """

    @event.listens_for(engine, "begin")
    def _set_search_path(conn):  # noqa: ANN001
        conn.exec_driver_sql(f"SET LOCAL search_path TO {_SEARCH_PATH}")

# Employees DB engine/session
if EMPLOYEES_DB_URL:
    employees_engine = create_engine(
        EMPLOYEES_DB_URL,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        # echo=True
    )
    register_search_path(employees_engine)
    EmployeesSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=employees_engine
    )
else:
    employees_engine = None
    EmployeesSessionLocal = None

# Roles DB engine/session
if ROLES_DB_URL:
    roles_engine = create_engine(
        ROLES_DB_URL,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
    )
    register_search_path(roles_engine)
    RolesSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=roles_engine
    )
else:
    roles_engine = None
    RolesSessionLocal = None

# Projects DB engine/session
if PROJECTS_DB_URL:
    projects_engine = create_engine(
        PROJECTS_DB_URL,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
    )
    register_search_path(projects_engine)
    ProjectsSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=projects_engine
    )
else:
    projects_engine = None
    ProjectsSessionLocal = None

if ATTENDANCE_DB_URL:
    attendance_engine = create_engine(
        ATTENDANCE_DB_URL,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
    )
    register_search_path(attendance_engine)
    AttendanceSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=attendance_engine
    )
else:
    attendance_engine = None
    AttendanceSessionLocal = None


if REIMBURSEMENT_DB_URL:
    reimbursement_engine = create_engine(
        REIMBURSEMENT_DB_URL,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
    )
    register_search_path(reimbursement_engine)
    ReimbursementSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=reimbursement_engine
    )
else:
    reimbursement_engine = None
    ReimbursementSessionLocal = None


if GEO_TRACKING_DB_URL:
    geo_tracking_engine = create_engine(
        GEO_TRACKING_DB_URL,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
    )
    register_search_path(geo_tracking_engine)
    GeoTrackingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=geo_tracking_engine
    )
else:
    geo_tracking_engine = None
    GeoTrackingSessionLocal = None


if SALARY_DB_URL:
    salary_engine = create_engine(
        SALARY_DB_URL,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
    )
    register_search_path(salary_engine)
    SalarySessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=salary_engine
    )
else:
    salary_engine = None
    SalarySessionLocal = None


EmployeesBase = declarative_base()  # Employees DB base
RolesBase = declarative_base()  # Roles DB base
ProjectsBase = declarative_base()  # Projects DB base
AttendanceBase = declarative_base()  # Attendance DB base
ReimbursementBase = declarative_base()  # Reimbursement DB base
GeoTrackingBase = declarative_base()  # Geo Tracking DB base
SalaryBase = declarative_base()  # Salary DB base


def get_employees_db():
    if EmployeesSessionLocal is None:
        raise RuntimeError("EMPLOYEES_DB_URL not set in environment.")
    db = EmployeesSessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_roles_db():
    if RolesSessionLocal is None:
        raise RuntimeError("ROLES_DB_URL not set in environment.")
    db = RolesSessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_projects_db():
    if ProjectsSessionLocal is None:
        raise RuntimeError("PROJECTS_DB_URL not set in environment.")
    db = ProjectsSessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_attendance_db():
    if AttendanceSessionLocal is None:
        raise RuntimeError("ATTENDANCE_DB_URL not set in environment.")
    db = AttendanceSessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_reimbursement_db():
    if ReimbursementSessionLocal is None:
        raise RuntimeError("REIMBURSEMENT_DB_URL not set in environment.")
    db = ReimbursementSessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_geo_tracking_db():
    if GeoTrackingSessionLocal is None:
        raise RuntimeError("GEO_TRACKING_DB_URL not set in environment.")
    db = GeoTrackingSessionLocal()
    try:
        yield db
    finally:
        db.close()

def get_salary_db():
    if SalarySessionLocal is None:
        raise RuntimeError("SALARY_DB_URL not set in environment.")
    db = SalarySessionLocal()
    try:
        yield db
    finally:
        db.close()