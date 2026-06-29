"""relax connection_requests required fields (only full_name + work_email)

Revision ID: d4e5f6a7b8c9
Revises: 41352aad28aa
Create Date: 2026-06-19 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd4e5f6a7b8c9'
down_revision = '41352aad28aa'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        'connection_requests', 'company',
        existing_type=sa.String(length=200),
        nullable=True,
    )
    op.alter_column(
        'connection_requests', 'country_code',
        existing_type=sa.String(length=8),
        nullable=True,
    )
    op.alter_column(
        'connection_requests', 'phone',
        existing_type=sa.String(length=20),
        nullable=True,
    )
    op.alter_column(
        'connection_requests', 'workforce_size',
        existing_type=sa.String(length=20),
        nullable=True,
    )


def downgrade():
    op.alter_column(
        'connection_requests', 'workforce_size',
        existing_type=sa.String(length=20),
        nullable=False,
    )
    op.alter_column(
        'connection_requests', 'phone',
        existing_type=sa.String(length=20),
        nullable=False,
    )
    op.alter_column(
        'connection_requests', 'country_code',
        existing_type=sa.String(length=8),
        nullable=False,
    )
    op.alter_column(
        'connection_requests', 'company',
        existing_type=sa.String(length=200),
        nullable=False,
    )
