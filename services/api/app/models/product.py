"""Products on sale (Sale is the legacy table kept for old data)."""
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    text,
    true,
)

from app.db.base import Base
from app.models.common import utcnow, utcnow_naive


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (CheckConstraint("gst_rate >= 0 AND gst_rate <= 100", name="ck_products_gst_rate"),
                      CheckConstraint("cost_price >= 0", name="ck_products_cost_price"),
                      CheckConstraint("lead_time_days >= 0 AND lead_time_days <= 365", name="ck_products_lead_time"),
                      CheckConstraint("unit IN ('piece', 'pack', 'box', 'kg', 'g', 'litre', 'ml', 'bottle', 'packet', 'dozen')",
                                      name="ck_products_unit"),
                      # Billing catalogue: products on sale, by name, optionally one category (and its chip counts).
                      Index("ix_products_active_name", "is_active", "name"),
                      Index("ix_products_category", "category"),
                      Index("uq_products_barcode", "barcode", unique=True, postgresql_where=text("barcode IS NOT NULL")))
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
    # SKU / barcode printed on the pack, if the shop records it. Unique when present (partial unique index).
    barcode = Column(String(32), nullable=True)
    # what one counted unit is (units.py); every quantity of this product is a whole number of it
    unit = Column(String(16), nullable=False, default="piece", server_default="piece")
    image_url = Column(String(2048), nullable=True)  # product photo as an http(s) address, shown by the browser; NULL = none


class Sale(Base):
    __tablename__ = "sales"
    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    total = Column(Numeric(10, 2), nullable=False)
    created_at = Column(DateTime, default=utcnow_naive)
