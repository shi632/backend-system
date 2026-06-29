"""budget_team_member_exclusions: rename excluded_count -> required_count

Repurposes the column from "how many heads to drop" to "required headcount
for this (month, role)". A value below the planned tier headcount excludes
heads (cost shrinks); a value above adds extras (cost grows). Storage type
also widens to ``Integer`` so values larger than 32k are representable.

Revision ID: 4f9c2d8b1e07
Revises: 7a3c1f2e9d05
Create Date: 2026-05-28
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "4f9c2d8b1e07"
down_revision = "7a3c1f2e9d05"
branch_labels = None
depends_on = None


TABLE = "budget_team_member_exclusions"


def upgrade():
    # Rename + widen + repurpose. Existing rows (if any) keep their numeric
    # value -- meaning shifts from "exclude N" to "require N", which
    # typically inverts the user's intent. Callers should re-create
    # overrides through the new API after deploy.
    op.alter_column(
        TABLE,
        "excluded_count",
        new_column_name="required_count",
        existing_type=sa.SmallInteger(),
        type_=sa.Integer(),
        existing_nullable=False,
        existing_server_default="1",
        server_default="0",
        comment=(
            "Required headcount for this role in this month. Can exceed "
            "the planned tier headcount (extra heads added to cost) or "
            "be less (heads removed from cost). 0 means the role is "
            "dropped for the month."
        ),
    )


def downgrade():
    op.alter_column(
        TABLE,
        "required_count",
        new_column_name="excluded_count",
        existing_type=sa.Integer(),
        type_=sa.SmallInteger(),
        existing_nullable=False,
        existing_server_default="0",
        server_default="1",
        comment="Number of role-tier members excluded for this month.",
    )
