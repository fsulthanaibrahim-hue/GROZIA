"""Alert rules, alerts, recipients and their action history."""
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base
from app.models.common import _in, utcnow

ALERT_PRIORITIES = ("low", "normal", "high", "urgent")


ACTION_TYPES = ("submitted", "approved", "rejected", "info_requested", "info_provided", "resolved", "cancelled")


class AlertRule(Base):
    """When to raise an alert. Rules are matched by trigger event; conditions are simple and explicit."""
    __tablename__ = "alert_rules"
    __table_args__ = (CheckConstraint(_in("priority", ALERT_PRIORITIES), name="ck_alert_rules_priority"),)
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    description = Column(String(500), nullable=True)
    trigger_event = Column(String(60), nullable=False, index=True)
    alert_type = Column(String(40), nullable=False)
    conditions = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    priority = Column(String(10), nullable=False, default="normal")
    recipient_roles = Column(JSONB, nullable=False)  # e.g. ["Store Manager", "Owner"]
    is_active = Column(Boolean, nullable=False, default=True, server_default=true())
    is_system = Column(Boolean, nullable=False, default=False, server_default=text("false"))  # default rule: cannot be deleted
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=True)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(_in("priority", ALERT_PRIORITIES), name="ck_alerts_priority"),
        CheckConstraint("status IN ('pending_action', 'awaiting_information', 'resolved')", name="ck_alerts_status"),
        Index("ix_alerts_entity", "entity_type", "entity_id"),
    )
    id = Column(Integer, primary_key=True)
    rule_id = Column(Integer, ForeignKey("alert_rules.id"), nullable=True)
    alert_type = Column(String(40), nullable=False)
    title = Column(String(200), nullable=False)
    message = Column(String(500), nullable=True)
    priority = Column(String(10), nullable=False)
    status = Column(String(24), nullable=False, default="pending_action")
    resolution = Column(String(24), nullable=True)  # approved / rejected / cancelled
    entity_type = Column(String(40), nullable=False)
    entity_id = Column(Integer, nullable=False)
    bill_id = Column(Integer, ForeignKey("bills.id"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class AlertRecipient(Base):
    """Who an alert is for, and whether that person has read it (separate from the action status)."""
    __tablename__ = "alert_recipients"
    alert_id = Column(Integer, ForeignKey("alerts.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    read_at = Column(DateTime(timezone=True), nullable=True)


class AlertAction(Base):
    """Append-only history of every decision and response (a database trigger blocks UPDATE/DELETE)."""
    __tablename__ = "alert_actions"
    __table_args__ = (CheckConstraint(_in("action_type", ACTION_TYPES), name="ck_alert_actions_type"),)
    id = Column(Integer, primary_key=True)
    alert_id = Column(Integer, ForeignKey("alerts.id"), nullable=True, index=True)
    return_request_id = Column(Integer, ForeignKey("return_requests.id"), nullable=False, index=True)
    action_type = Column(String(20), nullable=False)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    actor_role = Column(String(30), nullable=False)
    remarks = Column(String(1000), nullable=True)
    previous_status = Column(String(24), nullable=True)
    new_status = Column(String(24), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
