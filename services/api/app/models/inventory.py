"""Stock batches (expiry), batch allocations and the stock movement ledger."""
from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Uuid, func, text

from app.db.base import Base
from app.models.common import utcnow


class StockBatch(Base):
    """One delivery (batch / lot) of a product, with its expiry date. Batches break the product's stock_quantity down
    by expiry: their remaining quantities never add up to more than the stock on hand. Units on hand that belong to no
    batch (stock counted before batches were recorded) have no known expiry date."""
    __tablename__ = "stock_batches"
    __table_args__ = (
        CheckConstraint("received_quantity > 0", name="ck_stock_batches_received"),
        CheckConstraint("remaining_quantity >= 0 AND remaining_quantity <= received_quantity", name="ck_stock_batches_remaining"),
        CheckConstraint("manufactured_on IS NULL OR expires_on IS NULL OR manufactured_on < expires_on", name="ck_stock_batches_dates"),
        # a batch number is unique per product and location (a transferred batch keeps its number at the destination)
        Index("uq_stock_batches_product_number", "product_id", "location_id", "batch_number", unique=True),
        Index("ix_stock_batches_expiry_open", "expires_on", postgresql_where=text("remaining_quantity > 0")),
        CheckConstraint("unit_cost IS NULL OR unit_cost >= 0", name="ck_stock_batches_unit_cost"),
    )
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    batch_number = Column(String(40), nullable=False)
    manufactured_on = Column(Date, nullable=True)
    expires_on = Column(Date, nullable=True)
    received_quantity = Column(Integer, nullable=False)
    remaining_quantity = Column(Integer, nullable=False)
    received_on = Column(Date, nullable=False)                     # shop business date (IST) of the delivery
    movement_id = Column(Integer, ForeignKey("stock_movements.id"), nullable=True)  # the "received" ledger entry
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=True)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    unit_cost = Column(Numeric(10, 2), nullable=True)              # purchase price per unit of this delivery, if recorded
    supplier_reference = Column(String(80), nullable=True)         # supplier / invoice / delivery note reference
    # where the units are: the Store floor (1, products.stock_quantity) or the Godown (location_stock). See models.location.
    location_id = Column(Integer, ForeignKey("stock_locations.id"), nullable=False, default=1, server_default=text("1"), index=True)
    source_batch_id = Column(Integer, ForeignKey("stock_batches.id"), nullable=True)  # transferred in: the batch it came from
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=True, index=True)  # who delivered it (goods received), if known


class BatchAllocation(Base):
    """How a stock movement changed batches: negative = units taken from the batch (sale, count, write-off),
    positive = units put back (refunded return, adjustment). Lets a refund restock the batch it was sold from."""
    __tablename__ = "batch_allocations"
    __table_args__ = (CheckConstraint("quantity <> 0", name="ck_batch_allocations_quantity"),)
    id = Column(Integer, primary_key=True)
    movement_id = Column(Integer, ForeignKey("stock_movements.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("stock_batches.id"), nullable=False, index=True)
    quantity = Column(Integer, nullable=False)


STOCK_MOVEMENT_TYPES = ("count", "received", "adjustment", "sale", "return", "cancellation", "transfer_out", "transfer_in")


class StockMovement(Base):
    """The stock ledger: every change of a product's units on hand, with who, why and the resulting quantity.

    count       a physical count sets the quantity (the first count starts tracking the product)
    received    goods delivered to the shop (+)
    adjustment  damage, expiry, theft or a correction (+/-), reason required
    sale        units sold on a paid bill (-), written by checkout
    return      resellable units back on the shelf when a refund is paid (+)
    cancellation  units of a cancelled bill back on the shelf (+), the reverse of its sale entries
    transfer_out  units dispatched to another location (-)   transfer_in  units of a transfer accepted here (+)
    Each entry belongs to one location (location_id); quantity_after is the quantity at that location.
    Rows are never edited or deleted; a mistake is corrected with a new adjustment or count."""
    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("movement_type IN ('count', 'received', 'adjustment', 'sale', 'return', 'cancellation', "
                        "'transfer_out', 'transfer_in')", name="ck_stock_movements_type"),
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
    location_id = Column(Integer, ForeignKey("stock_locations.id"), nullable=False, default=1, server_default=text("1"), index=True)
    transfer_id = Column(Integer, ForeignKey("stock_transfers.id"), nullable=True, index=True)


CODE_KINDS = ("barcode", "qr")
SYMBOLOGIES = ("ean13", "ean8", "upca", "code128", "qr")


class ProductCode(Base):
    """A barcode or QR code that identifies a product (and, for a batch code, one exact batch of it). A product can
    have many codes; an active code belongs to exactly one product (unique index: QR text exact, barcodes ignoring capitals). Codes are
    disabled, never deleted, so a past scan can still be explained. The product's primary barcode is mirrored in
    products.barcode for the screens that show one code."""
    __tablename__ = "product_codes"
    __table_args__ = (
        # an active code value belongs to one product: barcodes compared ignoring capitals, QR codes exactly (links are
        # case-sensitive). The API also refuses a QR code whose text equals a barcode's ignoring capitals (codes._clash).
        Index("uq_product_codes_active_code", func.lower(text("code")), unique=True,
              postgresql_where=text("is_active AND kind <> 'qr'")),
        Index("uq_product_codes_active_qr", "code", unique=True, postgresql_where=text("is_active AND kind = 'qr'")),
        Index("uq_product_codes_primary", "product_id", unique=True, postgresql_where=text("is_active AND is_primary")),
        CheckConstraint("kind IN ('barcode', 'qr')", name="ck_product_codes_kind"),
        CheckConstraint("symbology IN ('ean13', 'ean8', 'upca', 'code128', 'qr')", name="ck_product_codes_symbology"),
        CheckConstraint("NOT is_primary OR (kind = 'barcode' AND batch_id IS NULL)", name="ck_product_codes_primary_barcode"),
        CheckConstraint("is_active OR disabled_at IS NOT NULL", name="ck_product_codes_disabled"),
    )
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("stock_batches.id"), nullable=True, index=True)  # set: identifies this batch
    code = Column(String(200), nullable=False)
    kind = Column(String(8), nullable=False)
    symbology = Column(String(8), nullable=False)
    is_primary = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    generated = Column(Boolean, nullable=False, default=False, server_default=text("false"))  # made by GROZIA
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    disabled_at = Column(DateTime(timezone=True), nullable=True)
    disabled_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    disable_reason = Column(String(200), nullable=True)
    label = Column(String(80), nullable=True)                      # e.g. "Shelf QR", "Pack of 6"
    updated_at = Column(DateTime(timezone=True), nullable=True)     # last edit (label, batch, product); history in audit_log
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
