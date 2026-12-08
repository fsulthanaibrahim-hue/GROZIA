"""Stock on hand and its ledger (stock_movements).

A product's stock is unknown (products.stock_quantity IS NULL) until someone counts it. From then on every change is
written to the ledger together with the new quantity:
  * staff with the Inventory (products) page, except Cashiers: counts, goods received, adjustments (this router);
  * checkout: units sold on a paid bill (sale_movements);
  * a refund being paid for a resellable return: units back on the shelf (return_movement).
Checkout refuses to sell more units than a counted product has (billing.check_stock, under row locks). Stock that is
already below zero from before that rule is shown as "recount needed". Products that were never counted are not
limited and are left alone by sales.

Quantity updates are single atomic UPDATE ... RETURNING statements (or run under a row lock), so concurrent tills
cannot lose a sale. Nothing here is called by the AI: AI suggestions are advisory and never change stock.
"""

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.orm import Session

from app import models
from app.schemas.inventory import MAX_UNITS, StockEntryIn
from app.services import batches, costing, locations

MOVEMENT_LABEL = {"count": "Stock count", "received": "Goods received", "adjustment": "Adjustment",
                  "sale": "Sold", "return": "Returned to stock", "cancellation": "Bill cancelled",
                  "transfer_out": "Transferred out", "transfer_in": "Transferred in"}


def user_id(db: Session, email: str) -> int | None:
    return db.query(models.User.id).filter(models.User.email == email).scalar()


def _apply(db: Session, product_id: int, change: int) -> int | None:
    """Atomically add `change` to a counted product's stock. Returns the new quantity, or None if never counted."""
    P = models.Product
    return db.execute(update(P).where(P.id == product_id, P.stock_quantity.isnot(None))
                      .values(stock_quantity=P.stock_quantity + change).returning(P.stock_quantity)
                      .execution_options(synchronize_session=False)).scalar()


def sale_movements(db: Session, bill: models.Bill, actor_id: int | None) -> None:
    """Deduct the units of a just-saved paid bill from counted products (in the checkout transaction), exactly once:
    one sale movement per product, written with the bill. Lines with a scanned batch take that batch; the rest are taken
    first-expiry-first-out from batches that have not expired (billing.check_stock already refused expired stock)."""
    per_product: dict[int, int] = {}
    named: dict[int, dict[int, int]] = {}
    for item in bill.items:
        if item.product_id is not None:
            per_product[item.product_id] = per_product.get(item.product_id, 0) + item.quantity
            if item.batch_id:
                named.setdefault(item.product_id, {})
                named[item.product_id][item.batch_id] = named[item.product_id].get(item.batch_id, 0) + item.quantity
    for pid, qty in sorted(per_product.items()):  # fixed order: concurrent bills lock rows the same way
        after = _apply(db, pid, -qty)
        if after is not None:
            mv = models.StockMovement(product_id=pid, movement_type="sale", quantity_change=-qty, quantity_after=after,
                                      bill_id=bill.id, created_by=actor_id)
            db.add(mv)
            db.flush()
            exact = 0
            for bid, n in sorted(named.get(pid, {}).items()):
                batches.adjust_batch(db, mv, bid, -n)  # the batch the cashier scanned
                exact += n
            batches.take(db, mv, qty - exact, stock_before=after + qty - exact, skip_expired=True)  # first to expire, first out
            # cost of goods sold = the cost of the units that actually left (each batch at its own cost), not a product-wide
            # figure, so the ledger's Inventory and the stock valuation fall by the same amount
            costing.assign_sale_costs(db, mv, [i for i in bill.items if i.product_id == pid], db.get(models.Product, pid))


def low_stock_crossings(db: Session, bill: models.Bill) -> list[models.Product]:
    """Products this bill took from above their reorder level to at or below it (one event per crossing, so the
    same product is not reported again until it is restocked above the level)."""
    out = []
    for item in bill.items:
        if item.product_id is None:
            continue
        p = db.get(models.Product, item.product_id)
        if p is None or p in out:
            continue
        # sale_movements changed the quantity with an UPDATE that bypasses the session, so the loaded product may
        # still hold the quantity from before the sale: read the current value before comparing.
        db.refresh(p, attribute_names=["stock_quantity"])
        if p.stock_quantity is None or not p.reorder_level:
            continue
        sold = sum(i.quantity for i in bill.items if i.product_id == p.id)
        if p.stock_quantity <= p.reorder_level < p.stock_quantity + sold:
            out.append(p)
    return out


