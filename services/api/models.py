from sqlalchemy import (Column, Integer, String, DateTime, Date, ForeignKey, Numeric, UniqueConstraint, Index,
                        CheckConstraint, Uuid, Boolean, Text, func, true, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from database import Base
from datetime import datetime, timezone


def utcnow():
    return datetime.now(timezone.utc)


def utcnow_naive():
    """Current UTC time without tzinfo, for the older columns stored as naive UTC (replaces deprecated datetime.utcnow)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    role = Column(String, nullable=False)

class AuditLog(Base):
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True, index=True)
    user_email = Column(String, nullable=False)
    action = Column(String, nullable=False)
    details = Column(String, nullable=True)
    created_at = Column(DateTime, default=utcnow_naive)

class Product(Base):
    __tablename__ = "products"
    __table_args__ = (CheckConstraint("gst_rate >= 0 AND gst_rate <= 100", name="ck_products_gst_rate"),
                      CheckConstraint("cost_price >= 0", name="ck_products_cost_price"),
                      CheckConstraint("lead_time_days >= 0 AND lead_time_days <= 365", name="ck_products_lead_time"),
                      # Billing catalogue: products on sale, by name, optionally one category (and its chip counts).
                      Index("ix_products_active_name", "is_active", "name"),
                      Index("ix_products_category", "category"))
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    category = Column(String, nullable=False)
    price = Column(Numeric(10, 2), nullable=False)
    reorder_level = Column(Integer, default=10)
    # GST % included in the selling price (prices are GST-inclusive). NULL = not configured.
    gst_rate = Column(Numeric(5, 2), nullable=True)
    # Soft delete: bills, complaints and sales reference products, so they are deactivated, never removed.
    is_active = Column(Boolean, nullable=False, default=True, server_default=true())
    # Purchase cost per unit (what the shop pays), used for cost of goods sold. NULL = not recorded yet.
    cost_price = Column(Numeric(10, 2), nullable=True)
    # Units on hand. NULL = stock has never been counted for this product (unknown, never assumed to be 0).
    # Changed only through stock_movements (counts, goods received, adjustments, sales, refunded returns).
    stock_quantity = Column(Integer, nullable=True)
    # Days from placing an order to the goods arriving, if the shop records it. Used to size reorder suggestions.
    lead_time_days = Column(Integer, nullable=True)
    # When the product was added. NULL for products created before this was recorded.
    created_at = Column(DateTime(timezone=True), nullable=True, default=utcnow)


STOCK_MOVEMENT_TYPES = ("count", "received", "adjustment", "sale", "return")


class StockMovement(Base):
    """The stock ledger: every change of a product's units on hand, with who, why and the resulting quantity.

    count       a physical count sets the quantity (the first count starts tracking the product)
    received    goods delivered to the shop (+)
    adjustment  damage, expiry, theft or a correction (+/-), reason required
    sale        units sold on a paid bill (-), written by checkout
    return      resellable units back on the shelf when a refund is paid (+)
    Rows are never edited or deleted; a mistake is corrected with a new adjustment or count."""
    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("movement_type IN ('count', 'received', 'adjustment', 'sale', 'return')", name="ck_stock_movements_type"),
        Index("ix_stock_movements_product_created", "product_id", "created_at"),
    )
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    movement_type = Column(String(12), nullable=False)
    quantity_change = Column(Integer, nullable=False)       # signed; for a count, the difference from the previous quantity
    quantity_after = Column(Integer, nullable=False)
    reason = Column(String(300), nullable=True)
    reference = Column(String(60), nullable=True)           # e.g. supplier invoice / delivery note number
    bill_id = Column(Integer, ForeignKey("bills.id"), nullable=True, index=True)
    return_request_id = Column(Integer, ForeignKey("return_requests.id"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    client_request_id = Column(Uuid, nullable=True, unique=True)  # duplicate-submission guard
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

class Customer(Base):
    __tablename__ = "customers"
    # Phone is the unique customer identifier for billing. NULL is allowed so
    # older credit-only customers (created before phone numbers) stay valid;
    # Postgres unique indexes permit many NULLs.
    __table_args__ = (Index("uq_customers_phone", "phone", unique=True),
                      Index("ix_customers_name", "name"))  # credit accounts list is sorted by name
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    credit_limit = Column(Numeric(10, 2), default=0)
    phone = Column(String(15), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, server_default=func.now())

class Invoice(Base):
    __tablename__ = "invoices"
    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id"))
    amount = Column(Numeric(10, 2), nullable=False)
    due_date = Column(DateTime, nullable=False)
    status = Column(String, default="open")

class Complaint(Base):
    __tablename__ = "complaints"
    __table_args__ = (Index("ix_complaints_status", "status"),)  # status filter and per-status counts
    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    customer_name = Column(String, nullable=False)
    category = Column(String, nullable=False)
    description = Column(String, nullable=False)
    status = Column(String, default="open")
    created_at = Column(DateTime, default=utcnow_naive)

class Sale(Base):
    __tablename__ = "sales"
    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    total = Column(Numeric(10, 2), nullable=False)
    created_at = Column(DateTime, default=utcnow_naive)


class UserPage(Base):
    __tablename__ = "user_pages"
    __table_args__ = (UniqueConstraint("user_id", "page", name="uq_user_page"),)
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    page = Column(String, nullable=False)


class Bill(Base):
    """One checkout at the till. Amounts are computed server-side from product prices."""
    __tablename__ = "bills"
    # Discounts are never negative and never more than the bill; enforced here as well as in the API.
    __table_args__ = (
        CheckConstraint("subtotal >= 0 AND bill_discount >= 0 AND discount_total >= 0 AND total >= 0",
                        name="ck_bills_amounts_not_negative"),
        CheckConstraint("discount_total <= subtotal", name="ck_bills_discount_within_subtotal"),
    )
    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False, index=True)
    cashier_email = Column(String, nullable=False)
    subtotal = Column(Numeric(12, 2), nullable=False)        # sum of qty * unit price
    discount_total = Column(Numeric(12, 2), nullable=False)  # line discounts + bill discount
    bill_discount = Column(Numeric(12, 2), nullable=False, default=0)
    total = Column(Numeric(12, 2), nullable=False)
    payment_method = Column(String(10), nullable=False, default="cash")
    # A bill is only created after the cashier confirms payment, so every bill is "paid".
    payment_status = Column(String(12), nullable=False, default="paid", server_default="paid")
    amount_tendered = Column(Numeric(12, 2), nullable=True)   # cash handed over (cash payments)
    payment_reference = Column(String(60), nullable=True)     # card/UPI transaction reference
    # Generated by the till for each payment attempt; a retried or double-clicked
    # submission returns the existing bill instead of creating a second one.
    client_txn_id = Column(Uuid, nullable=True, unique=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    customer = relationship("Customer")
    items = relationship("BillItem", back_populates="bill", cascade="all, delete-orphan", order_by="BillItem.id")


class BillItem(Base):
    """A line on a bill. Name and price are snapshotted so history stays accurate if a product changes."""
    __tablename__ = "bill_items"
    __table_args__ = (CheckConstraint("returned_quantity >= 0 AND returned_quantity <= quantity",
                                      name="ck_bill_items_returned_quantity"),
                      CheckConstraint("discount >= 0 AND discount <= unit_price * quantity AND line_total >= 0",
                                      name="ck_bill_items_discount"))
    id = Column(Integer, primary_key=True, index=True)
    bill_id = Column(Integer, ForeignKey("bills.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    product_name = Column(String, nullable=False)
    unit_price = Column(Numeric(10, 2), nullable=False)
    quantity = Column(Integer, nullable=False)
    discount = Column(Numeric(12, 2), nullable=False, default=0)
    line_total = Column(Numeric(12, 2), nullable=False)
    # GST snapshot at sale time. tax_amount is the GST contained in this line after
    # its share of the bill discount. NULL when the product had no GST rate.
    gst_rate = Column(Numeric(5, 2), nullable=True)
    tax_amount = Column(Numeric(12, 2), nullable=True)
    # Purchase cost per unit at the time of sale (snapshot of products.cost_price). NULL = cost unknown.
    unit_cost = Column(Numeric(10, 2), nullable=True)
    # Units already returned (approved returns). The CHECK makes over-returning impossible.
    returned_quantity = Column(Integer, nullable=False, default=0, server_default="0")

    bill = relationship("Bill", back_populates="items")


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


# ----------------------------------------------------------------------------- returns, alerts, notifications

RETURN_STATUSES = ("pending_approval", "awaiting_information", "approved", "rejected", "completed")
RETURN_REASONS = ("damaged", "defective", "expired", "wrong_item", "quality", "not_needed", "other")
ALERT_PRIORITIES = ("low", "normal", "high", "urgent")
ACTION_TYPES = ("submitted", "approved", "rejected", "info_requested", "info_provided", "resolved")


def _in(col: str, values) -> str:
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class ReturnRequest(Base):
    """A cashier's request to return units of one bill line. Refund effects happen only on approval."""
    __tablename__ = "return_requests"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_return_requests_quantity"),
        CheckConstraint(_in("status", RETURN_STATUSES), name="ck_return_requests_status"),
        CheckConstraint(_in("reason", RETURN_REASONS), name="ck_return_requests_reason"),
        CheckConstraint("item_condition IN ('resellable', 'damaged')", name="ck_return_requests_condition"),
        CheckConstraint("refund_method IS NULL OR refund_method IN ('cash', 'card', 'upi')", name="ck_return_requests_refund_method"),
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
    refund_method = Column(String(10), nullable=True)
    refund_reference = Column(String(60), nullable=True)
    refunded_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    refunded_at = Column(DateTime(timezone=True), nullable=True, index=True)  # the refund counts in accounts on this date

    bill = relationship("Bill")
    bill_item = relationship("BillItem")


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
    resolution = Column(String(24), nullable=True)  # approved / rejected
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
