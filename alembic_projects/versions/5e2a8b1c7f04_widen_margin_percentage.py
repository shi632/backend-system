"""widen margin_percentage to numeric(10, 2)

The original ``project_budgets.margin_percentage`` column was
``Numeric(7, 2)`` (max abs value 99999.99). When ``total_cost`` greatly
exceeds ``revenue`` (e.g. very low revenue but already-saved manpower /
vendor / material costs) the computed percentage can be a large negative
number that overflows the column and causes a 500 on save. Widen to
``Numeric(10, 2)`` (max abs 99,999,999.99). The application also clamps
the computed value as defence-in-depth.

Revision ID: 5e2a8b1c7f04
Revises: 3d1f7a2c9b40
Create Date: 2026-05-28
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "5e2a8b1c7f04"
down_revision = "3d1f7a2c9b40"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "project_budgets",
        "margin_percentage",
        existing_type=sa.Numeric(7, 2),
        type_=sa.Numeric(10, 2),
        existing_nullable=False,
        existing_server_default="0",
    )


def downgrade():
    # Down-cast may fail if rows now hold values > 99999.99; the operator
    # should review the data before downgrading.
    op.alter_column(
        "project_budgets",
        "margin_percentage",
        existing_type=sa.Numeric(10, 2),
        type_=sa.Numeric(7, 2),
        existing_nullable=False,
        existing_server_default="0",
    )
