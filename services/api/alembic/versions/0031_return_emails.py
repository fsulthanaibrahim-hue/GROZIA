"""customer emails about returns

return_requests.customer_email: the address the customer's return emails go to (given on the return form).
return_emails: one row per customer email about a return (submitted / approved / rejected / refund completed), unique
per (return, kind) so a repeat can never send twice, with its delivery status, attempts, retries and last error.
Additive only: no existing row changes.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-03 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0031'
down_revision: Union[str, Sequence[str], None] = '0030'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('return_requests', sa.Column('customer_email', sa.String(254), nullable=True))
    op.create_table(
        'return_emails',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('return_request_id', sa.Integer(), sa.ForeignKey('return_requests.id'), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('recipient', sa.String(254), nullable=True),
        sa.Column('status', sa.String(10), nullable=False, server_default='pending'),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_error', sa.String(500), nullable=True),
        sa.Column('smtp_message_id', sa.String(250), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('last_attempt_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('return_request_id', 'kind', name='uq_return_emails_request_kind'),
        sa.CheckConstraint("kind IN ('submitted', 'approved', 'rejected', 'refund_completed')", name='ck_return_emails_kind'),
        sa.CheckConstraint("status IN ('pending', 'sending', 'sent', 'failed', 'skipped')", name='ck_return_emails_status'),
        sa.CheckConstraint("status <> 'sent' OR (sent_at IS NOT NULL AND recipient IS NOT NULL)", name='ck_return_emails_sent'),
        sa.CheckConstraint('attempts >= 0 AND retry_count >= 0', name='ck_return_emails_counts'),
    )
    op.create_index('ix_return_emails_return_request_id', 'return_emails', ['return_request_id'])
    op.create_index('ix_return_emails_status', 'return_emails', ['status'])


def downgrade() -> None:
    op.drop_index('ix_return_emails_status', table_name='return_emails')
    op.drop_index('ix_return_emails_return_request_id', table_name='return_emails')
    op.drop_table('return_emails')
    op.drop_column('return_requests', 'customer_email')
