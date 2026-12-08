"""HTTP routes for batches; the logic they call lives in app.services.batches."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import forbid_roles, require_any_page, require_page
from app.db.session import get_db
from app.schemas.batches import BatchCostIn, BatchEditIn, ShelfBatchIn
from app.services import batches as batch_svc, finance, stock
from app.services.batches import SOON_DAYS, add_batch, product_summaries, serialize, status_filter, summary, unbatched_units
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter(prefix="/api/inventory")


@router.get("/batches")
def list_batches(status: str | None = Query(default=None, pattern="^(expired|expiring_today|expiring_soon|valid|no_expiry|depleted|in_stock|near)$"),
                 product_id: int | None = None, search: str = Query(default="", max_length=80),
                 location: str | None = Query(default=None, pattern="^(store|godown)$"),
                 p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                 user: dict = Depends(require_page("products"))):
    """Batches with their expiry status, earliest expiry first. status: one expiry status, in_stock (all with units
    left) or depleted; near = expiring today or within 7 days (the dashboard's Near Expiry). location: store / godown
    (both when left out). search: product name, barcode or batch number."""
    t = finance.today_ist()
    B, P = models.StockBatch, models.Product
    q = db.query(B, P).join(P, P.id == B.product_id)
    if product_id:
        q = q.filter(B.product_id == product_id)
    if location:
        q = q.filter(B.location_id == (models.STORE_ID if location == "store" else models.GODOWN_ID))
    term = search.strip()
    if term:
        q = q.filter(or_(P.name.ilike(f"%{term}%"), P.barcode.ilike(f"%{term}%"), B.batch_number.ilike(f"%{term}%")))
    if status == "depleted":
        q = q.filter(B.remaining_quantity == 0)
    elif status == "in_stock":
        q = q.filter(B.remaining_quantity > 0)
    elif status == "near":
        q = q.filter(P.is_active.is_(True), B.remaining_quantity > 0, B.expires_on >= t,
                     B.expires_on <= date.fromordinal(t.toordinal() + SOON_DAYS))
    elif status:
        q = status_filter(q, status, t)
    q = q.order_by((B.remaining_quantity == 0).asc(), B.expires_on.asc().nullslast(), P.name, B.id)
    p = p or PageParams(1, 20)
    rows, total, p = paginate(q, p)
    return envelope([serialize(b, prod, t) for b, prod in rows], total, p, summary=summary(db, t, product_id))


@router.patch("/batches/{batch_id}")
def edit_batch(batch_id: int, body: BatchEditIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
               _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Correct a batch's number or dates (quantities change only through stock entries)."""
    B = models.StockBatch
    b = db.query(B).filter(B.id == batch_id).with_for_update().first()
    if b is None:
        raise HTTPException(status_code=404, detail="Batch not found")
    if db.query(B.id).filter(B.product_id == b.product_id, B.location_id == b.location_id, B.id != b.id,
                             func.lower(B.batch_number) == body.batch_number.lower()).first():
        raise HTTPException(status_code=409, detail=f"This product already has a batch numbered {body.batch_number}")
    old = (b.batch_number, b.manufactured_on, b.expires_on)
    b.batch_number, b.manufactured_on, b.expires_on = body.batch_number, body.manufactured_on, body.expires_on
    b.updated_at = models.utcnow()
    b.updated_by = db.query(models.User.id).filter(models.User.email == user["sub"]).scalar()
    product = db.get(models.Product, b.product_id)
    db.add(models.AuditLog(user_email=user["sub"], action="EDIT_BATCH",
                           details=f"#{product.id} {product.name} batch {old[0]}: number/mfg/expiry {old[0]}/{old[1]}/{old[2]} -> "
                                   f"{b.batch_number}/{b.manufactured_on}/{b.expires_on}"))
    db.commit()
    return serialize(b, product)


@router.post("/products/{product_id}/batches", status_code=201)
def register_shelf_batch(product_id: int, body: ShelfBatchIn, db: Session = Depends(get_db),
                         user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Record the batch and expiry date of units already on hand. For new deliveries use Goods received instead
    (POST /products/{id}/stock), which adds the units to stock."""
    p = db.query(models.Product).filter(models.Product.id == product_id).with_for_update().first()
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    if p.stock_quantity is None:
        raise HTTPException(status_code=409, detail=f"Count {p.name}'s stock first: GROZIA does not know how many are on hand yet")
    free = unbatched_units(db, p)
    if body.quantity > free:
        raise HTTPException(status_code=409, detail=(f"Only {free} unit(s) of {p.name} on hand are not in a batch yet, so "
                                                     f"{body.quantity} cannot be assigned. For new stock, use Goods received."))
    uid = db.query(models.User.id).filter(models.User.email == user["sub"]).scalar()
    batch = add_batch(db, None, p, body.quantity, body.batch_number, body.manufactured_on, body.expires_on, uid)
    db.add(models.AuditLog(user_email=user["sub"], action="BATCH_EXISTING_STOCK",
                           details=f"#{p.id} {p.name}: {body.quantity} unit(s) on hand recorded as batch {batch.batch_number}"
                                   f" (mfg {body.manufactured_on}, expiry {body.expires_on})"))
    db.commit()
    return serialize(batch, p)


@router.get("/products/{product_id}/batches")
def product_batches(product_id: int, db: Session = Depends(get_db), user: dict = Depends(require_page("products"))):
    """Every batch of one product (used up included), first to expire first, and the units that belong to no batch."""
    p = db.get(models.Product, product_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    t = finance.today_ist()
    B = models.StockBatch
    rows = (db.query(B).filter(B.product_id == p.id)
            .order_by((B.remaining_quantity == 0).asc(), B.expires_on.asc().nullslast(), B.id).all())
    return {"product": {"id": p.id, "name": p.name, "stock_quantity": p.stock_quantity, "reorder_level": p.reorder_level, "unit": p.unit},
            "batches": [serialize(b, p, t) for b in rows], "unbatched_units": unbatched_units(db, p),
            "expiry": product_summaries(db, [p.id], t)[p.id], "as_of": t.isoformat()}


@router.put("/batches/{batch_id}/cost")
def set_batch_cost(batch_id: int, body: BatchCostIn, db: Session = Depends(get_db),
                   user: dict = Depends(require_any_page(["products", "accounts"])), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Record a missing purchase cost (or correct a wrong one) for a batch and the same lot at the other location.
    Never for a batch on a posted supplier invoice; the ledger gets a separate adjustment, nothing is rewritten."""
    out = batch_svc.set_cost(db, batch_id, body.unit_cost, body.reason, user["sub"], stock.user_id(db, user["sub"]))
    db.commit()
    return out
