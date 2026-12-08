"""exact cost of goods sold per sale line: bill_items.cost_total

The cost of a sale line is the purchase cost of the units that actually left the shelf: the batches the sale took
them from (batch_allocations) at each batch's own cost, and units in no batch at the product's purchase cost. A line
can take units from batches with different costs, so its exact cost is stored here (unit_cost keeps the per-unit
average, for display). NULL = the cost of at least one unit is unknown (never guessed, never zero).
Existing lines keep cost_total NULL and are read as unit_cost x quantity, exactly as before: nothing is recalculated.
Additive only: no existing row changes.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-05 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0036'
down_revision: Union[str, Sequence[str], None] = '0035'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('bill_items', sa.Column('cost_total', sa.Numeric(12, 2), nullable=True))
    op.create_check_constraint('ck_bill_items_cost_total', 'bill_items', 'cost_total IS NULL OR cost_total >= 0')


def downgrade() -> None:
    op.drop_constraint('ck_bill_items_cost_total', 'bill_items', type_='check')
    op.drop_column('bill_items', 'cost_total')
