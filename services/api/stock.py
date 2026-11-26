"""Stock on hand and its ledger (stock_movements).

A product's stock is unknown (products.stock_quantity IS NULL) until someone counts it. From then on every change is
written to the ledger together with the new quantity:
  * staff with the Inventory (products) page, except Cashiers: counts, goods received, adjustments (this router);
  * checkout: units sold on a paid bill (sale_movements);
  * a refund being paid for a resellable return: units back on the shelf (return_movement).
Sales are never blocked by stock: the till must keep working even if a count was wrong. Stock can therefore go below
zero after sales, which is shown as "recount needed". Products that were never counted are left alone by sales.

Quantity updates are single atomic UPDATE ... RETURNING statements (or run under a row lock), so concurrent tills
cannot lose a sale. Nothing here is called by the AI: AI suggestions are advisory and never change stock.
"""
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import models
from auth_guard import forbid_roles, require_page
from database import get_db
from pagination import PageParams, page_params, paginate, envelope

router = APIRouter(prefix="/api/inventory")

MAX_UNITS = 1_000_000
MOVEMENT_LABEL = {"count": "Stock count", "received": "Goods received", "adjustment": "Adjustment",
                  "sale": "Sold", "return": "Returned to stock"}


def user_id(db: Session, email: str) -> int | None:
    return db.query(models.User.id).filter(models.User.email == email).scalar()


def _apply(db: Session, product_id: int, change: int) -> int | None:
    """Atomically add `change` to a counted product's stock. Returns the new quantity, or None if never counted."""
    P = models.Product
    return db.execute(update(P).where(P.id == product_id, P.stock_quantity.isnot(None))
                      .values(stock_quantity=P.stock_quantity + change).returning(P.stock_quantity)
                      .execution_options(synchronize_session=False)).scalar()


def sale_movements(db: Session, bill: models.Bill, actor_id: int | None) -> None:
    """Deduct the units of a just-saved paid bill from counted products (in the checkout transaction)."""
    per_product: dict[int, int] = {}
    for item in bill.items:
        if item.product_id is not None:
            per_product[item.product_id] = per_product.get(item.product_id, 0) + item.quantity
    for pid, qty in sorted(per_product.items()):  # fixed order: concurrent bills lock rows the same way
        after = _apply(db, pid, -qty)
        if after is not None:
            db.add(models.StockMovement(product_id=pid, movement_type="sale", quantity_change=-qty, quantity_after=after,
                                        bill_id=bill.id, created_by=actor_id))


def return_movement(db: Session, r: models.ReturnRequest, actor_id: int | None) -> None:
    """Put resellable returned units back into stock when their refund is paid. Damaged items are not restocked."""
    if r.item_condition != "resellable" or r.product_id is None:
        return
    after = _apply(db, r.product_id, r.quantity)
    if after is not None:
        db.add(models.StockMovement(product_id=r.product_id, movement_type="return", quantity_change=r.quantity,
                                    quantity_after=after, bill_id=r.bill_id, return_request_id=r.id, created_by=actor_id,
                                    reason="Resellable item returned by the customer"))


# ------------------------------------------------------------------ manual entries

class StockEntryIn(BaseModel):
    kind: Literal["count", "received", "adjustment"]
    quantity: int = Field(ge=-MAX_UNITS, le=MAX_UNITS)
    reason: str | None = Field(default=None, max_length=300)
    reference: str | None = Field(default=None, max_length=60)
    client_request_id: uuid.UUID | None = None

    @field_validator("reason", "reference")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        v = " ".join(v.split()) if v else ""
        return v or None

    @model_validator(mode="after")
    def _rules(self):
        if self.kind == "count" and self.quantity < 0:
            raise ValueError("A stock count cannot be negative")
        if self.kind == "received" and self.quantity < 1:
            raise ValueError("Goods received must be at least 1 unit")
        if self.kind == "adjustment":
            if self.quantity == 0:
                raise ValueError("An adjustment must add or remove at least 1 unit")
            if not self.reason or len(self.reason) < 3:
                raise ValueError("Give a reason for the adjustment (for example: damaged, expired, correction)")
        return self


def serialize_movement(m: models.StockMovement, who: str | None) -> dict:
    return {"id": m.id, "type": m.movement_type, "label": MOVEMENT_LABEL[m.movement_type], "change": m.quantity_change,
            "quantity_after": m.quantity_after, "reason": m.reason, "reference": m.reference, "bill_id": m.bill_id,
            "return_request_id": m.return_request_id, "by": who, "created_at": m.created_at.isoformat()}


def stock_status(p: models.Product) -> str:
    if p.stock_quantity is None:
        return "not_recorded"
    if p.stock_quantity <= 0:
        return "out"
    if p.reorder_level and p.stock_quantity <= p.reorder_level:
        return "low"
    return "ok"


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
    current = p.stock_quantity
    if body.kind == "count":
        if current is not None and body.quantity != current and not body.reason:
            raise HTTPException(status_code=422, detail=f"The count differs from the recorded {current} unit(s): give a reason")
        change, after = body.quantity - (current or 0), body.quantity
        reason = body.reason or ("Opening stock count" if current is None else None)
    else:
        if current is None:
            raise HTTPException(status_code=409, detail=f"Count {p.name}'s stock first: GROZIA does not know how many are on hand yet")
        change, after, reason = body.quantity, current + body.quantity, body.reason
        if body.kind == "adjustment" and after < 0:
            raise HTTPException(status_code=409, detail=f"Only {current} unit(s) are recorded, so {abs(body.quantity)} cannot be removed. "
                                                        "Record a stock count instead if the recorded quantity is wrong.")
    if after > MAX_UNITS:
        raise HTTPException(status_code=422, detail=f"Stock cannot exceed {MAX_UNITS:,} units")
    uid = user_id(db, user["sub"])
    p.stock_quantity = after
    db.add(M(product_id=p.id, movement_type=body.kind, quantity_change=change, quantity_after=after, reason=reason,
             reference=body.reference, created_by=uid, client_request_id=body.client_request_id))
    db.add(models.AuditLog(user_email=user["sub"], action=f"STOCK_{body.kind.upper()}",
                           details=f"#{p.id} {p.name}: {'' if current is None else current} -> {after}" + (f". {reason}" if reason else "")))
    try:
        db.commit()
    except IntegrityError:  # the same client_request_id raced in from a second click
        db.rollback()
        done = db.query(M).filter(M.client_request_id == body.client_request_id).first() if body.client_request_id else None
        if done is None:
            raise
        p = db.get(models.Product, done.product_id)
        return {"product_id": p.id, "stock_quantity": p.stock_quantity, "status": stock_status(p), "replayed": True}
    return {"product_id": p.id, "stock_quantity": after, "status": stock_status(p), "replayed": False}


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
