"""HTTP routes for stock; the logic they call lives in app.services.stock."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import forbid_roles, require_page
from app.db.session import get_db
from app.schemas.inventory import StockEntryIn
from app.services import codes
from app.services.stock import apply_entry, serialize_movement, stock_status
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter(prefix="/api/inventory")


@router.post("/products/{product_id}/stock")
def record_stock(product_id: int, body: StockEntryIn, db: Session = Depends(get_db),
                 user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Record a stock count, goods received or an adjustment. The only manual way to change stock."""
    M = models.StockMovement
    if body.client_request_id is not None:
        done = db.query(M).filter(M.client_request_id == body.client_request_id).first()
        if done is not None:  # a double-click or retry: the entry was already saved
            p = db.get(models.Product, done.product_id)
            return {"product_id": p.id, "stock_quantity": p.stock_quantity, "status": stock_status(p), "replayed": True}
    p = db.query(models.Product).filter(models.Product.id == product_id).with_for_update().first()
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    after, batch = apply_entry(db, p, body, user["sub"])
    try:
        db.commit()
    except IntegrityError:  # the same client_request_id raced in from a second click
        db.rollback()
        done = db.query(M).filter(M.client_request_id == body.client_request_id).first() if body.client_request_id else None
        if done is None:
            raise
        p = db.get(models.Product, done.product_id)
        return {"product_id": p.id, "stock_quantity": p.stock_quantity, "status": stock_status(p), "replayed": True}
    return {"product_id": p.id, "stock_quantity": after, "status": stock_status(p), "replayed": False,
            "batch": {"id": batch.id, "batch_number": batch.batch_number} if batch is not None else None,
            # the code registered for this batch (goods received with a batch code), as saved
            "codes": [c for c in codes.product_codes(db, p.id) if batch is not None and c["batch_id"] == batch.id]}


@router.get("/products/{product_id}/stock")
def stock_history(product_id: int, p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                  user: dict = Depends(require_page("products"))):
    """A product's stock on hand and its ledger, newest first."""
    prod = db.get(models.Product, product_id)
    if prod is None:
        raise HTTPException(status_code=404, detail="Product not found")
    M, U = models.StockMovement, models.User
    q = (db.query(M, U.email).outerjoin(U, U.id == M.created_by).filter(M.product_id == product_id)
         .order_by(M.created_at.desc(), M.id.desc()))
    p = p or PageParams(1, 10)
    rows, total, p = paginate(q, p)
    return envelope([serialize_movement(m, who) for m, who in rows], total, p,
                    product={"id": prod.id, "name": prod.name, "stock_quantity": prod.stock_quantity,
                             "reorder_level": prod.reorder_level, "status": stock_status(prod)})
