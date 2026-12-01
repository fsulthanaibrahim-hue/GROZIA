"""In-app notifications."""
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String

from app.db.base import Base
from app.models.common import utcnow


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_unread", "user_id", "read_at", "created_at"),
                      Index("ix_notifications_user_created", "user_id", "created_at"))  # all notifications, newest first
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(40), nullable=False)
    title = Column(String(200), nullable=False)
    body = Column(String(500), nullable=True)
    link = Column(String(200), nullable=True)
    priority = Column(String(10), nullable=False, default="normal")
    alert_id = Column(Integer, ForeignKey("alerts.id", ondelete="SET NULL"), nullable=True)
    return_request_id = Column(Integer, ForeignKey("return_requests.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    read_at = Column(DateTime(timezone=True), nullable=True)
