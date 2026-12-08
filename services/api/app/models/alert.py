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
    UniqueConstraint,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base
from app.models.common import _in, utcnow

ALERT_PRIORITIES = ("low", "normal", "high", "urgent")
EXPIRY_LEVELS = ("expiry_2_days", "expiry_1_day", "expires_today", "expired")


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
        Index("ix_alerts_type_level", "alert_type", "alert_level"),
        UniqueConstraint("dedupe_key", name="uq_alerts_dedupe_key"),
        CheckConstraint("alert_level IS NULL OR alert_level IN ('expiry_2_days', 'expiry_1_day', 'expires_today', 'expired')",
                        name="ck_alerts_level"),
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
    # system alerts raised by a scheduled scan (expiry): one per batch + location + level + expiry date
    dedupe_key = Column(String(160), nullable=True)
    location_id = Column(Integer, ForeignKey("stock_locations.id"), nullable=True)
    alert_level = Column(String(20), nullable=True)
    details = Column(JSONB, nullable=True)


class AlertEmail(Base):
    """An alert emailed to one recipient (at most once: unique per alert and user)."""
    __tablename__ = "alert_emails"
    __table_args__ = (
        UniqueConstraint("alert_id", "user_id", name="uq_alert_emails_alert_user"),
        CheckConstraint("status IN ('queued', 'sending', 'sent', 'failed', 'skipped')", name="ck_alert_emails_status"),
    )
    id = Column(Integer, primary_key=True)
    alert_id = Column(Integer, ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    recipient = Column(String(254), nullable=False)
    status = Column(String(10), nullable=False, default="queued", server_default="queued")
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    message_id = Column(String(255), nullable=True)
    last_error = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now())
    sent_at = Column(DateTime(timezone=True), nullable=True)


class JobRun(Base):
    """One run of a background job (Celery Beat, a worker, or started by hand), with its result."""
    __tablename__ = "job_runs"
    __table_args__ = (
        CheckConstraint("trigger IN ('beat', 'manual', 'worker')", name="ck_job_runs_trigger"),
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="ck_job_runs_status"),
        Index("ix_job_runs_job_started", "job", "started_at"),
    )
    id = Column(Integer, primary_key=True)
    job = Column(String(60), nullable=False)
    trigger = Column(String(10), nullable=False)
    task_id = Column(String(80), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(10), nullable=False, default="running", server_default="running")
    result = Column(JSONB, nullable=True)
    error = Column(String(1000), nullable=True)
    started_by = Column(Integer, ForeignKey("users.id"), nullable=True)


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
