"""budget_team_member_exclusions: switch to role_type + excluded_count

Replaces the per-employee exclusion grain
``(budget_team_member_id, month_index)`` with a per-role grain
``(budget_id, month_index, role_type, excluded_count)``. The endpoint
now accepts ``{"role_type": "...", "count": N}`` per item.

The migration refuses to run when the table already has rows, because
the row-level meaning of ``budget_team_member_id`` cannot be
reconstructed into ``role_type + count`` without ambiguity. Operators
should clear the table (after exporting / re-creating exclusions through
the new API) before upgrading on environments with live data.

Revision ID: 7a3c1f2e9d05
Revises: 5e2a8b1c7f04
Create Date: 2026-05-28
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "7a3c1f2e9d05"
down_revision = "5e2a8b1c7f04"
branch_labels = None
depends_on = None


TABLE = "budget_team_member_exclusions"


def upgrade():
    bind = op.get_bind()
    row_count = bind.execute(
        sa.text(f"SELECT COUNT(*) FROM {TABLE}")  # noqa: S608 -- fixed name
    ).scalar() or 0
    if row_count:
        raise RuntimeError(
            f"Refusing to migrate '{TABLE}': {row_count} row(s) exist and "
            "the old per-employee exclusion grain cannot be safely mapped "
            "to the new (role_type, excluded_count) grain. Clear the "
            "table (or re-create exclusions through the new API) and "
            "re-run the migration."
        )

    # Drop old constraints / index / column.
    op.drop_constraint(
        "uq_budget_team_member_exclusions_member_month",
        TABLE,
        type_="unique",
    )
    op.drop_index(
        "ix_budget_team_member_exclusions_member_id",
        table_name=TABLE,
    )
    # FK is auto-named by Postgres; drop by reflection.
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("budget_team_member_id")

    # Add new columns.
    op.add_column(
        TABLE,
        sa.Column(
            "role_type",
            sa.String(),
            nullable=False,
            server_default="",
            comment="One of RoleType values (e.g. DELIVERY_HEAD, CIRCLE_HEAD).",
        ),
    )
    op.add_column(
        TABLE,
        sa.Column(
            "excluded_count",
            sa.SmallInteger(),
            nullable=False,
            server_default="1",
            comment="Number of role-tier members excluded for this month.",
        ),
    )
    # Drop the placeholder default after the (empty) backfill so future
    # inserts must specify a value.
    op.alter_column(TABLE, "role_type", server_default=None)

    op.create_unique_constraint(
        "uq_budget_team_member_exclusions_budget_month_role",
        TABLE,
        ["budget_id", "month_index", "role_type"],
    )


def downgrade():
    bind = op.get_bind()
    row_count = bind.execute(
        sa.text(f"SELECT COUNT(*) FROM {TABLE}")  # noqa: S608
    ).scalar() or 0
    if row_count:
        raise RuntimeError(
            f"Refusing to downgrade '{TABLE}': {row_count} row(s) exist "
            "with the new (role_type, excluded_count) grain. Clear the "
            "table before downgrading."
        )

    op.drop_constraint(
        "uq_budget_team_member_exclusions_budget_month_role",
        TABLE,
        type_="unique",
    )
    op.drop_column(TABLE, "excluded_count")
    op.drop_column(TABLE, "role_type")

    op.add_column(
        TABLE,
        sa.Column(
            "budget_team_member_id",
            sa.BigInteger(),
            nullable=False,
        ),
    )
    op.create_foreign_key(
        None,
        TABLE,
        "budget_team_members",
        ["budget_team_member_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_budget_team_member_exclusions_member_id",
        TABLE,
        ["budget_team_member_id"],
    )
    op.create_unique_constraint(
        "uq_budget_team_member_exclusions_member_month",
        TABLE,
        ["budget_team_member_id", "month_index"],
    )
