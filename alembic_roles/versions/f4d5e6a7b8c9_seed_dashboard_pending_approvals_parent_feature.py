"""seed dashboard pending-approvals parent feature + grants

Adds a single parent feature ``Dashboard - Pending Approvals``
(``feature_code = 'dashboard.pending_approvals'``) that gates the
``GET /dashboard/pending-approvals`` and
``/dashboard/pending-approvals/details`` routes. The 8 existing
per-queue child features (created in ``d2b3c4e5f6a7``) are re-parented
to this new row so the admin UI shows a proper two-level tree.

Grants the parent (View) to every role that already has any child
queue grant — i.e. admin, Finance, PM, ops, HR — so existing access
patterns continue to work unchanged.

Revision ID: f4d5e6a7b8c9
Revises: e3c4d5e6f7b8
Create Date: 2026-06-03
"""
import random

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "f4d5e6a7b8c9"
down_revision = "e3c4d5e6f7b8"
branch_labels = None
depends_on = None


_PARENT_CODE = "dashboard.pending_approvals"
_PARENT_NAME = "Dashboard - Pending Approvals"
_DASHBOARD_ROOT_CODE = "dashboard"
_ACCESS_LEVEL = "View"

# Children that should be re-parented under the new parent.
_CHILD_CODES = [
    "dashboard.pending_approvals.attendance",
    "dashboard.pending_approvals.reimbursement",
    "dashboard.pending_approvals.vendor",
    "dashboard.pending_approvals.work_done",
    "dashboard.pending_approvals.po",
    "dashboard.pending_approvals.vendor_bill",
    "dashboard.pending_approvals.transport_bill",
    "dashboard.pending_approvals.wcc",
]


def _gen_id() -> int:
    return random.randint(10**11, 10**12 - 1)


def upgrade():
    bind = op.get_bind()

    dashboard_root_id = bind.execute(
        sa.text(
            "SELECT id FROM features WHERE feature_code = :code AND is_active = 1"
        ),
        {"code": _DASHBOARD_ROOT_CODE},
    ).scalar()
    if dashboard_root_id is None:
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
        {"id": dashboard_root_id},
    ).scalar()
    if created_by is None:
        return

    # --- 1. Create the parent row if missing. -----------------------
    parent_id = bind.execute(
        sa.text("SELECT id FROM features WHERE feature_code = :code"),
        {"code": _PARENT_CODE},
    ).scalar()
    if parent_id is None:
        parent_id = _gen_id()
        bind.execute(
            sa.text(
                "INSERT INTO features "
                "(id, feature_code, feature_name, parent_feature_id, "
                " is_active, created_by) "
                "VALUES (:id, :code, :name, :parent, 1, :cb)"
            ),
            {
                "id": parent_id,
                "code": _PARENT_CODE,
                "name": _PARENT_NAME,
                "parent": dashboard_root_id,
                "cb": created_by,
            },
        )

    # --- 2. Re-parent the 8 children. -------------------------------
    bind.execute(
        sa.text(
            "UPDATE features SET parent_feature_id = :parent "
            "WHERE feature_code = ANY(:codes) "
            "  AND parent_feature_id IS DISTINCT FROM :parent"
        ),
        {"parent": parent_id, "codes": _CHILD_CODES},
    )

    # --- 3. Grant the parent to every role that has any child grant. -
    role_ids = [
        row[0]
        for row in bind.execute(
            sa.text(
                "SELECT DISTINCT rp.role_id "
                "FROM role_permissions rp "
                "JOIN features f ON f.id = rp.feature_id "
                "WHERE f.feature_code = ANY(:codes) AND rp.is_active = 1"
            ),
            {"codes": _CHILD_CODES},
        ).fetchall()
    ]

    for role_id in role_ids:
        already = bind.execute(
            sa.text(
                "SELECT 1 FROM role_permissions "
                "WHERE role_id = :r AND feature_id = :f AND access_id = :a "
                "  AND is_active = 1"
            ),
            {"r": role_id, "f": parent_id, "a": access_id},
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
                "f": parent_id,
                "a": access_id,
                "ab": created_by,
            },
        )


def downgrade():
    bind = op.get_bind()

    parent_id = bind.execute(
        sa.text("SELECT id FROM features WHERE feature_code = :code"),
        {"code": _PARENT_CODE},
    ).scalar()
    if parent_id is None:
        return

    dashboard_root_id = bind.execute(
        sa.text("SELECT id FROM features WHERE feature_code = :code"),
        {"code": _DASHBOARD_ROOT_CODE},
    ).scalar()

    # Re-parent children back to the dashboard root (or NULL if missing).
    bind.execute(
        sa.text(
            "UPDATE features SET parent_feature_id = :root "
            "WHERE feature_code = ANY(:codes)"
        ),
        {"root": dashboard_root_id, "codes": _CHILD_CODES},
    )

    bind.execute(
        sa.text("DELETE FROM role_permissions WHERE feature_id = :id"),
        {"id": parent_id},
    )
    bind.execute(
        sa.text("DELETE FROM features WHERE id = :id"),
        {"id": parent_id},
    )
