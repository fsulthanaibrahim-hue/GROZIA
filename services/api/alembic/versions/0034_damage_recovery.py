"""damage & loss: costs, selling price, recovery (vendor replacement / compensation), duplicate-safe submissions

damage_reports gains:
  unit_price         the selling price per unit when reported (potential sales value; never used as a cost)
  cost_value         the purchase cost actually written off to the ledger (NULL = not written off yet, e.g. missing cost)
  recovery_type      own_loss (default: every existing report) | vendor_replacement | vendor_compensation
  vendor_id, expected_quantity, expected_amount   what a vendor is expected to replace / pay (pending until received)
  client_request_id + line_no                     one submission (possibly several products) is saved once
  reason 'spoiled' is added to the allowed reasons.
damage_recoveries: what was actually received back for a report (replacement goods into stock, or money / a credit note),
each posted to the ledger once. Pending recovery is never recorded here.
Additive only: no existing row changes (existing reports keep their values; recovery_type defaults to own_loss).

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-05 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0034'
down_revision: Union[str, Sequence[str], None] = '0033'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_REASONS = "reason IN ('accidental_breakage', 'storage_damage', 'handling_damage', 'leakage', 'expired', 'other')"
NEW_REASONS = "reason IN ('accidental_breakage', 'spoiled', 'storage_damage', 'handling_damage', 'leakage', 'expired', 'other')"


def upgrade() -> None:
    op.add_column('damage_reports', sa.Column('unit_price', sa.Numeric(10, 2), nullable=True))
    op.add_column('damage_reports', sa.Column('cost_value', sa.Numeric(12, 2), nullable=True))
    op.add_column('damage_reports', sa.Column('recovery_type', sa.String(25), nullable=False, server_default='own_loss'))
    op.add_column('damage_reports', sa.Column('vendor_id', sa.Integer(), sa.ForeignKey('vendors.id'), nullable=True))
    op.add_column('damage_reports', sa.Column('expected_quantity', sa.Integer(), nullable=True))
    op.add_column('damage_reports', sa.Column('expected_amount', sa.Numeric(12, 2), nullable=True))
    op.add_column('damage_reports', sa.Column('client_request_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('damage_reports', sa.Column('line_no', sa.SmallInteger(), nullable=True))
    op.create_index('ix_damage_reports_vendor_id', 'damage_reports', ['vendor_id'])
    op.create_unique_constraint('uq_damage_reports_request_line', 'damage_reports', ['client_request_id', 'line_no'])
    op.create_check_constraint('ck_damage_reports_recovery_type', 'damage_reports',
                               "recovery_type IN ('own_loss', 'vendor_replacement', 'vendor_compensation')")
    op.create_check_constraint('ck_damage_reports_vendor', 'damage_reports', "recovery_type = 'own_loss' OR vendor_id IS NOT NULL")
    op.create_check_constraint('ck_damage_reports_expected', 'damage_reports',
                               "(expected_quantity IS NULL OR expected_quantity > 0) AND (expected_amount IS NULL OR expected_amount >= 0)")
    op.create_check_constraint('ck_damage_reports_values', 'damage_reports',
                               "(unit_price IS NULL OR unit_price >= 0) AND (cost_value IS NULL OR cost_value >= 0)")
    op.drop_constraint('ck_damage_reports_reason', 'damage_reports', type_='check')
    op.create_check_constraint('ck_damage_reports_reason', 'damage_reports', NEW_REASONS)

    op.create_table(
        'damage_recoveries',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('damage_id', sa.Integer(), sa.ForeignKey('damage_reports.id'), nullable=False, index=True),
        sa.Column('kind', sa.String(15), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=True),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('method', sa.String(15), nullable=True),
        sa.Column('reference', sa.String(80), nullable=True),
        sa.Column('note', sa.String(300), nullable=True),
        sa.Column('received_on', sa.Date(), nullable=False),
        sa.Column('batch_id', sa.Integer(), sa.ForeignKey('stock_batches.id'), nullable=True),
        sa.Column('movement_id', sa.Integer(), sa.ForeignKey('stock_movements.id'), nullable=True, unique=True),
        sa.Column('recorded_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('client_request_id', postgresql.UUID(as_uuid=True), nullable=True, unique=True),
        sa.CheckConstraint("kind IN ('replacement', 'compensation')", name='ck_damage_recoveries_kind'),
        sa.CheckConstraint("amount >= 0", name='ck_damage_recoveries_amount'),
        sa.CheckConstraint("kind <> 'replacement' OR (quantity > 0 AND batch_id IS NOT NULL AND movement_id IS NOT NULL)",
                           name='ck_damage_recoveries_replacement'),
        sa.CheckConstraint("kind <> 'compensation' OR (amount > 0 AND method IN ('cash', 'bank', 'upi', 'credit_note'))",
                           name='ck_damage_recoveries_compensation'),
    )


def downgrade() -> None:
    op.drop_table('damage_recoveries')
    op.drop_constraint('ck_damage_reports_reason', 'damage_reports', type_='check')
    op.create_check_constraint('ck_damage_reports_reason', 'damage_reports', OLD_REASONS)
    for name in ('ck_damage_reports_values', 'ck_damage_reports_expected', 'ck_damage_reports_vendor', 'ck_damage_reports_recovery_type'):
        op.drop_constraint(name, 'damage_reports', type_='check')
    op.drop_constraint('uq_damage_reports_request_line', 'damage_reports', type_='unique')
    op.drop_index('ix_damage_reports_vendor_id', 'damage_reports')
    for col in ('line_no', 'client_request_id', 'expected_amount', 'expected_quantity', 'vendor_id', 'recovery_type', 'cost_value', 'unit_price'):
        op.drop_column('damage_reports', col)
