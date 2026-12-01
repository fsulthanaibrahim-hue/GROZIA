"""product units of measurement

products.unit - what one counted unit of the product is (piece, pack, box, kg, g, litre, ml, bottle, packet, dozen).
Existing products get 'piece' (the safe default: their quantities were whole counted units); edit to correct.
Quantities everywhere stay whole numbers of the product's unit, so nothing else changes.

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-27 14:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0018'
down_revision: Union[str, Sequence[str], None] = '0017'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UNITS = "unit IN ('piece', 'pack', 'box', 'kg', 'g', 'litre', 'ml', 'bottle', 'packet', 'dozen')"


def upgrade() -> None:
    op.add_column('products', sa.Column('unit', sa.String(length=16), nullable=False, server_default='piece'))
    op.create_check_constraint('ck_products_unit', 'products', UNITS)


def downgrade() -> None:
    op.drop_constraint('ck_products_unit', 'products', type_='check')
    op.drop_column('products', 'unit')
