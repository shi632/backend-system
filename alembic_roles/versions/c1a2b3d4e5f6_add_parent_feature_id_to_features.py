"""add parent_feature_id to features

Adds a nullable self-referencing FK on the ``features`` table so that
features can be organised as a tree (e.g. dashboard KPIs as children
of the ``Dashboard`` feature, pending-approvals queues as children of
``Dashboard.PendingApprovals``). Existing rows stay at the root
(``parent_feature_id IS NULL``), so this migration is backwards
compatible — every existing ``require_permission`` call keeps working
without change.

Revision ID: c1a2b3d4e5f6
Revises: 4230c178c742
Create Date: 2026-06-02
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "c1a2b3d4e5f6"
down_revision = "4230c178c742"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "features",
        sa.Column(
            "parent_feature_id",
            sa.BigInteger(),
            nullable=True,
            comment=(
                "Self-FK. NULL = top-level feature; otherwise points to the "
                "parent Feature row (e.g. a dashboard KPI references the "
                "Dashboard feature)."
            ),
        ),
    )
    op.create_foreign_key(
        "fk_features_parent_feature_id_features",
        source_table="features",
        referent_table="features",
        local_cols=["parent_feature_id"],
        remote_cols=["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_features_parent_feature_id",
        "features",
        ["parent_feature_id"],
        unique=False,
    )


def downgrade():
    op.drop_index("ix_features_parent_feature_id", table_name="features")
    op.drop_constraint(
        "fk_features_parent_feature_id_features",
        "features",
        type_="foreignkey",
    )
    op.drop_column("features", "parent_feature_id")
