"""Added po coloumns for vendor in po table

Revision ID: b79d1400929d
Revises: 266ad4381896
Create Date: 2026-06-03 16:44:55.398522

Adds vendor-side PO support so the same `purchase_orders` table holds
BOTH client POs (from Zoho Sales Orders) and vendor POs (from Zoho
Purchase Orders). Discriminator: presence of `vendor_id` /
`zoho_purchaseorder_id`. CHECK constraint enforces exactly one.

Existing po_zoho_sync_logs rows (from yesterday's SO syncs) are
backfilled to po_kind=1 (client) via server_default during the column
add, then the default is dropped.
"""
from alembic import op
import sqlalchemy as sa


revision = 'b79d1400929d'
down_revision = '266ad4381896'
branch_labels = None
depends_on = None


def upgrade():
    # po_zoho_sync_logs: po_kind added with server_default='1' so existing
    # rows (created by yesterday's SO sync) get backfilled to client (1).
    # Drop the default immediately after so new rows must specify explicitly.
    op.add_column(
        'po_zoho_sync_logs',
        sa.Column(
            'po_kind',
            sa.SmallInteger(),
            nullable=False,
            server_default='1',
            comment='1=client/SO sync, 2=vendor/PO sync',
        ),
    )
    op.alter_column('po_zoho_sync_logs', 'po_kind', server_default=None)
    op.create_index(
        'ix_po_zoho_sync_logs_po_kind',
        'po_zoho_sync_logs',
        ['po_kind'],
        unique=False,
    )

    # purchase_orders: client_id becomes nullable (vendor POs leave it NULL).
    op.alter_column(
        'purchase_orders',
        'client_id',
        existing_type=sa.BIGINT(),
        nullable=True,
    )

    # purchase_orders: vendor_id (cross-DB ref to vendors.id, no FK).
    op.add_column(
        'purchase_orders',
        sa.Column(
            'vendor_id',
            sa.BigInteger(),
            nullable=True,
            comment=(
                'References vendors.id in employees DB (cross-DB, no FK). '
                'Set when this row is a vendor PO synced from Zoho /purchaseorders.'
            ),
        ),
    )
    op.create_index(
        'ix_purchase_orders_vendor_id',
        'purchase_orders',
        ['vendor_id'],
        unique=False,
    )

    # purchase_orders: zoho_purchaseorder_id (match key for vendor PO sync).
    op.add_column(
        'purchase_orders',
        sa.Column(
            'zoho_purchaseorder_id',
            sa.String(),
            nullable=True,
            comment='Zoho Books purchaseorder_id once linked via vendor PO sync. NULL = not synced from Zoho PO.',
        ),
    )
    op.create_index(
        'ix_purchase_orders_zoho_purchaseorder_id',
        'purchase_orders',
        ['zoho_purchaseorder_id'],
        unique=False,
    )

    # purchase_orders: exclusive-or check — every row is either a client PO
    # or a vendor PO, never both, never neither.
    op.create_check_constraint(
        'ck_purchase_orders_kind_exclusive',
        'purchase_orders',
        '(client_id IS NULL) <> (vendor_id IS NULL)',
    )


def downgrade():
    op.drop_constraint(
        'ck_purchase_orders_kind_exclusive', 'purchase_orders', type_='check'
    )
    op.drop_index(
        'ix_purchase_orders_zoho_purchaseorder_id', table_name='purchase_orders'
    )
    op.drop_column('purchase_orders', 'zoho_purchaseorder_id')
    op.drop_index('ix_purchase_orders_vendor_id', table_name='purchase_orders')
    op.drop_column('purchase_orders', 'vendor_id')
    op.alter_column(
        'purchase_orders',
        'client_id',
        existing_type=sa.BIGINT(),
        nullable=False,
    )
    op.drop_index('ix_po_zoho_sync_logs_po_kind', table_name='po_zoho_sync_logs')
    op.drop_column('po_zoho_sync_logs', 'po_kind')
