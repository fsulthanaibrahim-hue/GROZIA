"""stock tracking

Stock tracking for the AI Inventory Assistant (additive only; no existing row is changed):
  products.stock_quantity   units on hand; NULL = never counted (existing products start as "not recorded")
  products.lead_time_days   optional order-to-delivery days, used to size reorder suggestions
  products.created_at       when a product was added; NULL for existing products (their age is unknown)
  stock_movements           the stock ledger: counts, goods received, adjustments, sales and refunded returns
  ai_conversations.topic    'business' (dashboard assistant, all existing threads) or 'inventory'

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-24 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0010'
down_revision: Union[str, Sequence[str], None] = '0009'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('products', sa.Column('stock_quantity', sa.Integer(), nullable=True))
    op.add_column('products', sa.Column('lead_time_days', sa.Integer(), nullable=True))
    op.add_column('products', sa.Column('created_at', sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint('ck_products_lead_time', 'products', 'lead_time_days >= 0 AND lead_time_days <= 365')

    op.create_table('stock_movements',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('product_id', sa.Integer(), nullable=False),
    sa.Column('movement_type', sa.String(length=12), nullable=False),
    sa.Column('quantity_change', sa.Integer(), nullable=False),
    sa.Column('quantity_after', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=300), nullable=True),
    sa.Column('reference', sa.String(length=60), nullable=True),
    sa.Column('bill_id', sa.Integer(), nullable=True),
    sa.Column('return_request_id', sa.Integer(), nullable=True),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('client_request_id', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("movement_type IN ('count', 'received', 'adjustment', 'sale', 'return')", name='ck_stock_movements_type'),
    sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], ),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], ),
    sa.ForeignKeyConstraint(['return_request_id'], ['return_requests.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('client_request_id')
    )
    op.create_index('ix_stock_movements_product_created', 'stock_movements', ['product_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_stock_movements_bill_id'), 'stock_movements', ['bill_id'], unique=False)

    op.add_column('ai_conversations', sa.Column('topic', sa.String(length=20), server_default='business', nullable=False))
    op.create_check_constraint('ck_ai_conversations_topic', 'ai_conversations', "topic IN ('business', 'inventory')")


def downgrade() -> None:
    op.drop_constraint('ck_ai_conversations_topic', 'ai_conversations', type_='check')
    op.drop_column('ai_conversations', 'topic')
    op.drop_index(op.f('ix_stock_movements_bill_id'), table_name='stock_movements')
    op.drop_index('ix_stock_movements_product_created', table_name='stock_movements')
    op.drop_table('stock_movements')
    op.drop_constraint('ck_products_lead_time', 'products', type_='check')
    op.drop_column('products', 'created_at')
    op.drop_column('products', 'lead_time_days')
    op.drop_column('products', 'stock_quantity')
