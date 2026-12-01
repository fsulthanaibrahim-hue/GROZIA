"""product code edits: label, updated_at / updated_by on product_codes

Codes can now be edited (label, batch link, product link) and re-activated; their full history is in audit_log
(entity_type 'product_code'). Changing a code's value is a replacement: the old row is disabled and a new one is added,
so nothing is overwritten. Additive only.

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-29 09:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0023'
down_revision: Union[str, Sequence[str], None] = '0022'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('product_codes', sa.Column('label', sa.String(length=80), nullable=True))
    op.add_column('product_codes', sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('product_codes', sa.Column('updated_by', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_product_codes_updated_by', 'product_codes', 'users', ['updated_by'], ['id'])


def downgrade() -> None:
    op.drop_constraint('fk_product_codes_updated_by', 'product_codes', type_='foreignkey')
    for col in ('updated_by', 'updated_at', 'label'):
        op.drop_column('product_codes', col)