def cancellation_movements(db: Session, bill: models.Bill, actor_id: int | None) -> None:
    """Reverse the sale entries of a cancelled bill: the units go back on the shelf and into the batches they came from."""
    M = models.StockMovement
    sold: dict[int, int] = {}
    for mv in db.query(M).filter(M.bill_id == bill.id, M.movement_type == "sale").all():
        sold[mv.product_id] = sold.get(mv.product_id, 0) - mv.quantity_change
    for pid, qty in sorted(sold.items()):
        if qty <= 0:
            continue
        after = _apply(db, pid, qty)
        if after is None:
            continue
        mv = M(product_id=pid, movement_type="cancellation", quantity_change=qty, quantity_after=after, bill_id=bill.id,
               created_by=actor_id, reason=f"Bill cancelled: {bill.cancel_reason}"[:300])
        db.add(mv)
        db.flush()
        batches.restock_return(db, mv, bill.id, qty)


def return_movement(db: Session, r: models.ReturnRequest, actor_id: int | None) -> None:
    """Put returned units back into stock when their refund is paid, if the item can be sold again (unopened).
    Opened, damaged and defective items are not restocked."""
    if r.item_condition not in models.RESTOCKABLE_CONDITIONS or r.product_id is None:
        return
    after = _apply(db, r.product_id, r.quantity)
    if after is not None:
        mv = models.StockMovement(product_id=r.product_id, movement_type="return", quantity_change=r.quantity,
                                  quantity_after=after, bill_id=r.bill_id, return_request_id=r.id, created_by=actor_id,
                                  reason="Unopened item returned by the customer")
        db.add(mv)
        db.flush()
        batches.restock_return(db, mv, r.bill_id, r.quantity)  # back into the batch it was sold from


def serialize_movement(m: models.StockMovement, who: str | None) -> dict:
    return {"id": m.id, "type": m.movement_type, "label": MOVEMENT_LABEL[m.movement_type], "change": m.quantity_change,
            "quantity_after": m.quantity_after, "reason": m.reason, "reference": m.reference, "bill_id": m.bill_id,
            "return_request_id": m.return_request_id, "by": who, "created_at": m.created_at.isoformat(),
            "location_id": m.location_id, "location": locations.name(m.location_id), "transfer_id": m.transfer_id}


def stock_status(p: models.Product) -> str:
    if p.stock_quantity is None:
        return "not_recorded"
    if p.stock_quantity <= 0:
        return "out"
    if p.reorder_level and p.stock_quantity <= p.reorder_level:
        return "low"
    return "ok"


def apply_entry(db: Session, p: models.Product, body: StockEntryIn, actor_email: str,
                post_receipt: bool = True) -> tuple[int, models.StockBatch | None]:
    """Apply one count / delivery / adjustment to a locked product: new quantity, ledger entry, batches, audit.
    The caller commits. Used by Record stock and by creating a product with its opening batch.
    post_receipt=False: goods that are not owed to a supplier (a vendor's free replacement for damaged stock): the caller
    posts their ledger entry instead of Dr Inventory / Cr Goods Received Not Invoiced."""
    M = models.StockMovement
    loc = locations.CODE_TO_ID[body.location]
    where = locations.name(loc)
    current = locations.quantity(db, p, loc, lock=True)   # Godown: 0 when nothing was put there yet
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
    if body.vendor_id is not None and (body.kind != "received" or db.get(models.Vendor, body.vendor_id) is None):
        raise HTTPException(status_code=422, detail="A vendor is recorded with goods received, and must exist")
    if after > MAX_UNITS:
        raise HTTPException(status_code=422, detail=f"Stock cannot exceed {MAX_UNITS:,} units")
    uid = user_id(db, actor_email)
    locations.set_quantity(db, p, loc, after)
    mv = M(product_id=p.id, movement_type=body.kind, quantity_change=change, quantity_after=after, reason=reason,
           reference=body.reference, created_by=uid, client_request_id=body.client_request_id, location_id=loc)
    db.add(mv)
    db.flush()
    batch = None
    if body.kind == "received":
        batch = batches.add_batch(db, mv, p, body.quantity, body.batch_number, body.manufactured_on, body.expires_on, uid,
                                  unit_cost=body.unit_cost, supplier_reference=body.supplier_reference, vendor_id=body.vendor_id)
        db.flush()
        from app.services import postings
        if post_receipt:
            postings.goods_received(db, mv, batch, p, uid)   # Dr Inventory / Cr Goods Received Not Invoiced, at the delivery cost
        if body.batch_code_kind:  # a code for exactly this batch (option: barcode / QR with expiry date)
            from app.services import codes
            db.flush()
            codes.register(db, p, actor_email, uid, kind=body.batch_code_kind, code=body.batch_code,
                           generate_code=body.generate_batch_code, batch_id=batch.id)
    elif body.kind == "count":
        batches.fit_to_stock(db, mv, after)
    elif body.batch_id is not None:
        batch = batches.adjust_batch(db, mv, body.batch_id, change)
    elif change < 0:
        batches.take(db, mv, -change, stock_before=current)
    db.add(models.AuditLog(user_email=actor_email, action=f"STOCK_{body.kind.upper()}",
                           details=f"#{p.id} {p.name} ({where}): {'' if current is None else current} -> {after}" + (f". {reason}" if reason else "")))
    return after, batch
