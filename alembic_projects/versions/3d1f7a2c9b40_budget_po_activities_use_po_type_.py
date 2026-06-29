"""budget_po_activities use po_type_activity fk

Replaces ``budget_po_activities.activity_id`` (FK -> activities.id) with
``po_activity_id`` (FK -> po_type_activities.id). The new column is the
natural key for a budget activity line: it encodes the chosen
(purchase_order, type bucket, activity, rate) row directly, so the same
``activity_id`` can legitimately appear under one PO in multiple type
buckets without ambiguity at rate-resolve time.

Also swaps the unique constraint and index accordingly.

Revision ID: 3d1f7a2c9b40
Revises: ed2d27682dc8
Create Date: 2026-05-28
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "3d1f7a2c9b40"
down_revision = "ed2d27682dc8"
branch_labels = None
depends_on = None


def upgrade():
    # The old `activity_id` column cannot be reliably backfilled to the
    # new `po_activity_id` (po_type_activities.id) when the same activity
    # exists under multiple type buckets of one PO -- that ambiguity is
    # exactly the bug this migration fixes. Refuse to run if any rows
    # exist so the operator can decide explicitly (truncate, manual map,
    # etc.) rather than losing data silently.
    bind = op.get_bind()
    existing = bind.execute(
        sa.text("SELECT COUNT(*) FROM budget_po_activities")
    ).scalar()
    if existing:
        raise RuntimeError(
            f"Refusing to migrate: `budget_po_activities` has {existing} "
            "row(s). The old `activity_id` natural key is ambiguous and "
            "cannot be auto-mapped to `po_activity_id` "
            "(po_type_activities.id). Truncate the table manually (and "
            "`budget_pos` if you also want to drop the parent rows) or "
            "write a data-fix migration before re-running."
        )

    # Drop the old unique constraint, index, FK, and column.
    op.drop_constraint(
        "uq_budget_po_activities_po_activity",
        "budget_po_activities",
        type_="unique",
    )
    op.drop_index(
        "ix_budget_po_activities_activity_id",
        table_name="budget_po_activities",
    )
    with op.batch_alter_table("budget_po_activities") as batch_op:
        batch_op.drop_constraint(
            "budget_po_activities_activity_id_fkey", type_="foreignkey"
        )
    op.drop_column("budget_po_activities", "activity_id")

    # Add the new column + FK -> po_type_activities.id.
    op.add_column(
        "budget_po_activities",
        sa.Column(
            "po_activity_id",
            sa.BigInteger(),
            nullable=False,
            comment="FK to po_type_activities.id -- the chosen (PO, type, activity) row",
        ),
    )
    op.create_foreign_key(
        "budget_po_activities_po_activity_id_fkey",
        "budget_po_activities",
        "po_type_activities",
        ["po_activity_id"],
        ["id"],
    )
    op.create_index(
        "ix_budget_po_activities_po_activity_id",
        "budget_po_activities",
        ["po_activity_id"],
    )
    op.create_unique_constraint(
        "uq_budget_po_activities_po_activity",
        "budget_po_activities",
        ["budget_po_id", "po_activity_id"],
    )


def downgrade():
    op.drop_constraint(
        "uq_budget_po_activities_po_activity",
        "budget_po_activities",
        type_="unique",
    )
    op.drop_index(
        "ix_budget_po_activities_po_activity_id",
        table_name="budget_po_activities",
    )
    with op.batch_alter_table("budget_po_activities") as batch_op:
        batch_op.drop_constraint(
            "budget_po_activities_po_activity_id_fkey", type_="foreignkey"
        )
    op.drop_column("budget_po_activities", "po_activity_id")

    op.add_column(
        "budget_po_activities",
        sa.Column("activity_id", sa.BigInteger(), nullable=False),
    )
    op.create_foreign_key(
        "budget_po_activities_activity_id_fkey",
        "budget_po_activities",
        "activities",
        ["activity_id"],
        ["id"],
    )
    op.create_index(
        "ix_budget_po_activities_activity_id",
        "budget_po_activities",
        ["activity_id"],
    )
    op.create_unique_constraint(
        "uq_budget_po_activities_po_activity",
        "budget_po_activities",
        ["budget_po_id", "activity_id"],
    )
