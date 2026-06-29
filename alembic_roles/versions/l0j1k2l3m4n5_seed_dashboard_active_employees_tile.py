"""seed dashboard active-employees KPI tile + grants

Adds the ``dashboard.kpi.active_employees`` feature (display name
``Dashboard - Active Employees Tile``) under the existing top-level
``dashboard`` feature and grants View access to the default leadership
roles. Same idempotent pattern as ``e3c4d5e6f7b8`` (the original 13
KPI seed).

Gates the ``GET /dashboard/stats/active-employee`` endpoint.

Revision ID: l0j1k2l3m4n5
Revises: k9i0j1k2l3m4
Create Date: 2026-06-15
"""
import random

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "l0j1k2l3m4n5"
down_revision = "k9i0j1k2l3m4"
branch_labels = None
depends_on = None


_DEFAULT_ROLES = ["admin"]

# (feature_code, feature_name)
_KPIS = [
    ("dashboard.kpi.active_employees", "Dashboard - Active Employees Tile"),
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
