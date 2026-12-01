"""stock batches and expiry dates

Additive only - existing products, stock and ledger rows are unchanged:
  products.barcode            optional SKU / barcode, unique when present
  stock_batches               one row per delivery (batch number, manufacture and expiry dates, received / remaining)
  batch_allocations           which batches each stock movement took units from or put units back into
Stock counted before this migration belongs to no batch; it is reported as "no expiry date recorded".

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-26 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0013'
down_revision: Union[str, Sequence[str], None] = '0012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('products', sa.Column('barcode', sa.String(length=32), nullable=True))
    op.create_index('uq_products_barcode', 'products', ['barcode'], unique=True, postgresql_where=sa.text('barcode IS NOT NULL'))

    op.create_table(
        'stock_batches',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('batch_number', sa.String(length=40), nullable=False),
        sa.Column('manufactured_on', sa.Date(), nullable=True),
        sa.Column('expires_on', sa.Date(), nullable=True),
        sa.Column('received_quantity', sa.Integer(), nullable=False),
        sa.Column('remaining_quantity', sa.Integer(), nullable=False),
        sa.Column('received_on', sa.Date(), nullable=False),
        sa.Column('movement_id', sa.Integer(), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.CheckConstraint('received_quantity > 0', name='ck_stock_batches_received'),
        sa.CheckConstraint('remaining_quantity >= 0 AND remaining_quantity <= received_quantity', name='ck_stock_batches_remaining'),
        sa.CheckConstraint('manufactured_on IS NULL OR expires_on IS NULL OR manufactured_on <= expires_on', name='ck_stock_batches_dates'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.ForeignKeyConstraint(['movement_id'], ['stock_movements.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_stock_batches_product_id', 'stock_batches', ['product_id'])
    op.create_index('uq_stock_batches_product_number', 'stock_batches', ['product_id', 'batch_number'], unique=True)
    op.create_index('ix_stock_batches_expiry_open', 'stock_batches', ['expires_on'], postgresql_where=sa.text('remaining_quantity > 0'))

    op.create_table(
        'batch_allocations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('movement_id', sa.Integer(), nullable=False),
        sa.Column('batch_id', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.CheckConstraint('quantity <> 0', name='ck_batch_allocations_quantity'),
        sa.ForeignKeyConstraint(['movement_id'], ['stock_movements.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['batch_id'], ['stock_batches.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_batch_allocations_movement_id', 'batch_allocations', ['movement_id'])
    op.create_index('ix_batch_allocations_batch_id', 'batch_allocations', ['batch_id'])


def downgrade() -> None:
    op.drop_table('batch_allocations')
    op.drop_table('stock_batches')
    op.drop_index('uq_products_barcode', table_name='products')
    op.drop_column('products', 'barcode')
