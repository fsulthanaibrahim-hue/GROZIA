"""Vendors (suppliers), their purchase invoices and payments, and damaged-stock reports.

Money owed to a vendor is never edited by hand: it follows the documents (opening balance, purchase invoices, payments)
and each document is posted to the ledger once (models.ledger). Damaged stock leaves inventory only when the Owner
approves the report, through one stock-ledger entry, and its value is written off in the same transaction."""
from sqlalchemy import (Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, SmallInteger, String, UniqueConstraint, Uuid,
                        func, text)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base
from app.models.common import _in, utcnow

SUPPLIER_PAYMENT_METHODS = ("cash", "bank", "upi", "card", "cheque")
DAMAGE_REASONS = ("accidental_breakage", "spoiled", "storage_damage", "handling_damage", "leakage", "expired", "other")
DAMAGE_STATUSES = ("pending", "approved", "rejected")
RECOVERY_TYPES = ("own_loss", "vendor_replacement", "vendor_compensation")
RECOVERY_KINDS = ("replacement", "compensation")
COMPENSATION_METHODS = ("cash", "bank", "upi", "credit_note")


class Vendor(Base):
    __tablename__ = "vendors"
    __table_args__ = (
        Index("uq_vendors_name", func.lower(text("company_name")), unique=True),
        Index("uq_vendors_gstin", "gstin", unique=True, postgresql_where=text("gstin IS NOT NULL")),
        CheckConstraint("credit_limit IS NULL OR credit_limit >= 0", name="ck_vendors_credit_limit"),
        CheckConstraint("opening_balance >= 0", name="ck_vendors_opening_balance"),
        CheckConstraint("payment_terms_days IS NULL OR (payment_terms_days >= 0 AND payment_terms_days <= 365)", name="ck_vendors_terms"),
    )
    id = Column(Integer, primary_key=True)
    company_name = Column(String(120), nullable=False)
    logo_url = Column(String(2048), nullable=True)
    registration_number = Column(String(40), nullable=True)
    gstin = Column(String(15), nullable=True)
    phone = Column(String(15), nullable=True)        # mobile (10 digits) or landline with its STD code (11 digits, 0...)
    email = Column(String(120), nullable=True)
    address = Column(String(300), nullable=True)
    salesperson_name = Column(String(80), nullable=True)
    salesperson_phone = Column(String(15), nullable=True)
    salesperson_email = Column(String(120), nullable=True)
    alternative_contact = Column(String(120), nullable=True)
    bank_account_name = Column(String(80), nullable=True)
    bank_account_number = Column(String(30), nullable=True)
    bank_ifsc = Column(String(11), nullable=True)
    bank_name = Column(String(80), nullable=True)
    upi_id = Column(String(60), nullable=True)
    categories = Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    payment_terms_days = Column(Integer, nullable=True)       # invoice due date = invoice date + terms
    credit_limit = Column(Numeric(12, 2), nullable=True)
    opening_balance = Column(Numeric(12, 2), nullable=False, default=0, server_default=text("0"))  # owed when added (Owner)
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    notes = Column(String(1000), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=True)


