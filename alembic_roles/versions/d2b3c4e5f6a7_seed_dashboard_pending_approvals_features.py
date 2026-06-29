"""seed dashboard pending-approvals sub-features + grants

Adds 8 child features under the existing top-level ``dashboard``
feature, one per pending-approvals queue, plus View role-permission
rows for the queues' visible roles. This replaces the hard-coded
``_VISIBLE_ROLES`` dict in the pending-approvals service with a
DB-driven check.

All lookups are by name/code, so the migration is environment-
independent. The insert is idempotent: re-running it is a no-op
because we INSERT only when the row is missing.

Revision ID: d2b3c4e5f6a7
Revises: c1a2b3d4e5f6
Create Date: 2026-06-02
"""
import random

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "d2b3c4e5f6a7"
down_revision = "c1a2b3d4e5f6"
branch_labels = None
depends_on = None


# (feature_code, feature_name, [role_name, ...]) — visible roles per queue.
# Mirrors the ``_VISIBLE_ROLES`` dict that previously lived in
# ``app/crud/dashboard/pending_approvals/service.py``.
_SUBFEATURES = [
    ("dashboard.pending_approvals.attendance",
     "Dashboard - Pending Attendance Approvals",
     ["PM", "ops", "HR", "admin"]),
    ("dashboard.pending_approvals.reimbursement",
     "Dashboard - Pending Reimbursement Approvals",
     ["PM", "ops", "admin"]),
    ("dashboard.pending_approvals.vendor",
     "Dashboard - Pending Vendor Approvals",
     ["PM", "ops", "admin"]),
    ("dashboard.pending_approvals.work_done",
     "Dashboard - Pending Work Done Approvals",
     ["PM", "ops", "admin"]),
    ("dashboard.pending_approvals.po",
     "Dashboard - Pending Purchase Order Approvals",
     ["Finance", "admin"]),
    ("dashboard.pending_approvals.vendor_bill",
     "Dashboard - Pending Vendor Bill Approvals",
     ["Finance", "admin"]),
    ("dashboard.pending_approvals.transport_bill",
     "Dashboard - Pending Transport Bill Approvals",
     ["Finance", "admin"]),
    ("dashboard.pending_approvals.wcc",
     "Dashboard - Pending WCC Approvals",
     ["Finance", "admin"]),
]

_PARENT_CODE = "dashboard"
_ACCESS_LEVEL = "View"


def _gen_id() -> int:
    """Same shape as ``utils.id_generator.generate_random_digit_id`` (12-digit)."""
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
        # No dashboard root feature in this env — nothing to attach to.
        # Leave a no-op upgrade rather than crashing the migration chain.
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

    # Use the dashboard parent's created_by as the audit user for the
    # rows we insert (every NOT NULL audit column on features /
    # role_permissions needs a value).
    created_by = bind.execute(
        sa.text("SELECT created_by FROM features WHERE id = :id"),
        {"id": parent_id},
    ).scalar()
    if created_by is None:
        return

    for code, name, role_names in _SUBFEATURES:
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
            # Ensure parent linkage is set even if the row pre-existed.
            bind.execute(
                sa.text(
                    "UPDATE features SET parent_feature_id = :parent "
                    "WHERE id = :id AND parent_feature_id IS DISTINCT FROM :parent"
                ),
                {"parent": parent_id, "id": feature_id},
            )

        for role_name in role_names:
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
    codes = [code for code, _name, _roles in _SUBFEATURES]

    feature_ids = [
        row[0]
        for row in bind.execute(
            sa.text("SELECT id FROM features WHERE feature_code = ANY(:codes)"),
            {"codes": codes},
        ).fetchall()
    ]
    if feature_ids:
        bind.execute(
            sa.text(
                "DELETE FROM role_permissions WHERE feature_id = ANY(:ids)"
            ),
            {"ids": feature_ids},
        )
        bind.execute(
            sa.text("DELETE FROM features WHERE id = ANY(:ids)"),
            {"ids": feature_ids},
        )
