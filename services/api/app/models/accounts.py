"""Expenses, cash movements and daily cash verification."""
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base
from app.models.common import utcnow

# ----------------------------------------------------------------------------- accounts

EXPENSE_CATEGORIES = ("rent", "salaries", "utilities", "transport", "maintenance", "marketing",
                      "supplies", "bank_charges", "taxes_fees", "other")


EXPENSE_PAYMENT_MODES = ("cash", "bank", "upi", "card")


class Expense(Base):
    """An operating expense (not stock purchases). Voided, never deleted, so the audit trail stays intact."""
    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_expenses_amount_positive"),
        CheckConstraint("category IN ('" + "','".join(EXPENSE_CATEGORIES) + "')", name="ck_expenses_category"),
        CheckConstraint("payment_mode IN ('" + "','".join(EXPENSE_PAYMENT_MODES) + "')", name="ck_expenses_payment_mode"),
    )
    id = Column(Integer, primary_key=True)
    expense_date = Column(Date, nullable=False, index=True)  # shop business date (IST)
    category = Column(String(30), nullable=False)
    description = Column(String(300), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    payment_mode = Column(String(10), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=True)
    voided_at = Column(DateTime(timezone=True), nullable=True)
    voided_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    void_reason = Column(String(300), nullable=True)


class CashMovement(Base):
    """Cash put into or taken out of the till that is not a sale or an expense (float top-up, bank deposit...)."""
    __tablename__ = "cash_movements"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_cash_movements_amount_positive"),
        CheckConstraint("direction IN ('in', 'out')", name="ck_cash_movements_direction"),
    )
    id = Column(Integer, primary_key=True)
    movement_date = Column(Date, nullable=False, index=True)
    direction = Column(String(3), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    reason = Column(String(300), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    voided_at = Column(DateTime(timezone=True), nullable=True)
    voided_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    void_reason = Column(String(300), nullable=True)


class CashVerification(Base):
    """End-of-day cash count. Figures are snapshotted when submitted.

    One current record per business date. A correction (Owner only) creates a new record
    and marks the old one superseded, so nothing is ever overwritten.
    """
    __tablename__ = "cash_verifications"
    __table_args__ = (
        Index("uq_cash_verifications_current_date", "business_date", unique=True, postgresql_where=text("is_current")),
        CheckConstraint("status IN ('matched', 'shortage', 'excess')", name="ck_cash_verifications_status"),
        CheckConstraint("actual_cash >= 0 AND opening_cash >= 0", name="ck_cash_verifications_non_negative"),
    )
    id = Column(Integer, primary_key=True)
    business_date = Column(Date, nullable=False, index=True)
    opening_cash = Column(Numeric(12, 2), nullable=False)
    cash_sales = Column(Numeric(12, 2), nullable=False)
    cash_refunds = Column(Numeric(12, 2), nullable=False)
    cash_inflows = Column(Numeric(12, 2), nullable=False)
    cash_outflows = Column(Numeric(12, 2), nullable=False)  # movements out
    cash_expenses = Column(Numeric(12, 2), nullable=False)  # expenses paid in cash
    expected_cash = Column(Numeric(12, 2), nullable=False)
    actual_cash = Column(Numeric(12, 2), nullable=False)
    difference = Column(Numeric(12, 2), nullable=False)
    status = Column(String(10), nullable=False)
    denominations = Column(JSONB, nullable=True)  # {"500": 4, "100": 7, ...} when counted note by note
    notes = Column(String(500), nullable=True)
    verified_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    verified_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    is_current = Column(Boolean, nullable=False, default=True, server_default=true())
    supersedes_id = Column(Integer, ForeignKey("cash_verifications.id"), nullable=True)
    correction_reason = Column(String(300), nullable=True)
