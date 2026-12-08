"""Cashier shifts: clock in with an opening float, clock out with a cash count."""
from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, Numeric, String, text

from app.db.base import Base
from app.models.common import utcnow


class CashierShift(Base):
    """One cashier's time at the till. The closing figures are a snapshot taken at clock-out and never edited after:
    expected cash = opening cash + cash kept on the shift's bills + cash paid towards customer accounts at the till
    - cash refunds paid out of the shift's drawer.
    Card and UPI are recorded separately and are never counted as cash in the drawer."""
    __tablename__ = "cashier_shifts"
    __table_args__ = (
        # one open shift per person at a time
        Index("uq_cashier_shifts_open_user", "user_id", unique=True, postgresql_where=text("status = 'open'")),
        Index("ix_cashier_shifts_user_opened", "user_id", "opened_at"),
        CheckConstraint("status IN ('open', 'closed')", name="ck_cashier_shifts_status"),
        CheckConstraint("opening_cash >= 0 AND (closing_cash IS NULL OR closing_cash >= 0)", name="ck_cashier_shifts_cash"),
        CheckConstraint("status <> 'closed' OR (closed_at IS NOT NULL AND closing_cash IS NOT NULL AND expected_cash IS NOT NULL "
                        "AND cash_difference IS NOT NULL)", name="ck_cashier_shifts_closed"),
        CheckConstraint("closed_at IS NULL OR closed_at >= opened_at", name="ck_cashier_shifts_times"),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(String(8), nullable=False, default="open")
    opened_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    opening_cash = Column(Numeric(12, 2), nullable=False)
    opening_note = Column(String(300), nullable=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)
    closed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    closing_cash = Column(Numeric(12, 2), nullable=True)      # counted in the drawer at clock-out
    closing_note = Column(String(500), nullable=True)
    # snapshot at clock-out
    bills_count = Column(Integer, nullable=True)
    cash_sales = Column(Numeric(12, 2), nullable=True)
    upi_sales = Column(Numeric(12, 2), nullable=True)
    card_sales = Column(Numeric(12, 2), nullable=True)
    cash_refunds = Column(Numeric(12, 2), nullable=True)
    cash_receipts = Column(Numeric(12, 2), nullable=True)    # cash paid towards customer accounts at the till
    expected_cash = Column(Numeric(12, 2), nullable=True)
    cash_difference = Column(Numeric(12, 2), nullable=True)   # closing - expected: negative = short, positive = excess
