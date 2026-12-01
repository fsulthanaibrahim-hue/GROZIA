"""Return and refund requests."""
from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, Numeric, String, Uuid
from sqlalchemy.orm import relationship

from app.db.base import Base
from app.models.common import _in, utcnow

# ----------------------------------------------------------------------------- returns, alerts, notifications

RETURN_STATUSES = ("pending_approval", "awaiting_information", "approved", "rejected", "completed", "cancelled")


RETURN_REASONS = ("damaged", "defective", "expired", "wrong_item", "quality", "not_needed", "other")


# Condition of the returned item. unopened goes back on the shelf when the refund is paid; opened, damaged and defective
# items are not resold. resellable / damaged are the two values used before the four conditions (kept for old rows).
ITEM_CONDITIONS = ("unopened", "opened", "damaged", "defective", "resellable")


RESTOCKABLE_CONDITIONS = ("unopened", "resellable")


class ReturnRequest(Base):
    """A cashier's request to return units of one bill line. Refund effects happen only on approval."""
    __tablename__ = "return_requests"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_return_requests_quantity"),
        CheckConstraint(_in("status", RETURN_STATUSES), name="ck_return_requests_status"),
        CheckConstraint(_in("reason", RETURN_REASONS), name="ck_return_requests_reason"),
        CheckConstraint(_in("item_condition", ITEM_CONDITIONS), name="ck_return_requests_condition"),
        CheckConstraint("requested_refund_method IS NULL OR requested_refund_method IN ('cash', 'card', 'upi')",
                        name="ck_return_requests_requested_refund_method"),
        CheckConstraint("refund_method IS NULL OR refund_method IN ('cash', 'card', 'upi')", name="ck_return_requests_refund_method"),
        CheckConstraint("status <> 'cancelled' OR (cancel_reason IS NOT NULL AND cancelled_at IS NOT NULL)",
                        name="ck_return_requests_cancel_reason"),
        Index("ix_return_requests_status_created", "status", "created_at"),
        Index("ix_return_requests_requester_created", "requested_by", "created_at"),  # a cashier's own list, newest first
    )
    id = Column(Integer, primary_key=True)
    bill_id = Column(Integer, ForeignKey("bills.id"), nullable=False, index=True)
    bill_item_id = Column(Integer, ForeignKey("bill_items.id"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    product_name = Column(String, nullable=False)          # snapshot from the bill line
    unit_price = Column(Numeric(10, 2), nullable=False)    # snapshot from the bill line
    purchased_quantity = Column(Integer, nullable=False)   # snapshot from the bill line
    quantity = Column(Integer, nullable=False)             # units to return
    refund_amount = Column(Numeric(12, 2), nullable=False)  # what the customer paid for these units (incl. GST)
    refund_tax = Column(Numeric(12, 2), nullable=False, default=0)  # GST contained in the refund
    reason = Column(String(20), nullable=False)
    description = Column(String(500), nullable=True)
    item_condition = Column(String(12), nullable=False, default="resellable")
    status = Column(String(24), nullable=False, default="pending_approval")
    requested_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    client_request_id = Column(Uuid, nullable=True, unique=True)  # duplicate-submission guard
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=True)
    decided_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_remarks = Column(String(500), nullable=True)
    requested_refund_method = Column(String(10), nullable=True)  # what the cashier proposed when asking
    refund_method = Column(String(10), nullable=True)
    refund_reference = Column(String(60), nullable=True)
    refunded_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    refunded_at = Column(DateTime(timezone=True), nullable=True, index=True)  # the refund counts in accounts on this date
    cancelled_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancel_reason = Column(String(500), nullable=True)  # required when cancelled (CHECK constraint)

    bill = relationship("Bill")
    bill_item = relationship("BillItem")
