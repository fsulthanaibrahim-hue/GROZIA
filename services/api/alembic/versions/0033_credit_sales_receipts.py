"""credit sales and customer receipts

customers.credit_days: how many days a customer has to pay a bill sold on account (default 30).
bills.credit_amount / bills.due_date: the part of a bill the customer took on account (0 for a fully paid bill, so every
existing bill is unchanged) and when it is due. payment_method may now be 'credit' (nothing collected at the till).
customer_receipts / customer_receipt_allocations: money a customer paid towards bills on account, allocated to those
bills; a receipt is voided (kept, with who/when/why), never deleted.
Additive only: no existing row changes.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-04 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0033'
down_revision: Union[str, Sequence[str], None] = '0032'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('customers', sa.Column('credit_days', sa.Integer(), nullable=False, server_default='30'))
    op.create_check_constraint('ck_customers_credit_days', 'customers', 'credit_days BETWEEN 0 AND 365')

    op.add_column('bills', sa.Column('credit_amount', sa.Numeric(12, 2), nullable=False, server_default='0'))
    op.add_column('bills', sa.Column('due_date', sa.Date(), nullable=True))
    op.create_check_constraint('ck_bills_credit_amount', 'bills', 'credit_amount >= 0 AND credit_amount <= total')
    op.create_check_constraint('ck_bills_credit_due', 'bills', 'credit_amount = 0 OR due_date IS NOT NULL')
    op.drop_constraint('ck_bills_payment_method', 'bills', type_='check')
    op.create_check_constraint('ck_bills_payment_method', 'bills', "payment_method IN ('cash', 'card', 'upi', 'split', 'credit')")
    op.create_index('ix_bills_open_credit', 'bills', ['customer_id'], postgresql_where=sa.text('credit_amount > 0'))

    op.create_table(
        'customer_receipts',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('customer_id', sa.Integer(), sa.ForeignKey('customers.id'), nullable=False),
        sa.Column('receipt_date', sa.Date(), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('method', sa.String(10), nullable=False),
        sa.Column('reference', sa.String(60), nullable=True),
        sa.Column('notes', sa.String(300), nullable=True),
        sa.Column('status', sa.String(10), nullable=False, server_default='posted'),
        sa.Column('shift_id', sa.Integer(), sa.ForeignKey('cashier_shifts.id'), nullable=True),
        sa.Column('client_txn_id', sa.Uuid(), nullable=True, unique=True),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('voided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('voided_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('void_reason', sa.String(500), nullable=True),
        sa.CheckConstraint('amount > 0', name='ck_customer_receipts_amount'),
        sa.CheckConstraint("method IN ('cash', 'card', 'upi', 'bank')", name='ck_customer_receipts_method'),
        sa.CheckConstraint("status IN ('posted', 'voided')", name='ck_customer_receipts_status'),
        sa.CheckConstraint("status <> 'voided' OR (voided_at IS NOT NULL AND voided_by IS NOT NULL AND void_reason IS NOT NULL)",
                           name='ck_customer_receipts_void'),
    )
    op.create_index('ix_customer_receipts_customer_id', 'customer_receipts', ['customer_id'])
    op.create_index('ix_customer_receipts_receipt_date', 'customer_receipts', ['receipt_date'])
    op.create_table(
        'customer_receipt_allocations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('receipt_id', sa.Integer(), sa.ForeignKey('customer_receipts.id'), nullable=False),
        sa.Column('bill_id', sa.Integer(), sa.ForeignKey('bills.id'), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.UniqueConstraint('receipt_id', 'bill_id', name='uq_customer_receipt_allocations_receipt_bill'),
        sa.CheckConstraint('amount > 0', name='ck_customer_receipt_allocations_amount'),
    )
    op.create_index('ix_customer_receipt_allocations_bill_id', 'customer_receipt_allocations', ['bill_id'])


def downgrade() -> None:
    op.drop_index('ix_customer_receipt_allocations_bill_id', table_name='customer_receipt_allocations')
    op.drop_table('customer_receipt_allocations')
    op.drop_index('ix_customer_receipts_receipt_date', table_name='customer_receipts')
    op.drop_index('ix_customer_receipts_customer_id', table_name='customer_receipts')
    op.drop_table('customer_receipts')
    op.drop_index('ix_bills_open_credit', table_name='bills')
    op.drop_constraint('ck_bills_payment_method', 'bills', type_='check')
    op.create_check_constraint('ck_bills_payment_method', 'bills', "payment_method IN ('cash', 'card', 'upi', 'split')")
    op.drop_constraint('ck_bills_credit_due', 'bills', type_='check')
    op.drop_constraint('ck_bills_credit_amount', 'bills', type_='check')
    op.drop_column('bills', 'due_date')
    op.drop_column('bills', 'credit_amount')
    op.drop_constraint('ck_customers_credit_days', 'customers', type_='check')
    op.drop_column('customers', 'credit_days')
