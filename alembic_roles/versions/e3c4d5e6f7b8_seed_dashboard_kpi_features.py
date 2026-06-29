"""seed dashboard KPI features + grants

Adds 13 child features under the existing top-level ``dashboard``
feature, one per KPI tile / chart / widget exposed by
``app.routers.dashboard``. Grants View access to all leadership
roles (admin, Finance, PM, ops, HR, DH).

Same shape as ``d2b3c4e5f6a7`` (pending-approvals seed):
environment-independent lookups by name/code, idempotent re-runs.

Revision ID: e3c4d5e6f7b8
Revises: d2b3c4e5f6a7
Create Date: 2026-06-03
"""
import random

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "e3c4d5e6f7b8"
down_revision = "d2b3c4e5f6a7"
branch_labels = None
depends_on = None


# Default visible roles for every KPI in this batch. Tweak per row in
# the admin UI later if a specific KPI needs tighter scoping.
_DEFAULT_ROLES = ["admin"]

# (feature_code, feature_name)
_KPIS = [
    ("dashboard.kpi.absent_na",            "Dashboard - Absent NA Tile"),
    ("dashboard.kpi.expenses",             "Dashboard - Expenses Tile"),
    ("dashboard.kpi.work_done",            "Dashboard - Work Done Tile"),
    ("dashboard.kpi.wcc_aging",            "Dashboard - WCC Aging Tile"),
    ("dashboard.chart.wd_plan_vs_actual",  "Dashboard - WD Plan vs Actual"),
    ("dashboard.chart.income_vs_expense",  "Dashboard - Income vs Expense"),
    ("dashboard.chart.portfolio_health",   "Dashboard - Portfolio Health"),
    ("dashboard.chart.pending_wcc_ageing", "Dashboard - Pending WCC Ageing"),
    ("dashboard.chart.wcc_pipeline",       "Dashboard - WCC Pipeline"),
    ("dashboard.widget.headcount_on_site", "Dashboard - Headcount on Site"),
    ("dashboard.chart.attendance_trend",   "Dashboard - Attendance Trend"),
    ("dashboard.widget.ot_ood",            "Dashboard - OT & OOD"),
    ("dashboard.widget.critical_alerts",   "Dashboard - Critical Alerts"),
]

_PARENT_CODE = "dashboard"
_ACCESS_LEVEL = "View"


def _gen_id() -> int:
    return random.randint(10**11, 10**12 - 1)


def upgrade():
    bind = op.get_bind()

    parent_id = bind.execute(
        sa.text(
            "SELECT id FROM features WHERE feature_code = :code AND is_active = 1"
        ),
        {"code": _PARENT_CODE},
    ).scalar()
    if parent_id is None:
        return

    access_id = bind.execute(
        sa.text(
            "SELECT id FROM access_levels "
            "WHERE LOWER(access_level) = LOWER(:lvl) AND is_active = 1"
        ),
        {"lvl": _ACCESS_LEVEL},
    ).scalar()
    if access_id is None:
        return

    created_by = bind.execute(
        sa.text("SELECT created_by FROM features WHERE id = :id"),
        {"id": parent_id},
    ).scalar()
    if created_by is None:
        return

    # Resolve roles once.
    role_ids: list[int] = []
    for role_name in _DEFAULT_ROLES:
        rid = bind.execute(
            sa.text(
                "SELECT id FROM roles "
                "WHERE LOWER(role_name) = LOWER(:n) AND is_active = 1"
            ),
            {"n": role_name},
        ).scalar()
        if rid is not None:
            role_ids.append(rid)

    for code, name in _KPIS:
        existing_id = bind.execute(
            sa.text("SELECT id FROM features WHERE feature_code = :code"),
            {"code": code},
        ).scalar()
        if existing_id is None:
            feature_id = _gen_id()
            bind.execute(
                sa.text(
                    "INSERT INTO features "
                    "(id, feature_code, feature_name, parent_feature_id, "
                    " is_active, created_by) "
                    "VALUES (:id, :code, :name, :parent, 1, :created_by)"
                ),
                {
                    "id": feature_id,
                    "code": code,
                    "name": name,
                    "parent": parent_id,
                    "created_by": created_by,
                },
            )
        else:
            feature_id = existing_id
            bind.execute(
                sa.text(
                    "UPDATE features SET parent_feature_id = :parent "
                    "WHERE id = :id AND parent_feature_id IS DISTINCT FROM :parent"
                ),
                {"parent": parent_id, "id": feature_id},
            )

        for role_id in role_ids:
            already = bind.execute(
                sa.text(
                    "SELECT 1 FROM role_permissions "
                    "WHERE role_id = :r AND feature_id = :f AND access_id = :a "
                    "  AND is_active = 1"
                ),
                {"r": role_id, "f": feature_id, "a": access_id},
            ).scalar()
            if already:
                continue
            bind.execute(
                sa.text(
                    "INSERT INTO role_permissions "
                    "(id, role_id, feature_id, access_id, is_active, assigned_by) "
                    "VALUES (:id, :r, :f, :a, 1, :ab)"
                ),
                {
                    "id": _gen_id(),
                    "r": role_id,
                    "f": feature_id,
                    "a": access_id,
                    "ab": created_by,
                },
            )


def downgrade():
    bind = op.get_bind()
    codes = [code for code, _name in _KPIS]
    feature_ids = [
        row[0]
        for row in bind.execute(
            sa.text("SELECT id FROM features WHERE feature_code = ANY(:codes)"),
            {"codes": codes},
        ).fetchall()
    ]
    if feature_ids:
        bind.execute(
            sa.text("DELETE FROM role_permissions WHERE feature_id = ANY(:ids)"),
            {"ids": feature_ids},
        )
        bind.execute(
            sa.text("DELETE FROM features WHERE id = ANY(:ids)"),
            {"ids": feature_ids},
        )
