"""Add team_id to work_assignments for team-based task assignment

Revision ID: c1a2b3d4e5f6
Revises: b35a31eddb97
Create Date: 2026-06-04 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "c1a2b3d4e5f6"
down_revision = "b35a31eddb97"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "work_assignments",
        sa.Column(
            "team_id",
            sa.String(length=40),
            nullable=True,
            comment="Groups multiple work_assignments that were assigned together as a team; NULL for individual assignments. Format: TEAM-YYYYMMDDHHMMSS-XXXXXX",
        ),
    )
    op.create_index(
        "ix_work_assignments_team_id",
        "work_assignments",
        ["team_id"],
    )
    # Partial unique index: within a single team, an employee cannot be
    # assigned the same activity (work_id) twice.
    op.create_index(
        "uq_work_assignments_team_emp_work",
        "work_assignments",
        ["team_id", "employee_id", "work_id"],
        unique=True,
        postgresql_where=sa.text("team_id IS NOT NULL"),
    )


def downgrade():
    op.drop_index("uq_work_assignments_team_emp_work", table_name="work_assignments")
    op.drop_index("ix_work_assignments_team_id", table_name="work_assignments")
    op.drop_column("work_assignments", "team_id")
