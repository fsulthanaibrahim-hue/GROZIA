"""AI conversations, messages and stored insight reports."""
from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base
from app.models.common import _in, utcnow

# ============================================================================ AI Business Insights

AI_PERIODS = ("today", "week", "month", "last_30_days")


# "finance": AI Financial Insights in Accounts, written for an exact date range (date_from..date_to).
AI_REPORT_KINDS = AI_PERIODS + ("finance",)


class AIInsightReport(Base):
    """An AI-written analysis of the figures for one period, kept so it is not regenerated (and paid for) while the
    underlying data is unchanged. `data_fingerprint` is a hash of the exact figures the model was given."""
    __tablename__ = "ai_insight_reports"
    __table_args__ = (
        CheckConstraint(_in("period", AI_REPORT_KINDS), name="ck_ai_insight_reports_period"),
        Index("ix_ai_insight_reports_lookup", "period", "include_profit", "created_at"),
    )
    id = Column(Integer, primary_key=True)
    period = Column(String(20), nullable=False)
    date_from = Column(Date, nullable=False)
    date_to = Column(Date, nullable=False)
    include_profit = Column(Boolean, nullable=False)        # written from figures that included profit/cost data
    data_fingerprint = Column(String(64), nullable=False)
    content = Column(JSONB, nullable=False)                 # headline, insights, recommendations, data gaps
    model = Column(String(60), nullable=False)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIConversation(Base):
    """An "Ask AI" thread. Only its owner can read it."""
    __tablename__ = "ai_conversations"
    __table_args__ = (Index("ix_ai_conversations_user_updated", "user_id", "updated_at"),
                      CheckConstraint("topic IN ('business', 'inventory', 'finance', 'assistant')", name="ck_ai_conversations_topic"))
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # Which assistant the thread belongs to: the dashboard's business assistant, the Inventory assistant, the
    # Accounts (finance) assistant or the universal GROZIA AI Assistant.
    topic = Column(String(20), nullable=False, default="business", server_default="business")
    title = Column(String(200), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIMessage(Base):
    """One question or answer. `tools` records which read-only data lookups the answer used (name + inputs)."""
    __tablename__ = "ai_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_ai_messages_role"),
        Index("ix_ai_messages_conversation", "conversation_id", "id"),
        Index("ix_ai_messages_user_created", "user_id", "created_at"),
    )
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(10), nullable=False)
    content = Column(Text, nullable=False)
    tools = Column(JSONB, nullable=True)
    status = Column(String(20), nullable=False, default="ok")   # ok | error | refused
    model = Column(String(60), nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
