"""Changed column for vendor types

Vendor types are now a fixed in-app enum (see app.crud.vendors.vendor_types.VENDOR_TYPES).
The vendor_types table is no longer used. Vendor.vendor_type_id stays as BigInt
but stores small int codes (1..5) directly — no FK constraint.

Revision ID: 197b515949e4
Revises: 4a5190841a13
Create Date: 2026-05-07 13:10:37.725877

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '197b515949e4'
down_revision = '4a5190841a13'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Drop the FK constraint from vendors.vendor_type_id → vendor_types.id.
    #    `IF EXISTS` because the constraint may have already been dropped manually.
    op.execute(
        "ALTER TABLE vendors "
        "DROP CONSTRAINT IF EXISTS vendors_vendor_type_id_fkey"
    )

    # 2. Clear orphan values from vendors.vendor_type_id. Old values are
    #    12-digit BigInts referencing now-deleted vendor_types rows. Admins
    #    re-assign types via POST /vendor/assign-type/{id} with the new
    #    int codes (1..5).
    op.execute("UPDATE vendors SET vendor_type_id = NULL")

    # 3. Update the column comment (column type stays BigInt).
    op.alter_column(
        'vendors', 'vendor_type_id',
        existing_type=sa.BigInteger(),
        comment=(
            'Fixed enum code from app.crud.vendors.vendor_types.VENDOR_TYPES — '
            '1=SERVICE, 2=TRANSPORTER, 3=MONTHLY_CAB, 4=PROCUREMENT, 5=TIME_ACTIVITY. '
            'Assigned via /vendor/assign-type/{id}; never touched by Zoho sync.'
        ),
        existing_comment='Vendor classification — assigned in our product, not from Zoho',
        existing_nullable=True,
    )

    # 4. Drop the vendor_types table + its indexes (IF EXISTS for safety —
    #    you may have already dropped some pieces manually).
    op.execute("DROP INDEX IF EXISTS ix_vendor_types_added_by")
    op.execute("DROP INDEX IF EXISTS ix_vendor_types_code")
    op.execute("DROP TABLE IF EXISTS vendor_types")


def downgrade():
    # Recreate vendor_types table
    op.create_table(
        'vendor_types',
        sa.Column('id', sa.BIGINT(), autoincrement=False, nullable=False),
        sa.Column('name', sa.VARCHAR(), autoincrement=False, nullable=False,
                  comment='Display name e.g. Service, Transporter, Monthly Cab'),
        sa.Column('code', sa.VARCHAR(), autoincrement=False, nullable=False,
                  comment='Machine code e.g. service, transporter, monthly_cab'),
        sa.Column('description', sa.VARCHAR(), autoincrement=False, nullable=True),
        sa.Column('is_active', sa.SMALLINT(), autoincrement=False, nullable=False),
        sa.Column('added_by', sa.BIGINT(), autoincrement=False, nullable=False,
                  comment='References employees.employee_id in employees DB'),
        sa.Column('created_at', postgresql.TIMESTAMP(), server_default=sa.text('now()'),
                  autoincrement=False, nullable=False),
        sa.Column('updated_at', postgresql.TIMESTAMP(), server_default=sa.text('now()'),
                  autoincrement=False, nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('vendor_types_pkey')),
    )
    op.create_index(op.f('ix_vendor_types_code'), 'vendor_types', ['code'], unique=False)
    op.create_index(op.f('ix_vendor_types_added_by'), 'vendor_types', ['added_by'], unique=False)

    # Revert column comment
    op.alter_column(
        'vendors', 'vendor_type_id',
        existing_type=sa.BigInteger(),
        comment='Vendor classification — assigned in our product, not from Zoho',
        existing_comment=(
            'Fixed enum code from app.crud.vendors.vendor_types.VENDOR_TYPES — '
            '1=SERVICE, 2=TRANSPORTER, 3=MONTHLY_CAB, 4=PROCUREMENT, 5=TIME_ACTIVITY. '
            'Assigned via /vendor/assign-type/{id}; never touched by Zoho sync.'
        ),
        existing_nullable=True,
    )

    # Recreate the FK
    op.create_foreign_key(
        op.f('vendors_vendor_type_id_fkey'),
        'vendors', 'vendor_types',
        ['vendor_type_id'], ['id'],
    )
