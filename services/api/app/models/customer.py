"""Customers (Invoice is a legacy table kept for old data)."""
from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, func

from app.db.base import Base
from app.models.common import utcnow


class Customer(Base):
    __tablename__ = "customers"
    # Phone is the unique customer identifier for billing. NULL is allowed so
    # older credit-only customers (created before phone numbers) stay valid;
    # Postgres unique indexes permit many NULLs.
    # Contact details (email, address, ...) are optional and validated in app.services.customers; the CHECKs below
    # are the last line of defence (migration 0019). Blank strings are never stored: an empty detail is NULL.
    # Bills point at the customer by id and never copy these details, so editing a customer rewrites no bill.
    __table_args__ = (Index("uq_customers_phone", "phone", unique=True),
                      Index("ix_customers_name", "name"),  # credit accounts list is sorted by name
                      Index("ix_customers_email", "email"),
                      CheckConstraint("btrim(name) <> ''", name="ck_customers_name_not_blank"),
                      CheckConstraint("phone IS NULL OR phone ~ '^[6-9][0-9]{9}$'", name="ck_customers_phone_format"),
                      CheckConstraint("email IS NULL OR (email = lower(email) AND email ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$')",
                                      name="ck_customers_email_format"),
                      CheckConstraint("postal_code IS NULL OR postal_code ~ '^[A-Za-z0-9][A-Za-z0-9 -]{1,9}$'",
                                      name="ck_customers_postal_code_format"),
                      CheckConstraint("country IS DISTINCT FROM 'India' OR postal_code IS NULL OR postal_code ~ '^[1-9][0-9]{5}$'",
                                      name="ck_customers_india_pin"),
                      CheckConstraint("date_of_birth IS NULL OR date_of_birth >= DATE '1900-01-01'", name="ck_customers_dob"),
                      CheckConstraint("NULLIF(btrim(address), '') IS NOT DISTINCT FROM address AND NULLIF(btrim(city), '') IS NOT DISTINCT FROM city"
                                      " AND NULLIF(btrim(state), '') IS NOT DISTINCT FROM state AND NULLIF(btrim(country), '') IS NOT DISTINCT FROM country"
                                      " AND NULLIF(btrim(notes), '') IS NOT DISTINCT FROM notes",
                                      name="ck_customers_details_not_blank"))
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)          # full name
    credit_limit = Column(Numeric(10, 2), default=0)
    phone = Column(String(15), nullable=True)      # 10-digit Indian mobile number; the customer's identity at the till
    email = Column(String(254), nullable=True)     # stored lower-case
    address = Column(String(300), nullable=True)   # house name / street
    city = Column(String(100), nullable=True)      # place / city
    state = Column(String(100), nullable=True)
    country = Column(String(100), nullable=True)
    postal_code = Column(String(10), nullable=True)
    date_of_birth = Column(Date, nullable=True)
    notes = Column(String(1000), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=utcnow)


class Invoice(Base):
    __tablename__ = "invoices"
    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("customers.id"))
    amount = Column(Numeric(10, 2), nullable=False)
    due_date = Column(DateTime, nullable=False)
    status = Column(String, default="open")
