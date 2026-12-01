"""stock locations (Store, Godown), Godown stock, and stock transfers with Owner approval

Adds the Store and Godown locations. Everything already recorded is Store stock: products.stock_quantity stays the
Store's on-hand quantity, and every existing batch and ledger entry gets location_id = 1 (Store). The Godown starts
empty. Transfers move units between the two in steps (request -> Owner approval -> dispatch -> receipt), each recorded
once. Batch numbers become unique per product AND location, so a transferred batch keeps its number. No existing
value changes.

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-30 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0025'
down_revision: Union[str, Sequence[str], None] = '0024'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STATUSES = "('pending_approval', 'approved', 'rejected', 'in_transit', 'received', 'partially_received', 'cancelled')"


def upgrade() -> None:
    op.create_table(
        'stock_locations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=20), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code'),
    )
    op.execute("INSERT INTO stock_locations (id, code, name) VALUES (1, 'STORE', 'Store'), (2, 'GODOWN', 'Godown')")
    op.execute("SELECT setval(pg_get_serial_sequence('stock_locations', 'id'), 2)")

    op.create_table(
        'location_stock',
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('location_id', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('quantity >= 0', name='ck_location_stock_quantity'),
        sa.CheckConstraint('location_id <> 1', name='ck_location_stock_not_store'),
        sa.ForeignKeyConstraint(['location_id'], ['stock_locations.id']),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.PrimaryKeyConstraint('product_id', 'location_id'),
    )
    op.create_index(op.f('ix_location_stock_location_id'), 'location_stock', ['location_id'])

    op.create_table(
        'stock_transfers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('from_location_id', sa.Integer(), nullable=False),
        sa.Column('to_location_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('reason', sa.String(length=300), nullable=False),
        sa.Column('notes', sa.String(length=500), nullable=True),
        sa.Column('requested_by', sa.Integer(), nullable=False),
        sa.Column('requested_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('decided_by', sa.Integer(), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('decision_note', sa.String(length=500), nullable=True),
        sa.Column('dispatched_by', sa.Integer(), nullable=True),
        sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('dispatch_note', sa.String(length=500), nullable=True),
        sa.Column('received_by', sa.Integer(), nullable=True),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('receive_note', sa.String(length=500), nullable=True),
        sa.Column('cancelled_by', sa.Integer(), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cancel_reason', sa.String(length=500), nullable=True),
        sa.Column('client_request_id', sa.Uuid(), nullable=True),
        sa.CheckConstraint('from_location_id <> to_location_id', name='ck_stock_transfers_locations'),
        sa.CheckConstraint(f'status IN {STATUSES}', name='ck_stock_transfers_status'),
        sa.CheckConstraint("status <> 'rejected' OR (decided_by IS NOT NULL AND decision_note IS NOT NULL)", name='ck_stock_transfers_rejected'),
        sa.CheckConstraint("status <> 'cancelled' OR (cancelled_by IS NOT NULL AND cancel_reason IS NOT NULL)", name='ck_stock_transfers_cancelled'),
        sa.ForeignKeyConstraint(['from_location_id'], ['stock_locations.id']),
        sa.ForeignKeyConstraint(['to_location_id'], ['stock_locations.id']),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id']),
        sa.ForeignKeyConstraint(['decided_by'], ['users.id']),
        sa.ForeignKeyConstraint(['dispatched_by'], ['users.id']),
        sa.ForeignKeyConstraint(['received_by'], ['users.id']),
        sa.ForeignKeyConstraint(['cancelled_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_request_id'),
    )
    op.create_index('ix_stock_transfers_status_requested', 'stock_transfers', ['status', 'requested_at'])
    op.create_index(op.f('ix_stock_transfers_requested_by'), 'stock_transfers', ['requested_by'])

    op.create_table(
        'stock_transfer_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('transfer_id', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('requested_quantity', sa.Integer(), nullable=False),
        sa.Column('approved_quantity', sa.Integer(), nullable=True),
        sa.Column('dispatched_quantity', sa.Integer(), nullable=True),
        sa.Column('received_quantity', sa.Integer(), nullable=True),
        sa.Column('damaged_quantity', sa.Integer(), nullable=True),
        sa.Column('missing_quantity', sa.Integer(), nullable=True),
        sa.Column('note', sa.String(length=300), nullable=True),
        sa.CheckConstraint('requested_quantity > 0', name='ck_transfer_items_requested'),
        sa.CheckConstraint('approved_quantity IS NULL OR (approved_quantity >= 0 AND approved_quantity <= requested_quantity)',
                           name='ck_transfer_items_approved'),
        sa.CheckConstraint('dispatched_quantity IS NULL OR (dispatched_quantity >= 0 AND dispatched_quantity <= approved_quantity)',
                           name='ck_transfer_items_dispatched'),
        sa.CheckConstraint('received_quantity IS NULL OR (received_quantity >= 0 AND damaged_quantity >= 0 AND missing_quantity >= 0 '
                           'AND received_quantity + damaged_quantity + missing_quantity = dispatched_quantity)',
                           name='ck_transfer_items_received'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.ForeignKeyConstraint(['transfer_id'], ['stock_transfers.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_stock_transfer_items_transfer_id'), 'stock_transfer_items', ['transfer_id'])
    op.create_index(op.f('ix_stock_transfer_items_product_id'), 'stock_transfer_items', ['product_id'])
    op.create_index('uq_stock_transfer_items_product', 'stock_transfer_items', ['transfer_id', 'product_id'], unique=True)

    # batches and ledger entries: everything recorded so far is Store stock
    op.add_column('stock_batches', sa.Column('location_id', sa.Integer(), server_default=sa.text('1'), nullable=False))
    op.add_column('stock_batches', sa.Column('source_batch_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_stock_batches_location', 'stock_batches', 'stock_locations', ['location_id'], ['id'])
    op.create_foreign_key('fk_stock_batches_source', 'stock_batches', 'stock_batches', ['source_batch_id'], ['id'])
    op.create_index(op.f('ix_stock_batches_location_id'), 'stock_batches', ['location_id'])
    op.drop_index('uq_stock_batches_product_number', table_name='stock_batches')
    op.create_index('uq_stock_batches_product_number', 'stock_batches', ['product_id', 'location_id', 'batch_number'], unique=True)

    op.create_table(
        'stock_transfer_batches',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('item_id', sa.Integer(), nullable=False),
        sa.Column('source_batch_id', sa.Integer(), nullable=True),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('received_quantity', sa.Integer(), nullable=True),
        sa.Column('dest_batch_id', sa.Integer(), nullable=True),
        sa.CheckConstraint('quantity > 0', name='ck_transfer_batches_quantity'),
        sa.CheckConstraint('received_quantity IS NULL OR (received_quantity >= 0 AND received_quantity <= quantity)',
                           name='ck_transfer_batches_received'),
        sa.ForeignKeyConstraint(['dest_batch_id'], ['stock_batches.id']),
        sa.ForeignKeyConstraint(['item_id'], ['stock_transfer_items.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_batch_id'], ['stock_batches.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_stock_transfer_batches_item_id'), 'stock_transfer_batches', ['item_id'])

    op.add_column('stock_movements', sa.Column('location_id', sa.Integer(), server_default=sa.text('1'), nullable=False))
    op.add_column('stock_movements', sa.Column('transfer_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_stock_movements_location', 'stock_movements', 'stock_locations', ['location_id'], ['id'])
    op.create_foreign_key('fk_stock_movements_transfer', 'stock_movements', 'stock_transfers', ['transfer_id'], ['id'])
    op.create_index(op.f('ix_stock_movements_location_id'), 'stock_movements', ['location_id'])
    op.create_index(op.f('ix_stock_movements_transfer_id'), 'stock_movements', ['transfer_id'])
    op.drop_constraint('ck_stock_movements_type', 'stock_movements', type_='check')
    op.create_check_constraint('ck_stock_movements_type', 'stock_movements',
                               "movement_type IN ('count', 'received', 'adjustment', 'sale', 'return', 'cancellation', "
                               "'transfer_out', 'transfer_in')")


def downgrade() -> None:
    # only possible while no transfer and no Godown stock has been recorded (their rows would lose their meaning)
    op.drop_constraint('ck_stock_movements_type', 'stock_movements', type_='check')
    op.create_check_constraint('ck_stock_movements_type', 'stock_movements',
                               "movement_type IN ('count', 'received', 'adjustment', 'sale', 'return', 'cancellation')")
    op.drop_index(op.f('ix_stock_movements_transfer_id'), table_name='stock_movements')
    op.drop_index(op.f('ix_stock_movements_location_id'), table_name='stock_movements')
    op.drop_constraint('fk_stock_movements_transfer', 'stock_movements', type_='foreignkey')
    op.drop_constraint('fk_stock_movements_location', 'stock_movements', type_='foreignkey')
    op.drop_column('stock_movements', 'transfer_id')
    op.drop_column('stock_movements', 'location_id')
    op.drop_index(op.f('ix_stock_transfer_batches_item_id'), table_name='stock_transfer_batches')
    op.drop_table('stock_transfer_batches')
    op.drop_index('uq_stock_batches_product_number', table_name='stock_batches')
    op.create_index('uq_stock_batches_product_number', 'stock_batches', ['product_id', 'batch_number'], unique=True)
    op.drop_index(op.f('ix_stock_batches_location_id'), table_name='stock_batches')
    op.drop_constraint('fk_stock_batches_source', 'stock_batches', type_='foreignkey')
    op.drop_constraint('fk_stock_batches_location', 'stock_batches', type_='foreignkey')
    op.drop_column('stock_batches', 'source_batch_id')
    op.drop_column('stock_batches', 'location_id')
    op.drop_index('uq_stock_transfer_items_product', table_name='stock_transfer_items')
    op.drop_index(op.f('ix_stock_transfer_items_product_id'), table_name='stock_transfer_items')
    op.drop_index(op.f('ix_stock_transfer_items_transfer_id'), table_name='stock_transfer_items')
    op.drop_table('stock_transfer_items')
    op.drop_index(op.f('ix_stock_transfers_requested_by'), table_name='stock_transfers')
    op.drop_index('ix_stock_transfers_status_requested', table_name='stock_transfers')
    op.drop_table('stock_transfers')
    op.drop_index(op.f('ix_location_stock_location_id'), table_name='location_stock')
    op.drop_table('location_stock')
    op.drop_table('stock_locations')
