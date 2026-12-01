"""product codes: many barcodes / QR codes per product, batch codes; batch purchase cost and supplier reference

product_codes    one row per barcode or QR code. An active code identifies exactly one product (unique index on
                 lower(code) among active codes); with batch_id it also identifies one batch. One active primary barcode
                 per product, mirrored in products.barcode. Every existing products.barcode is copied in as that
                 product's primary barcode, so every code that scanned before still scans.
product_code_seq numbers the codes GROZIA generates (GRZ-QR-00001, in-store EAN-13 2000000000017 ...)
stock_batches    unit_cost (purchase price of that delivery), supplier_reference
bill_items       batch_id: the batch a scanned batch code named (the sale takes exactly that batch)

Additive only.

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-28 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0022'
down_revision: Union[str, Sequence[str], None] = '0021'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _check_digit_ok(digits: str) -> bool:
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def _symbology(code: str) -> str:
    if code.isdigit() and len(code) in (8, 12, 13) and _check_digit_ok(code):
        return {8: "ean8", 12: "upca", 13: "ean13"}[len(code)]
    return "code128"


def upgrade() -> None:
    op.create_table(
        'product_codes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('batch_id', sa.Integer(), nullable=True),
        sa.Column('code', sa.String(length=200), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('symbology', sa.String(length=8), nullable=False),
        sa.Column('is_primary', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('generated', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('disabled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('disabled_by', sa.Integer(), nullable=True),
        sa.Column('disable_reason', sa.String(length=200), nullable=True),
        sa.CheckConstraint("kind IN ('barcode', 'qr')", name='ck_product_codes_kind'),
        sa.CheckConstraint("symbology IN ('ean13', 'ean8', 'upca', 'code128', 'qr')", name='ck_product_codes_symbology'),
        sa.CheckConstraint("NOT is_primary OR (kind = 'barcode' AND batch_id IS NULL)", name='ck_product_codes_primary_barcode'),
        sa.CheckConstraint('is_active OR disabled_at IS NOT NULL', name='ck_product_codes_disabled'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.ForeignKeyConstraint(['batch_id'], ['stock_batches.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['disabled_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_product_codes_product_id'), 'product_codes', ['product_id'])
    op.create_index(op.f('ix_product_codes_batch_id'), 'product_codes', ['batch_id'])
    op.create_index('uq_product_codes_active_code', 'product_codes', [sa.text('lower(code)')], unique=True,
                    postgresql_where=sa.text('is_active'))
    op.create_index('uq_product_codes_primary', 'product_codes', ['product_id'], unique=True,
                    postgresql_where=sa.text('is_active AND is_primary'))
    op.execute("CREATE SEQUENCE product_code_seq START 1")

    op.add_column('stock_batches', sa.Column('unit_cost', sa.Numeric(10, 2), nullable=True))
    op.add_column('stock_batches', sa.Column('supplier_reference', sa.String(length=80), nullable=True))
    op.create_check_constraint('ck_stock_batches_unit_cost', 'stock_batches', 'unit_cost IS NULL OR unit_cost >= 0')

    op.add_column('bill_items', sa.Column('batch_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_bill_items_batch_id', 'bill_items', 'stock_batches', ['batch_id'], ['id'])

    conn = op.get_bind()
    for pid, code, created in conn.execute(sa.text("SELECT id, barcode, coalesce(created_at, now()) FROM products "
                                                   "WHERE barcode IS NOT NULL ORDER BY id")).all():
        conn.execute(sa.text("INSERT INTO product_codes (product_id, code, kind, symbology, is_primary, created_at) "
                             "VALUES (:p, :c, 'barcode', :s, true, :t)"), {"p": pid, "c": code, "s": _symbology(code), "t": created})


def downgrade() -> None:
    op.drop_constraint('fk_bill_items_batch_id', 'bill_items', type_='foreignkey')
    op.drop_column('bill_items', 'batch_id')
    op.drop_constraint('ck_stock_batches_unit_cost', 'stock_batches', type_='check')
    op.drop_column('stock_batches', 'supplier_reference')
    op.drop_column('stock_batches', 'unit_cost')
    op.execute("DROP SEQUENCE product_code_seq")
    op.drop_index('uq_product_codes_primary', table_name='product_codes')
    op.drop_index('uq_product_codes_active_code', table_name='product_codes')
    op.drop_index(op.f('ix_product_codes_batch_id'), table_name='product_codes')
    op.drop_index(op.f('ix_product_codes_product_id'), table_name='product_codes')
    op.drop_table('product_codes')
