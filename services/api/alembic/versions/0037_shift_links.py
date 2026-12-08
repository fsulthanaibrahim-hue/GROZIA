"""shift-linked refunds and the cash-receipts part of the shift snapshot

* return_requests.refund_shift_id: the cashier shift whose drawer paid the refund. Until now a shift's refunds were
  found by "paid by the shift's cashier between clock-in and clock-out"; from now on the refund carries the shift it was
  paid in, like bills (bills.shift_id) and account receipts (customer_receipts.shift_id) already do.
  Backfill: completed refunds are linked by exactly the rule the figures used so far (same person, paid while that
  person's shift was open), so no shift's totals change. No amount, status or date is touched.
* cashier_shifts.cash_receipts: cash customers paid towards their account at the till during the shift. It was already
  part of expected cash but not stored with the clock-out snapshot, so a closed shift could not show its full
  breakdown. Backfill for closed shifts: expected - opening - cash sales + cash refunds, i.e. exactly the part of the
  stored expected cash that was not sales or refunds (derived from the stored snapshot, nothing recalculated).

Additive only: no existing value changes.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-05 14:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0037'
down_revision: Union[str, Sequence[str], None] = '0036'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('return_requests', sa.Column('refund_shift_id', sa.Integer(), sa.ForeignKey('cashier_shifts.id'), nullable=True))
    op.create_index('ix_return_requests_refund_shift_id', 'return_requests', ['refund_shift_id'])
    op.execute("""
        UPDATE return_requests r SET refund_shift_id = s.id
          FROM cashier_shifts s
         WHERE r.status = 'completed' AND r.refund_shift_id IS NULL AND r.refunded_at IS NOT NULL
           AND s.user_id = r.refunded_by AND r.refunded_at >= s.opened_at
           AND r.refunded_at <= COALESCE(s.closed_at, now())
    """)
    op.add_column('cashier_shifts', sa.Column('cash_receipts', sa.Numeric(12, 2), nullable=True))
    op.execute("""
        UPDATE cashier_shifts SET cash_receipts = expected_cash - opening_cash - cash_sales + cash_refunds
         WHERE status = 'closed' AND expected_cash IS NOT NULL AND cash_sales IS NOT NULL AND cash_refunds IS NOT NULL
    """)


def downgrade() -> None:
    op.drop_column('cashier_shifts', 'cash_receipts')
    op.drop_index('ix_return_requests_refund_shift_id', table_name='return_requests')
    op.drop_column('return_requests', 'refund_shift_id')
