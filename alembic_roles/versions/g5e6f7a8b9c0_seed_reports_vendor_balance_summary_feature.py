"""seed reports.finance.vendor_balance_summary feature + grants

Adds a child feature under the existing top-level ``reports`` feature
for the Vendor Balance Summary report (route
``GET /reports/finance/vendor-balance-summary``). Grants View access
to admin and Finance.

Naming follows the dotted lower_snake convention used by the dashboard
seeds (``dashboard.kpi.*``, ``dashboard.pending_approvals.*``).

Revision ID: g5e6f7a8b9c0
Revises: f4d5e6a7b8c9
Create Date: 2026-06-03
"""
import random

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "g5e6f7a8b9c0"
down_revision = "f4d5e6a7b8c9"
branch_labels = None
depends_on = None


_REPORTS_ROOT_CODE = "reports"
_FEATURE_CODE = "reports.finance.vendor_balance_summary"
_FEATURE_NAME = "Reports - Vendor Balance Summary"
_ACCESS_LEVEL = "View"
_ROLES = ["admin", "Finance"]


def _gen_id() -> int:
    return random.randint(10**11, 10**12 - 1)


def upgrade():
    bind = op.get_bind()

    reports_root_id = bind.execute(
        sa.text(
            "SELECT id FROM features WHERE feature_code = :code AND is_active = 1"
        ),
        {"code": _REPORTS_ROOT_CODE},
    ).scalar()
    if reports_root_id is None:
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
        {"id": reports_root_id},
    ).scalar()
    if created_by is None:
        return

    # --- 1. Insert the feature row if missing. ----------------------
    feature_id = bind.execute(
        sa.text("SELECT id FROM features WHERE feature_code = :code"),
        {"code": _FEATURE_CODE},
    ).scalar()
    if feature_id is None:
        feature_id = _gen_id()
        bind.execute(
            sa.text(
                "INSERT INTO features "
                "(id, feature_code, feature_name, parent_feature_id, "
                " is_active, created_by) "
                "VALUES (:id, :code, :name, :parent, 1, :cb)"
            ),
            {
                "id": feature_id,
                "code": _FEATURE_CODE,
                "name": _FEATURE_NAME,
                "parent": reports_root_id,
                "cb": created_by,
            },
        )
    else:
        bind.execute(
            sa.text(
                "UPDATE features SET parent_feature_id = :parent "
                "WHERE id = :id AND parent_feature_id IS DISTINCT FROM :parent"
            ),
            {"parent": reports_root_id, "id": feature_id},
        )

    # --- 2. Grant View to admin + Finance. --------------------------
    for role_name in _ROLES:
        role_id = bind.execute(
            sa.text(
                "SELECT id FROM roles "
                "WHERE LOWER(role_name) = LOWER(:n) AND is_active = 1"
            ),
            {"n": role_name},
        ).scalar()
        if role_id is None:
            continue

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

    feature_id = bind.execute(
        sa.text("SELECT id FROM features WHERE feature_code = :code"),
        {"code": _FEATURE_CODE},
    ).scalar()
    if feature_id is None:
        return

    bind.execute(
        sa.text("DELETE FROM role_permissions WHERE feature_id = :id"),
        {"id": feature_id},
    )
    bind.execute(
        sa.text("DELETE FROM features WHERE id = :id"),
        {"id": feature_id},
    )
