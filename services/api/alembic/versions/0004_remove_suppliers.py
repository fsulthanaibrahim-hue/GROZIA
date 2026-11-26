"""remove suppliers

Supplier management was removed from Inventory at the owner's request.
The live database had 0 suppliers and 0 products linked to one when this ran.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-24 09:50:36.357687

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop the product -> supplier link first, then the suppliers table."""
    op.drop_constraint('products_supplier_id_fkey', 'products', type_='foreignkey')
    op.drop_column('products', 'supplier_id')
    op.drop_index(op.f('ix_suppliers_id'), table_name='suppliers')
    op.drop_table('suppliers')


def downgrade() -> None:
    """Recreate the suppliers table first, then the product -> supplier link (data is not restored)."""
    op.create_table('suppliers',
    sa.Column('id', sa.INTEGER(), autoincrement=True, nullable=False),
    sa.Column('name', sa.VARCHAR(), autoincrement=False, nullable=False),
    sa.Column('contact_email', sa.VARCHAR(), autoincrement=False, nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('suppliers_pkey'))
    )
    op.create_index(op.f('ix_suppliers_id'), 'suppliers', ['id'], unique=False)
    op.add_column('products', sa.Column('supplier_id', sa.INTEGER(), autoincrement=False, nullable=True))
    op.create_foreign_key('products_supplier_id_fkey', 'products', 'suppliers', ['supplier_id'], ['id'])
