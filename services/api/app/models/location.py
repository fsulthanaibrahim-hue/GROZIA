"""Stock locations (the Store floor and the Godown), Godown stock on hand, and stock transfers between locations.

Where stock lives:
  Store (id 1)   the shop floor. Its on-hand quantity is products.stock_quantity, as it always was: billing, returns,
                 counts and the expiry views keep working on it unchanged. NULL = never counted.
  Godown (id 2)  the storeroom. Its on-hand quantity is a location_stock row (no row = 0 units).
Batches (stock_batches.location_id) and ledger entries (stock_movements.location_id) belong to one location, so Store
and Godown quantities are never added together.

A transfer moves units between two locations in steps: requested (Manager / Owner) -> approved or rejected (Owner only)
-> dispatched (units leave the source: one transfer_out ledger entry per line) -> received (accepted units arrive: one
transfer_in entry; damaged and missing units are recorded on the line). Each step changes the status exactly once, under
a row lock, so a repeated click cannot dispatch or receive twice."""
from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Uuid, text

from app.db.base import Base
from app.models.common import _in, utcnow

STORE_ID, GODOWN_ID = 1, 2

TRANSFER_STATUSES = ("pending_approval", "approved", "rejected", "in_transit", "received", "partially_received", "cancelled")


class StockLocation(Base):
    __tablename__ = "stock_locations"
    id = Column(Integer, primary_key=True)
    code = Column(String(20), nullable=False, unique=True)     # STORE / GODOWN
    name = Column(String(60), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, server_default=text("now()"))


class LocationStock(Base):
    """Units on hand at a location other than the Store (the Store's are products.stock_quantity)."""
    __tablename__ = "location_stock"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_location_stock_quantity"),
        CheckConstraint(f"location_id <> {STORE_ID}", name="ck_location_stock_not_store"),
    )
    product_id = Column(Integer, ForeignKey("products.id"), primary_key=True)
    location_id = Column(Integer, ForeignKey("stock_locations.id"), primary_key=True, index=True)
    quantity = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), nullable=True)


class StockTransfer(Base):
    __tablename__ = "stock_transfers"
    __table_args__ = (
        CheckConstraint("from_location_id <> to_location_id", name="ck_stock_transfers_locations"),
        CheckConstraint(_in("status", TRANSFER_STATUSES), name="ck_stock_transfers_status"),
        CheckConstraint("status <> 'rejected' OR (decided_by IS NOT NULL AND decision_note IS NOT NULL)", name="ck_stock_transfers_rejected"),
        CheckConstraint("status <> 'cancelled' OR (cancelled_by IS NOT NULL AND cancel_reason IS NOT NULL)", name="ck_stock_transfers_cancelled"),
        Index("ix_stock_transfers_status_requested", "status", "requested_at"),
    )
    id = Column(Integer, primary_key=True)
    from_location_id = Column(Integer, ForeignKey("stock_locations.id"), nullable=False)
    to_location_id = Column(Integer, ForeignKey("stock_locations.id"), nullable=False)
    status = Column(String(20), nullable=False, default="pending_approval")
    reason = Column(String(300), nullable=False)
    notes = Column(String(500), nullable=True)
    requested_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    requested_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    decided_by = Column(Integer, ForeignKey("users.id"), nullable=True)      # the Owner who approved / rejected
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(String(500), nullable=True)
    dispatched_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    dispatched_at = Column(DateTime(timezone=True), nullable=True)
    dispatch_note = Column(String(500), nullable=True)
    received_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    received_at = Column(DateTime(timezone=True), nullable=True)
    receive_note = Column(String(500), nullable=True)
    cancelled_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancel_reason = Column(String(500), nullable=True)
    client_request_id = Column(Uuid, nullable=True, unique=True)            # duplicate-submission guard


class StockTransferItem(Base):
    """One product of a transfer. Quantities follow the steps: requested -> approved (Owner) -> dispatched ->
    received + damaged + missing (= dispatched)."""
    __tablename__ = "stock_transfer_items"
    __table_args__ = (
        Index("uq_stock_transfer_items_product", "transfer_id", "product_id", unique=True),
        CheckConstraint("requested_quantity > 0", name="ck_transfer_items_requested"),
        CheckConstraint("approved_quantity IS NULL OR (approved_quantity >= 0 AND approved_quantity <= requested_quantity)",
                        name="ck_transfer_items_approved"),
        CheckConstraint("dispatched_quantity IS NULL OR (dispatched_quantity >= 0 AND dispatched_quantity <= approved_quantity)",
                        name="ck_transfer_items_dispatched"),
        CheckConstraint("received_quantity IS NULL OR (received_quantity >= 0 AND damaged_quantity >= 0 AND missing_quantity >= 0 "
                        "AND received_quantity + damaged_quantity + missing_quantity = dispatched_quantity)",
                        name="ck_transfer_items_received"),
    )
    id = Column(Integer, primary_key=True)
    transfer_id = Column(Integer, ForeignKey("stock_transfers.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    requested_quantity = Column(Integer, nullable=False)
    approved_quantity = Column(Integer, nullable=True)
    dispatched_quantity = Column(Integer, nullable=True)
    received_quantity = Column(Integer, nullable=True)
    damaged_quantity = Column(Integer, nullable=True)
    missing_quantity = Column(Integer, nullable=True)
    note = Column(String(300), nullable=True)
    # "Move this batch": dispatch takes the units from exactly this source batch (NULL = first-expiry-first-out)
    source_batch_id = Column(Integer, ForeignKey("stock_batches.id", name="fk_stock_transfer_items_source_batch"), nullable=True)


class StockTransferBatch(Base):
    """Which source batch (or no batch) the dispatched units of a line came from, and the destination batch the accepted
    ones went into, so batch numbers and expiry dates travel with the goods."""
    __tablename__ = "stock_transfer_batches"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_transfer_batches_quantity"),
                      CheckConstraint("received_quantity IS NULL OR (received_quantity >= 0 AND received_quantity <= quantity)",
                                      name="ck_transfer_batches_received"))
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, ForeignKey("stock_transfer_items.id", ondelete="CASCADE"), nullable=False, index=True)
    source_batch_id = Column(Integer, ForeignKey("stock_batches.id"), nullable=True)   # NULL = units in no batch
    quantity = Column(Integer, nullable=False)
    received_quantity = Column(Integer, nullable=True)
    dest_batch_id = Column(Integer, ForeignKey("stock_batches.id"), nullable=True)
