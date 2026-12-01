"""Customer complaints."""
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String

from app.db.base import Base
from app.models.common import utcnow_naive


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
