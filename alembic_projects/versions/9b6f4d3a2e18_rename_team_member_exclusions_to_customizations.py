"""rename budget_team_member_exclusions -> budget_team_customizations

Revision ID: 9b6f4d3a2e18
Revises: 4f9c2d8b1e07
Create Date: 2025-01-01 00:00:00.000000

Renames the table along with its unique constraint and supporting index
so the names line up with the new resource naming
(`team customization`). No row data is touched; this is a pure rename.
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "9b6f4d3a2e18"
down_revision = "4f9c2d8b1e07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.rename_table(
        "budget_team_member_exclusions", "budget_team_customizations"
    )
    op.execute(
        "ALTER TABLE budget_team_customizations "
        "RENAME CONSTRAINT uq_budget_team_member_exclusions_budget_month_role "
        "TO uq_budget_team_customizations_budget_month_role"
    )
    op.execute(
        "ALTER INDEX ix_budget_team_member_exclusions_budget_id "
        "RENAME TO ix_budget_team_customizations_budget_id"
    )


def downgrade() -> None:
    op.execute(
        "ALTER INDEX ix_budget_team_customizations_budget_id "
        "RENAME TO ix_budget_team_member_exclusions_budget_id"
    )
    op.execute(
        "ALTER TABLE budget_team_customizations "
        "RENAME CONSTRAINT uq_budget_team_customizations_budget_month_role "
        "TO uq_budget_team_member_exclusions_budget_month_role"
    )
    op.rename_table(
        "budget_team_customizations", "budget_team_member_exclusions"
    )