class PurchaseInvoice(Base):
    """A vendor's invoice for goods already received into stock (each line names the received batch)."""
    __tablename__ = "purchase_invoices"
    __table_args__ = (
        Index("uq_purchase_invoices_number", "vendor_id", func.lower(text("invoice_number")), unique=True),
        CheckConstraint("taxable_total >= 0 AND tax_total >= 0 AND total = taxable_total + tax_total", name="ck_purchase_invoices_totals"),
        CheckConstraint("due_date IS NULL OR due_date >= invoice_date", name="ck_purchase_invoices_due"),
        CheckConstraint("status IN ('posted', 'cancelled')", name="ck_purchase_invoices_status"),
        CheckConstraint("purchase_type IN ('cash', 'credit')", name="ck_purchase_invoices_type"),
        CheckConstraint("tax_treatment IN ('intra_state', 'inter_state', 'unknown')", name="ck_purchase_invoices_treatment"),
        CheckConstraint("cgst + sgst + igst = tax_total OR tax_treatment = 'unknown'", name="ck_purchase_invoices_tax_split"),
        CheckConstraint("status <> 'cancelled' OR (cancelled_at IS NOT NULL AND cancelled_by IS NOT NULL AND cancel_reason IS NOT NULL)",
                        name="ck_purchase_invoices_cancelled"),
    )
    id = Column(Integer, primary_key=True)
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=False, index=True)
    invoice_number = Column(String(40), nullable=False)
    invoice_date = Column(Date, nullable=False)
    due_date = Column(Date, nullable=True)
    taxable_total = Column(Numeric(12, 2), nullable=False)
    tax_total = Column(Numeric(12, 2), nullable=False)
    total = Column(Numeric(12, 2), nullable=False)
    notes = Column(String(500), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    client_request_id = Column(Uuid, nullable=True, unique=True)
    # cash purchase: paid in full when recorded (invoice + payment saved together); credit purchase: paid later (or partly now)
    purchase_type = Column(String(6), nullable=False, default="credit", server_default="credit")
    # GST split: same state as the shop (CGST + SGST, half each) or another state (IGST); unknown when a GSTIN is missing
    tax_treatment = Column(String(12), nullable=False, default="unknown", server_default="unknown")
    cgst = Column(Numeric(12, 2), nullable=False, default=0, server_default=text("0"))
    sgst = Column(Numeric(12, 2), nullable=False, default=0, server_default=text("0"))
    igst = Column(Numeric(12, 2), nullable=False, default=0, server_default=text("0"))
    # posted invoices are never edited; a wrong one is cancelled (its ledger entry reversed) and recorded again
    status = Column(String(10), nullable=False, default="posted", server_default="posted")
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    cancel_reason = Column(String(300), nullable=True)


class PurchaseInvoiceLine(Base):
    __tablename__ = "purchase_invoice_lines"
    __table_args__ = (
        Index("ix_purchase_invoice_lines_batch", "batch_id"),   # a delivery can be invoiced in parts (never beyond what was received)
        CheckConstraint("quantity > 0 AND unit_cost >= 0 AND taxable >= 0 AND tax >= 0", name="ck_purchase_invoice_lines_amounts"),
        CheckConstraint("gst_rate IS NULL OR (gst_rate >= 0 AND gst_rate <= 100)", name="ck_purchase_invoice_lines_gst"),
    )
    id = Column(Integer, primary_key=True)
    invoice_id = Column(Integer, ForeignKey("purchase_invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("stock_batches.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_cost = Column(Numeric(10, 2), nullable=False)     # excluding GST, as invoiced
    gst_rate = Column(Numeric(5, 2), nullable=True)
    taxable = Column(Numeric(12, 2), nullable=False)
    tax = Column(Numeric(12, 2), nullable=False)


class SupplierPayment(Base):
    __tablename__ = "supplier_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_supplier_payments_amount"),
        CheckConstraint(_in("method", SUPPLIER_PAYMENT_METHODS), name="ck_supplier_payments_method"),
    )
    id = Column(Integer, primary_key=True)
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=False, index=True)
    payment_date = Column(Date, nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    method = Column(String(10), nullable=False)
    reference = Column(String(60), nullable=True)
    notes = Column(String(300), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    client_request_id = Column(Uuid, nullable=True, unique=True)
    # a wrong payment is voided (its ledger entry reversed, kept in the history), never deleted or edited
    voided_at = Column(DateTime(timezone=True), nullable=True)
    voided_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    void_reason = Column(String(300), nullable=True)


class SupplierPaymentAllocation(Base):
    """How much of a payment settles which invoice (the opening balance has invoice_id NULL)."""
    __tablename__ = "supplier_payment_allocations"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_supplier_payment_allocations_amount"),)
    id = Column(Integer, primary_key=True)
    payment_id = Column(Integer, ForeignKey("supplier_payments.id", ondelete="CASCADE"), nullable=False, index=True)
    invoice_id = Column(Integer, ForeignKey("purchase_invoices.id"), nullable=True, index=True)
    amount = Column(Numeric(12, 2), nullable=False)


class DamageReport(Base):
    """Stock damaged after it was accepted into inventory (internal damage). Reported by a Manager / Owner; only the
    Owner approves; approval removes the units once (movement_id) and writes off their cost in the ledger."""
    __tablename__ = "damage_reports"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_damage_reports_quantity"),
        CheckConstraint(_in("reason", DAMAGE_REASONS), name="ck_damage_reports_reason"),
        CheckConstraint(_in("status", DAMAGE_STATUSES), name="ck_damage_reports_status"),
        CheckConstraint("status = 'pending' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)", name="ck_damage_reports_decided"),
        CheckConstraint("status <> 'rejected' OR decision_note IS NOT NULL", name="ck_damage_reports_rejected"),
        CheckConstraint("status <> 'approved' OR movement_id IS NOT NULL", name="ck_damage_reports_moved"),
        Index("ix_damage_reports_status_reported", "status", "reported_at"),
        CheckConstraint(_in("recovery_type", RECOVERY_TYPES), name="ck_damage_reports_recovery_type"),
        CheckConstraint("recovery_type = 'own_loss' OR vendor_id IS NOT NULL", name="ck_damage_reports_vendor"),
        CheckConstraint("(expected_quantity IS NULL OR expected_quantity > 0) AND (expected_amount IS NULL OR expected_amount >= 0)",
                        name="ck_damage_reports_expected"),
        CheckConstraint("(unit_price IS NULL OR unit_price >= 0) AND (cost_value IS NULL OR cost_value >= 0)", name="ck_damage_reports_values"),
        UniqueConstraint("client_request_id", "line_no", name="uq_damage_reports_request_line"),
    )
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("stock_batches.id"), nullable=True)
    location_id = Column(Integer, ForeignKey("stock_locations.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_cost = Column(Numeric(10, 2), nullable=True)      # at report time: the batch's cost, else the product's (NULL = unknown)
    reason = Column(String(30), nullable=False)
    description = Column(String(500), nullable=True)
    status = Column(String(10), nullable=False, default="pending")
    reported_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    reported_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    decided_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(String(500), nullable=True)
    movement_id = Column(Integer, ForeignKey("stock_movements.id"), nullable=True, unique=True)
    unit_price = Column(Numeric(10, 2), nullable=True)     # selling price per unit when reported: potential sales value only
    cost_value = Column(Numeric(12, 2), nullable=True)     # purchase cost written off in the ledger (NULL = not written off yet)
    recovery_type = Column(String(25), nullable=False, default="own_loss", server_default="own_loss")
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=True, index=True)
    expected_quantity = Column(Integer, nullable=True)     # vendor replacement: units the vendor is expected to replace
    expected_amount = Column(Numeric(12, 2), nullable=True)  # vendor compensation: amount the vendor is expected to pay
    client_request_id = Column(Uuid, nullable=True)        # one submission (with line_no) is saved once
    line_no = Column(SmallInteger, nullable=True)


class DamageRecovery(Base):
    """What was actually received back for a damage report: replacement goods (into stock, as a batch at the damaged
    units' cost) or money / a supplier credit note. Posted to the ledger once; pending recovery is never stored here."""
    __tablename__ = "damage_recoveries"
    __table_args__ = (
        CheckConstraint(_in("kind", RECOVERY_KINDS), name="ck_damage_recoveries_kind"),
        CheckConstraint("amount >= 0", name="ck_damage_recoveries_amount"),
        CheckConstraint("kind <> 'replacement' OR (quantity > 0 AND batch_id IS NOT NULL AND movement_id IS NOT NULL)",
                        name="ck_damage_recoveries_replacement"),
        CheckConstraint("kind <> 'compensation' OR (amount > 0 AND method IN ('cash', 'bank', 'upi', 'credit_note'))",
                        name="ck_damage_recoveries_compensation"),
    )
    id = Column(Integer, primary_key=True)
    damage_id = Column(Integer, ForeignKey("damage_reports.id"), nullable=False, index=True)
    kind = Column(String(15), nullable=False)
    quantity = Column(Integer, nullable=True)
    amount = Column(Numeric(12, 2), nullable=False)        # value recovered (replacement: units x the damaged units' cost)
    method = Column(String(15), nullable=True)
    reference = Column(String(80), nullable=True)
    note = Column(String(300), nullable=True)
    received_on = Column(Date, nullable=False)
    batch_id = Column(Integer, ForeignKey("stock_batches.id"), nullable=True)
    movement_id = Column(Integer, ForeignKey("stock_movements.id"), nullable=True, unique=True)
    recorded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    recorded_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    client_request_id = Column(Uuid, nullable=True, unique=True)
