"""QR codes compared exactly: the active-code unique index uses the QR text as written

Before: one active code per lower(code), so two different QR links that differ only in capitals
(https://q.me-qr.com/s4l451w2 vs .../S4L451w2) were refused as "already registered". Now:
  uq_product_codes_active_code   active barcodes, unique by lower(code)   (as before, barcodes only)
  uq_product_codes_active_qr     active QR codes, unique by their exact text
Every pair the old index allowed is still allowed (the new rule is strictly looser), so no existing row can violate it.
The API additionally refuses a QR code equal to a barcode ignoring capitals. No data changes.

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-29 14:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0024'
down_revision: Union[str, Sequence[str], None] = '0023'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # barcodes: unique ignoring capitals, as before; QR codes: unique by their exact text
    op.drop_index('uq_product_codes_active_code', table_name='product_codes')
    op.create_index('uq_product_codes_active_code', 'product_codes', [sa.text('lower(code)')], unique=True,
                    postgresql_where=sa.text("is_active AND kind <> 'qr'"))
    op.create_index('uq_product_codes_active_qr', 'product_codes', ['code'], unique=True,
                    postgresql_where=sa.text("is_active AND kind = 'qr'"))


def downgrade() -> None:
    # fails (and changes nothing) if two active codes now differ only in capitals: disable one of them first
    op.drop_index('uq_product_codes_active_qr', table_name='product_codes')
    op.drop_index('uq_product_codes_active_code', table_name='product_codes')
    op.create_index('uq_product_codes_active_code', 'product_codes', [sa.text('lower(code)')], unique=True,
                    postgresql_where=sa.text('is_active'))
