"""Added login coloumn

Adds three columns used by the vendor product-login toggle:
  - is_enabled  : 0/1 flag controlling whether the vendor can log in
                  (server_default=0 so existing rows backfill cleanly)
  - auth_id     : Supabase Auth user UUID (set on first enable)
  - enabled_at  : timestamp of first enable (audit)

Revision ID: ea2b03ba317e
Revises: 197b515949e4
Create Date: 2026-05-11 16:49:17.807947

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'ea2b03ba317e'
down_revision = '197b515949e4'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'vendors',
        sa.Column(
            'is_enabled',
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text('0'),
            comment=(
                "0=login disabled (default), 1=login enabled. Toggled by ops via "
                "/vendor/toggle-login/{id}. Login gate must reject vendors with is_enabled=0."
            ),
        ),
    )
    op.add_column(
        'vendors',
        sa.Column(
            'auth_id',
            sa.String(),
            nullable=True,
            comment=(
                "Supabase Auth user UUID. NULL until the first time is_enabled is "
                "set to 1. Used to link a vendor row to the external Supabase user."
            ),
        ),
    )
    op.add_column(
        'vendors',
        sa.Column(
            'enabled_at',
            sa.TIMESTAMP(timezone=False),
            nullable=True,
            comment="Timestamp of the FIRST time is_enabled was flipped to 1 (audit).",
        ),
    )
    op.create_unique_constraint('uq_vendors_auth_id', 'vendors', ['auth_id'])


def downgrade():
    op.drop_constraint('uq_vendors_auth_id', 'vendors', type_='unique')
    op.drop_column('vendors', 'enabled_at')
    op.drop_column('vendors', 'auth_id')
    op.drop_column('vendors', 'is_enabled')
