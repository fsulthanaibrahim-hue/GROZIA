"""stock transfer lines: an optional source batch

"Move to Store" / "Move to Godown" from a batch row sends that exact batch (its number, dates and cost travel with it)
instead of letting dispatch pick batches first-expiry-first-out. NULL (every line recorded before this change, and
transfers requested from the Transfers page) keeps the old behaviour. Additive only.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-01 14:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0030'
down_revision: Union[str, Sequence[str], None] = '0029'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('stock_transfer_items', sa.Column('source_batch_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_stock_transfer_items_source_batch', 'stock_transfer_items', 'stock_batches', ['source_batch_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint('fk_stock_transfer_items_source_batch', 'stock_transfer_items', type_='foreignkey')
    op.drop_column('stock_transfer_items', 'source_batch_id')
