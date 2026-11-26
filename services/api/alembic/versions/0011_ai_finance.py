"""ai financial insights

AI Financial Insights reuse the existing AI tables; only two CHECK constraints are widened (no data changes):
  ai_insight_reports.period   also accepts 'finance' (an analysis written for an exact date range in Accounts)
  ai_conversations.topic      also accepts 'finance' (the Accounts assistant's own question threads)

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-25 10:00:00

"""
from typing import Sequence, Union

from alembic import op

revision: str = '0011'
down_revision: Union[str, Sequence[str], None] = '0010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint('ck_ai_insight_reports_period', 'ai_insight_reports', type_='check')
    op.create_check_constraint('ck_ai_insight_reports_period', 'ai_insight_reports',
                               "period IN ('today', 'week', 'month', 'last_30_days', 'finance')")
    op.drop_constraint('ck_ai_conversations_topic', 'ai_conversations', type_='check')
    op.create_check_constraint('ck_ai_conversations_topic', 'ai_conversations', "topic IN ('business', 'inventory', 'finance')")


def downgrade() -> None:
    op.execute("DELETE FROM ai_insight_reports WHERE period = 'finance'")
    op.execute("DELETE FROM ai_conversations WHERE topic = 'finance'")
    op.drop_constraint('ck_ai_conversations_topic', 'ai_conversations', type_='check')
    op.create_check_constraint('ck_ai_conversations_topic', 'ai_conversations', "topic IN ('business', 'inventory')")
    op.drop_constraint('ck_ai_insight_reports_period', 'ai_insight_reports', type_='check')
    op.create_check_constraint('ck_ai_insight_reports_period', 'ai_insight_reports',
                               "period IN ('today', 'week', 'month', 'last_30_days')")
