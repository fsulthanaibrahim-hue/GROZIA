"""Staff accounts, their assigned pages, the audit log and the business settings."""
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    false,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base
from app.models.common import utcnow, utcnow_naive


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('Owner', 'Store Manager', 'Accountant', 'Cashier')", name="ck_users_role"),
        CheckConstraint("is_active OR deactivated_at IS NOT NULL", name="ck_users_deactivation"),
        CheckConstraint("ui_theme IN ('light', 'dark')", name="ck_users_ui_theme"),
    )
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)  # bcrypt; never returned by any API
    role = Column(String, nullable=False)
    full_name = Column(String(120), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default=true())
    email_expiry_alerts = Column(Boolean, nullable=False, default=False, server_default=false())  # opt-in: expiry alerts by email
    ui_theme = Column(String(10), nullable=False, default="light", server_default="light")  # this person's Light/Dark choice
    created_at = Column(DateTime(timezone=True), nullable=True, default=utcnow)  # NULL: created before this was recorded
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    # Bumped by a password reset or deactivation: every session token issued before it stops working.
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
    deactivated_at = Column(DateTime(timezone=True), nullable=True)
    deactivated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    deactivation_reason = Column(String(300), nullable=True)


# one login per address, whatever its capitalisation
Index("uq_users_email_lower", func.lower(User.email), unique=True)


class AuditLog(Base):
    """Who did what. Written by the backend in the same transaction as the change; never updated or deleted (a database
    trigger refuses UPDATE and DELETE). user_id, role and module are filled in automatically when not given (see
    app.services.audit), so every older call site records them too."""
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_created", "created_at"),
        Index("ix_audit_log_module_created", "module", "created_at"),
        Index("ix_audit_log_user_created", "user_email", "created_at"),
    )
    id = Column(Integer, primary_key=True, index=True)
    user_email = Column(String, nullable=False)
    action = Column(String, nullable=False)
    details = Column(String, nullable=True)
    created_at = Column(DateTime, default=utcnow_naive)  # UTC, without time zone (older column)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    role = Column(String(30), nullable=True)            # the role at the time of the action
    module = Column(String(30), nullable=True)
    entity_type = Column(String(40), nullable=True)
    entity_id = Column(String(40), nullable=True)
    old_value = Column(JSONB, nullable=True)
    new_value = Column(JSONB, nullable=True)
    reason = Column(String(500), nullable=True)


class UserPage(Base):
    __tablename__ = "user_pages"
    __table_args__ = (UniqueConstraint("user_id", "page", name="uq_user_page"),)
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    page = Column(String, nullable=False)


class BusinessSettings(Base):
    """The shop's settings, one row (id = 1). Each section is validated by app.schemas.settings before it is saved;
    an empty section means the defaults (and the SHOP_* variables for the profile) apply."""
    __tablename__ = "business_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_business_settings_single_row"),)
    id = Column(Integer, primary_key=True, default=1)
    profile = Column(JSONB, nullable=False, default=dict, server_default="{}")
    hours = Column(JSONB, nullable=False, default=dict, server_default="{}")
    tax = Column(JSONB, nullable=False, default=dict, server_default="{}")
    invoice = Column(JSONB, nullable=False, default=dict, server_default="{}")
    payments = Column(JSONB, nullable=False, default=dict, server_default="{}")
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=utcnow)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
