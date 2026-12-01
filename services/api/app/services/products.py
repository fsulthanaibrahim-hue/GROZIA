"""Product rules shared by the product endpoints: what the form may change, serialisation, barcode uniqueness."""
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services.stock import stock_status

# --- PRODUCTS ---
# Editable through the product form. Stock is not: it changes only through the stock ledger (stock.py).
PRODUCT_FIELDS = ("name", "category", "price", "reorder_level", "gst_rate", "cost_price", "lead_time_days", "barcode", "image_url", "unit")


OPTIONAL_ON_EDIT = ("image_url", "unit")  # changed only when the request includes them


def serialize_product(p: models.Product) -> dict:
    return {"id": p.id, "name": p.name, "category": p.category, "price": float(p.price),
            "gst_rate": float(p.gst_rate) if p.gst_rate is not None else None,
            "reorder_level": p.reorder_level, "is_active": p.is_active,
            "cost_price": float(p.cost_price) if p.cost_price is not None else None,
            "stock_quantity": p.stock_quantity, "lead_time_days": p.lead_time_days, "stock_status": stock_status(p),
            "barcode": p.barcode, "image_url": p.image_url, "unit": p.unit, "product_ref": f"GRZ-PROD-{p.id:05d}"}


def check_barcode_free(db: Session, barcode: str | None, product_id: int | None = None) -> None:
    if not barcode:
        return
    q = db.query(models.Product.name).filter(func.lower(models.Product.barcode) == barcode.lower())
    if product_id is not None:
        q = q.filter(models.Product.id != product_id)
    other = q.first()
    if other:
        raise HTTPException(status_code=409, detail=f"Barcode {barcode} is already used by {other[0]}")


def get_product_or_404(db: Session, product_id: int) -> models.Product:
    p = db.get(models.Product, product_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return p
