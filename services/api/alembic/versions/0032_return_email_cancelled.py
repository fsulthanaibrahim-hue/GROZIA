"""return emails: a "cancelled" email

A customer is told when their pending (or approved, not yet refunded) return is cancelled. Only the allowed values of
return_emails.kind widen; no row changes. Applied before the code that sends it, so the running API (which reloads on
every file change) never writes a value the database would refuse.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-04 10:00:00

"""
from typing import Sequence, Union

from alembic import op

revision: str = '0032'
down_revision: Union[str, Sequence[str], None] = '0031'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint('ck_return_emails_kind', 'return_emails', type_='check')
    op.create_check_constraint('ck_return_emails_kind', 'return_emails',
                               "kind IN ('submitted', 'approved', 'rejected', 'refund_completed', 'cancelled')")


def downgrade() -> None:
    op.execute("DELETE FROM return_emails WHERE kind = 'cancelled'")
    op.drop_constraint('ck_return_emails_kind', 'return_emails', type_='check')
    op.create_check_constraint('ck_return_emails_kind', 'return_emails',
                               "kind IN ('submitted', 'approved', 'rejected', 'refund_completed')")
