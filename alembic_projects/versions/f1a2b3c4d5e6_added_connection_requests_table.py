"""added connection_requests table

Revision ID: f1a2b3c4d5e6
Revises: e52dde529fff
Create Date: 2026-06-11 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f1a2b3c4d5e6'
down_revision = 'e52dde529fff'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'connection_requests',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('full_name', sa.String(length=120), nullable=False),
        sa.Column('company', sa.String(length=200), nullable=False),
        sa.Column('work_email', sa.String(length=255), nullable=False),
        sa.Column('country_code', sa.String(length=8), nullable=False),
        sa.Column('phone', sa.String(length=20), nullable=False),
        sa.Column('workforce_size', sa.String(length=20), nullable=False),
        sa.Column(
            'message',
            sa.Text(),
            nullable=True,
            comment="Optional 'What are you trying to fix?' free-text answer",
        ),
        sa.Column('is_active', sa.SmallInteger(), nullable=False, server_default=sa.text('1')),
        sa.Column(
            'created_at',
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_connection_requests_work_email',
        'connection_requests',
        ['work_email'],
        unique=False,
    )
    op.create_index(
        'ix_connection_requests_created_at',
        'connection_requests',
        ['created_at'],
        unique=False,
    )


def downgrade():
    op.drop_index('ix_connection_requests_created_at', table_name='connection_requests')
    op.drop_index('ix_connection_requests_work_email', table_name='connection_requests')
    op.drop_table('connection_requests')
