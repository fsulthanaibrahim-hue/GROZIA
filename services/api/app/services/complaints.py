"""Complaint labels and serialisation."""
from datetime import timezone

from app import models

# --- COMPLAINTS ---
# Same wording as the Complaints page, so searching "out of stock" finds availability complaints.
COMPLAINT_CATEGORY_LABELS = {"availability": "Out of stock", "quality": "Quality", "price": "Price",
                             "service": "Service", "other": "Other"}


def serialize_complaint(c: models.Complaint) -> dict:
    return {"id": c.id, "customer": c.customer_name, "issue": c.description,
            "category": c.category, "status": c.status,
            "created_at": c.created_at.replace(tzinfo=timezone.utc).isoformat() if c.created_at else None}
