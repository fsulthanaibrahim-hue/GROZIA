"""return cancellation

A return can be cancelled while its refund has not been paid (pending approval, awaiting information or approved):
  return_requests.status        may also be 'cancelled'
  return_requests.cancelled_by / cancelled_at / cancel_reason   who cancelled it, when and why (reason required)
  alert_actions.action_type     may also be 'cancelled' (the history stays append-only)
Existing rows and statuses are unchanged. A completed (refunded) return cannot be cancelled.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-26 14:10:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0014'
down_revision: Union[str, Sequence[str], None] = '0013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_STATUSES = "status IN ('pending_approval', 'awaiting_information', 'approved', 'rejected', 'completed')"
NEW_STATUSES = "status IN ('pending_approval', 'awaiting_information', 'approved', 'rejected', 'completed', 'cancelled')"
OLD_ACTIONS = "action_type IN ('submitted', 'approved', 'rejected', 'info_requested', 'info_provided', 'resolved')"
NEW_ACTIONS = "action_type IN ('submitted', 'approved', 'rejected', 'info_requested', 'info_provided', 'resolved', 'cancelled')"


def upgrade() -> None:
    op.add_column('return_requests', sa.Column('cancelled_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True))
    op.add_column('return_requests', sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('return_requests', sa.Column('cancel_reason', sa.String(length=500), nullable=True))
    op.drop_constraint('ck_return_requests_status', 'return_requests', type_='check')
    op.create_check_constraint('ck_return_requests_status', 'return_requests', NEW_STATUSES)
    op.create_check_constraint('ck_return_requests_cancel_reason', 'return_requests',
                               "status <> 'cancelled' OR (cancel_reason IS NOT NULL AND cancelled_at IS NOT NULL)")
    op.drop_constraint('ck_alert_actions_type', 'alert_actions', type_='check')
    op.create_check_constraint('ck_alert_actions_type', 'alert_actions', NEW_ACTIONS)


def downgrade() -> None:
    op.drop_constraint('ck_alert_actions_type', 'alert_actions', type_='check')
    op.create_check_constraint('ck_alert_actions_type', 'alert_actions', OLD_ACTIONS)
    op.drop_constraint('ck_return_requests_cancel_reason', 'return_requests', type_='check')
    op.drop_constraint('ck_return_requests_status', 'return_requests', type_='check')
    op.create_check_constraint('ck_return_requests_status', 'return_requests', OLD_STATUSES)
    op.drop_column('return_requests', 'cancel_reason')
    op.drop_column('return_requests', 'cancelled_at')
    op.drop_column('return_requests', 'cancelled_by')
