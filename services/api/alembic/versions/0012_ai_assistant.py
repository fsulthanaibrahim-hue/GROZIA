"""ai assistant

The universal GROZIA AI Assistant keeps its conversations in the existing AI tables; only one CHECK constraint is
widened (no data changes):
  ai_conversations.topic   also accepts 'assistant' (the universal assistant's own question threads)

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-25 14:00:00

"""
from typing import Sequence, Union

from alembic import op

revision: str = '0012'
down_revision: Union[str, Sequence[str], None] = '0011'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint('ck_ai_conversations_topic', 'ai_conversations', type_='check')
    op.create_check_constraint('ck_ai_conversations_topic', 'ai_conversations',
                               "topic IN ('business', 'inventory', 'finance', 'assistant')")


def downgrade() -> None:
    op.execute("DELETE FROM ai_conversations WHERE topic = 'assistant'")
    op.drop_constraint('ck_ai_conversations_topic', 'ai_conversations', type_='check')
    op.create_check_constraint('ck_ai_conversations_topic', 'ai_conversations', "topic IN ('business', 'inventory', 'finance')")
