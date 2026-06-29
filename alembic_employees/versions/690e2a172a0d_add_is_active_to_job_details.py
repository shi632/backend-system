"""add is_active to job_details

Revision ID: 690e2a172a0d
Revises: 00aea35bb266
Create Date: 2026-04-29 18:03:22.388974

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '690e2a172a0d'
down_revision = '00aea35bb266'
branch_labels = None
depends_on = None


def upgrade():
    # Add is_active column.
    # server_default='1' guarantees every existing row in job_details
    # is backfilled with is_active = 1 atomically when the column is added
    # (Postgres applies the default to existing rows for NOT NULL columns).
    op.add_column(
        'job_details',
        sa.Column(
            'is_active',
            sa.SmallInteger(),
            server_default='1',
            nullable=False,
            comment='1=Active/Current, 0=Inactive/Historical',
        ),
    )

    # Belt-and-braces: explicitly set every existing row to 1 in case the
    # table contained rows added with the column in a prior, different state.
    op.execute("UPDATE job_details SET is_active = 1 WHERE is_active IS DISTINCT FROM 1")

    op.create_index(
        'ix_job_details_active',
        'job_details',
        ['employee_id', 'is_active'],
        unique=False,
        postgresql_where=sa.text('is_active = 1'),
    )
    op.create_index(
        'ix_job_details_is_active',
        'job_details',
        ['is_active'],
        unique=False,
    )


def downgrade():
    op.drop_index('ix_job_details_is_active', table_name='job_details')
    op.drop_index(
        'ix_job_details_active',
        table_name='job_details',
        postgresql_where=sa.text('is_active = 1'),
    )
    op.drop_column('job_details', 'is_active')
