"""discount checks

Database guarantees that discounts are never negative and never exceed what they discount:
  bills       subtotal, bill_discount, discount_total, total >= 0; discount_total <= subtotal
  bill_items  0 <= discount <= unit_price * quantity; line_total >= 0
The API already rejects such values; these stop any other path (scripts, future code) from saving them.
Fails (and changes nothing) if existing rows break a rule, so bad data is surfaced, not hidden.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-24 12:30:00

"""
from typing import Sequence, Union

from alembic import op

revision: str = '0007'
down_revision: Union[str, Sequence[str], None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_check_constraint("ck_bills_amounts_not_negative", "bills",
                               "subtotal >= 0 AND bill_discount >= 0 AND discount_total >= 0 AND total >= 0")
    op.create_check_constraint("ck_bills_discount_within_subtotal", "bills", "discount_total <= subtotal")
    op.create_check_constraint("ck_bill_items_discount", "bill_items",
                               "discount >= 0 AND discount <= unit_price * quantity AND line_total >= 0")


def downgrade() -> None:
    op.drop_constraint("ck_bill_items_discount", "bill_items", type_="check")
    op.drop_constraint("ck_bills_discount_within_subtotal", "bills", type_="check")
    op.drop_constraint("ck_bills_amounts_not_negative", "bills", type_="check")
