"""purchase invoices: purchase type (cash / credit)

A cash purchase is paid in full when it is recorded (its invoice and payment are saved together); a credit purchase is
paid later, or partly now. Invoices recorded before this change were recorded without a payment, so they are credit
purchases (the default). Additive only.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-01 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0029'
down_revision: Union[str, Sequence[str], None] = '0028'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('purchase_invoices', sa.Column('purchase_type', sa.String(length=6), server_default='credit', nullable=False))
    op.create_check_constraint('ck_purchase_invoices_type', 'purchase_invoices', "purchase_type IN ('cash', 'credit')")


def downgrade() -> None:
    op.drop_constraint('ck_purchase_invoices_type', 'purchase_invoices', type_='check')
    op.drop_column('purchase_invoices', 'purchase_type')
