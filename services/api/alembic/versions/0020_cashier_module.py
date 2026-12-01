"""cashier module: shifts, split payments, held bills, bill cancellation, return conditions

New tables
  cashier_shifts  clock in (opening cash) / clock out (counted cash, expected cash snapshot); one open shift per user
  bill_payments   one row per payment method of a bill (a split bill has several). Backfilled with one row for every
                  existing bill (its method, total, cash tendered and reference), so totals by method do not change
  held_bills      carts parked at the till; not sales

bills: shift_id, discount_approved_by, cancelled_at / cancelled_by / cancel_reason; payment_method may be 'split' (CHECK);
       a bill with payment_status 'cancelled' must record who cancelled it, when and why (CHECK)
return_requests: item_condition also unopened / opened / defective (old values stay valid); requested_refund_method
stock_movements: movement type 'cancellation' (units of a cancelled bill back on the shelf)

Nothing is dropped or rewritten: existing bills keep every value; downgrade removes only what this adds (it refuses
when cancelled or split bills exist, since the old schema cannot represent them).

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-28 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0020'
down_revision: Union[str, Sequence[str], None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_CONDITIONS = "item_condition IN ('resellable', 'damaged')"
NEW_CONDITIONS = "item_condition IN ('unopened', 'opened', 'damaged', 'defective', 'resellable')"
OLD_MOVES = "movement_type IN ('count', 'received', 'adjustment', 'sale', 'return')"
NEW_MOVES = "movement_type IN ('count', 'received', 'adjustment', 'sale', 'return', 'cancellation')"


def upgrade() -> None:
    op.create_table(
        'cashier_shifts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=8), nullable=False),
        sa.Column('opened_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('opening_cash', sa.Numeric(12, 2), nullable=False),
        sa.Column('opening_note', sa.String(length=300), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_by', sa.Integer(), nullable=True),
        sa.Column('closing_cash', sa.Numeric(12, 2), nullable=True),
        sa.Column('closing_note', sa.String(length=500), nullable=True),
        sa.Column('bills_count', sa.Integer(), nullable=True),
        sa.Column('cash_sales', sa.Numeric(12, 2), nullable=True),
        sa.Column('upi_sales', sa.Numeric(12, 2), nullable=True),
        sa.Column('card_sales', sa.Numeric(12, 2), nullable=True),
        sa.Column('cash_refunds', sa.Numeric(12, 2), nullable=True),
        sa.Column('expected_cash', sa.Numeric(12, 2), nullable=True),
        sa.Column('cash_difference', sa.Numeric(12, 2), nullable=True),
        sa.CheckConstraint("status IN ('open', 'closed')", name='ck_cashier_shifts_status'),
        sa.CheckConstraint('opening_cash >= 0 AND (closing_cash IS NULL OR closing_cash >= 0)', name='ck_cashier_shifts_cash'),
        sa.CheckConstraint("status <> 'closed' OR (closed_at IS NOT NULL AND closing_cash IS NOT NULL AND expected_cash IS NOT NULL "
                           "AND cash_difference IS NOT NULL)", name='ck_cashier_shifts_closed'),
        sa.CheckConstraint('closed_at IS NULL OR closed_at >= opened_at', name='ck_cashier_shifts_times'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['closed_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('uq_cashier_shifts_open_user', 'cashier_shifts', ['user_id'], unique=True,
                    postgresql_where=sa.text("status = 'open'"))
    op.create_index('ix_cashier_shifts_user_opened', 'cashier_shifts', ['user_id', 'opened_at'])

    # ---- bills
    op.add_column('bills', sa.Column('shift_id', sa.Integer(), nullable=True))
    op.add_column('bills', sa.Column('discount_approved_by', sa.Integer(), nullable=True))
    op.add_column('bills', sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('bills', sa.Column('cancelled_by', sa.Integer(), nullable=True))
    op.add_column('bills', sa.Column('cancel_reason', sa.String(length=500), nullable=True))
    op.create_foreign_key('fk_bills_shift_id', 'bills', 'cashier_shifts', ['shift_id'], ['id'])
    op.create_foreign_key('fk_bills_discount_approved_by', 'bills', 'users', ['discount_approved_by'], ['id'])
    op.create_foreign_key('fk_bills_cancelled_by', 'bills', 'users', ['cancelled_by'], ['id'])
    op.create_index('ix_bills_shift', 'bills', ['shift_id'])
    op.create_check_constraint('ck_bills_payment_method', 'bills', "payment_method IN ('cash', 'card', 'upi', 'split')")
    op.create_check_constraint('ck_bills_cancellation', 'bills',
                               "payment_status <> 'cancelled' OR (cancelled_at IS NOT NULL AND cancelled_by IS NOT NULL "
                               "AND cancel_reason IS NOT NULL)")

    # ---- bill_payments (+ one row per existing bill)
    op.create_table(
        'bill_payments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('bill_id', sa.Integer(), nullable=False),
        sa.Column('method', sa.String(length=10), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('tendered', sa.Numeric(12, 2), nullable=True),
        sa.Column('reference', sa.String(length=60), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("method IN ('cash', 'card', 'upi')", name='ck_bill_payments_method'),
        sa.CheckConstraint('amount > 0', name='ck_bill_payments_amount'),
        sa.CheckConstraint("tendered IS NULL OR (method = 'cash' AND tendered >= amount)", name='ck_bill_payments_tendered'),
        sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('bill_id', 'method', name='uq_bill_payments_bill_method'),
    )
    op.create_index(op.f('ix_bill_payments_bill_id'), 'bill_payments', ['bill_id'])
    # A zero-total bill (fully discounted) has nothing paid, so no payment row.
    op.execute("""
        INSERT INTO bill_payments (bill_id, method, amount, tendered, reference, created_at)
        SELECT id, payment_method, total,
               CASE WHEN payment_method = 'cash' AND amount_tendered >= total THEN amount_tendered END,
               CASE WHEN payment_method <> 'cash' THEN payment_reference END,
               created_at
        FROM bills WHERE total > 0
    """)

    # ---- held_bills
    op.create_table(
        'held_bills',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('held_by', sa.Integer(), nullable=False),
        sa.Column('shift_id', sa.Integer(), nullable=True),
        sa.Column('customer_phone', sa.String(length=10), nullable=True),
        sa.Column('customer_name', sa.String(length=200), nullable=True),
        sa.Column('items', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('bill_discount', sa.Numeric(12, 2), nullable=False),
        sa.Column('note', sa.String(length=200), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_by', sa.Integer(), nullable=True),
        sa.Column('bill_id', sa.Integer(), nullable=True),
        sa.Column('cancel_reason', sa.String(length=300), nullable=True),
        sa.CheckConstraint("status IN ('held', 'completed', 'cancelled')", name='ck_held_bills_status'),
        sa.CheckConstraint("status <> 'cancelled' OR (closed_at IS NOT NULL AND closed_by IS NOT NULL)", name='ck_held_bills_closed'),
        sa.ForeignKeyConstraint(['held_by'], ['users.id']),
        sa.ForeignKeyConstraint(['closed_by'], ['users.id']),
        sa.ForeignKeyConstraint(['shift_id'], ['cashier_shifts.id']),
        sa.ForeignKeyConstraint(['bill_id'], ['bills.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_held_bills_held_by'), 'held_bills', ['held_by'])
    op.create_index('ix_held_bills_status_created', 'held_bills', ['status', 'created_at'])

    # ---- returns: four item conditions, the refund method the cashier proposed
    op.drop_constraint('ck_return_requests_condition', 'return_requests', type_='check')
    op.create_check_constraint('ck_return_requests_condition', 'return_requests', NEW_CONDITIONS)
    op.add_column('return_requests', sa.Column('requested_refund_method', sa.String(length=10), nullable=True))
    op.create_check_constraint('ck_return_requests_requested_refund_method', 'return_requests',
                               "requested_refund_method IS NULL OR requested_refund_method IN ('cash', 'card', 'upi')")

    # ---- stock ledger: a cancelled bill's units back on the shelf
    op.drop_constraint('ck_stock_movements_type', 'stock_movements', type_='check')
    op.create_check_constraint('ck_stock_movements_type', 'stock_movements', NEW_MOVES)


def downgrade() -> None:
    conn = op.get_bind()
    blocked = conn.execute(sa.text("SELECT count(*) FROM bills WHERE payment_status = 'cancelled' OR payment_method = 'split'")).scalar()
    if blocked:
        raise RuntimeError(f"{blocked} cancelled or split-payment bill(s) exist; the previous schema cannot represent them.")
    if conn.execute(sa.text("SELECT count(*) FROM stock_movements WHERE movement_type = 'cancellation'")).scalar():
        raise RuntimeError("Cancellation stock movements exist; the previous schema cannot represent them.")
    if conn.execute(sa.text("SELECT count(*) FROM return_requests WHERE item_condition NOT IN ('resellable', 'damaged')")).scalar():
        raise RuntimeError("Return requests use the new item conditions; the previous schema cannot represent them.")

    op.drop_constraint('ck_stock_movements_type', 'stock_movements', type_='check')
    op.create_check_constraint('ck_stock_movements_type', 'stock_movements', OLD_MOVES)
    op.drop_constraint('ck_return_requests_requested_refund_method', 'return_requests', type_='check')
    op.drop_column('return_requests', 'requested_refund_method')
    op.drop_constraint('ck_return_requests_condition', 'return_requests', type_='check')
    op.create_check_constraint('ck_return_requests_condition', 'return_requests', OLD_CONDITIONS)

    op.drop_index('ix_held_bills_status_created', table_name='held_bills')
    op.drop_index(op.f('ix_held_bills_held_by'), table_name='held_bills')
    op.drop_table('held_bills')
    op.drop_index(op.f('ix_bill_payments_bill_id'), table_name='bill_payments')
    op.drop_table('bill_payments')

    op.drop_constraint('ck_bills_cancellation', 'bills', type_='check')
    op.drop_constraint('ck_bills_payment_method', 'bills', type_='check')
    op.drop_index('ix_bills_shift', table_name='bills')
    op.drop_constraint('fk_bills_cancelled_by', 'bills', type_='foreignkey')
    op.drop_constraint('fk_bills_discount_approved_by', 'bills', type_='foreignkey')
    op.drop_constraint('fk_bills_shift_id', 'bills', type_='foreignkey')
    for col in ('cancel_reason', 'cancelled_by', 'cancelled_at', 'discount_approved_by', 'shift_id'):
        op.drop_column('bills', col)

    op.drop_index('ix_cashier_shifts_user_opened', table_name='cashier_shifts')
    op.drop_index('uq_cashier_shifts_open_user', table_name='cashier_shifts')
    op.drop_table('cashier_shifts')
