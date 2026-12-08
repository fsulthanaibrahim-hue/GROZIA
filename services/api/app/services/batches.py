"""Stock batches (lots) and expiry dates.

Every delivery recorded as "Goods received" becomes a batch with its own batch number, manufacture date and expiry date
(both optional). A batch's remaining quantity follows the stock ledger:
  * sales take units first-expiry-first-out (FEFO). Units on hand that belong to no batch - stock counted before
    batches existed - are treated as the oldest on the shelf and are used first;
  * a refunded resellable return goes back into the batch(es) its sale took units from;
  * a stock count that finds fewer units than the batches hold reduces the earliest-expiring batches;
  * an adjustment can name one batch (for example to write off an expired batch); otherwise it behaves like a sale.
Each change is recorded in batch_allocations against its stock movement. Batch remaining quantities never add up to
more than the product's stock on hand.

Batches belong to one location (Store or Godown, models.location). Ledger changes work on the batches of the movement's
location. The product-level summaries and filters below describe the Store (the shelf the product list, billing and the
expiry views are about); Godown batches are reported separately (location_summaries).

Expiry status uses the shop's business date (IST): expired (before today), expiring today, expiring soon (within 7
days), valid, or no expiry date. Only batches with units left are expiry risks; empty batches are "depleted".
"""

from datetime import date

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import finance

SOON_DAYS = 7


STATUSES = ("expired", "expiring_today", "expiring_soon", "valid", "no_expiry")


STATUS_LABEL = {"expired": "Expired", "expiring_today": "Expires today", "expiring_soon": "Expiring soon",
                "valid": "Valid", "no_expiry": "No expiry date", "depleted": "Used up"}


RISK_ORDER = {s: i for i, s in enumerate(STATUSES)}


def expiry_status(expires_on: date | None, remaining: int = 1, today: date | None = None) -> str:
    if remaining <= 0:
        return "depleted"
    if expires_on is None:
        return "no_expiry"
    t = today or finance.today_ist()
    if expires_on < t:
        return "expired"
    if expires_on == t:
        return "expiring_today"
    if (expires_on - t).days <= SOON_DAYS:
        return "expiring_soon"
    return "valid"


# ------------------------------------------------------------------ keeping batches in step with the ledger

def _loc(movement) -> int:
    return getattr(movement, "location_id", None) or models.STORE_ID


def _open_batches(db: Session, product_id: int, location_id: int = models.STORE_ID) -> list[models.StockBatch]:
    """Batches with units left at one location, first to expire first (no expiry date last), locked for this transaction."""
    B = models.StockBatch
    return (db.query(B).filter(B.product_id == product_id, B.location_id == location_id, B.remaining_quantity > 0)
            .order_by(B.expires_on.asc().nullslast(), B.received_on, B.id).with_for_update().all())


def _allocate(db: Session, movement: models.StockMovement, batch: models.StockBatch, qty: int) -> None:
    batch.remaining_quantity += qty
    db.add(models.BatchAllocation(movement_id=movement.id, batch_id=batch.id, quantity=qty))


def take(db: Session, movement: models.StockMovement, units: int, stock_before: int | None, skip_expired: bool = False) -> None:
    """Remove `units` from the product's batches for a sale / count / adjustment movement (already flushed).
    Units not in any batch (stock_before - batch total) are used first; then batches, first to expire first.
    skip_expired (sales): batches past their expiry date are never taken."""
    if units <= 0:
        return
    batches = _open_batches(db, movement.product_id, _loc(movement))
    in_batches = sum(b.remaining_quantity for b in batches)
    unbatched = max(0, (stock_before or 0) - in_batches)
    left = units - min(units, unbatched)
    if skip_expired:
        today = finance.today_ist()
        batches = [b for b in batches if b.expires_on is None or b.expires_on >= today]
    for b in batches:
        if left <= 0:
            break
        n = min(left, b.remaining_quantity)
        _allocate(db, movement, b, -n)
        left -= n


def fit_to_stock(db: Session, movement: models.StockMovement, stock_after: int) -> None:
    """After a count: if the batches hold more than was counted, reduce the earliest-expiring ones to match."""
    batches = _open_batches(db, movement.product_id, _loc(movement))
    excess = sum(b.remaining_quantity for b in batches) - max(stock_after, 0)
    for b in batches:
        if excess <= 0:
            break
        n = min(excess, b.remaining_quantity)
        _allocate(db, movement, b, -n)
        excess -= n


def restock_return(db: Session, movement: models.StockMovement, bill_id: int, units: int) -> None:
    """Put refunded units back into the batches the bill's sale took them from (earliest expiry first)."""
    A, M, B = models.BatchAllocation, models.StockMovement, models.StockBatch
    sold = dict(db.query(A.batch_id, func.sum(A.quantity)).join(M, M.id == A.movement_id)
                .filter(M.bill_id == bill_id, M.product_id == movement.product_id, M.movement_type == "sale")
                .group_by(A.batch_id).all())  # (Postgres cannot lock rows of a grouped query: lock them separately)
    taken = [(b, sold[b.id]) for b in db.query(B).filter(B.id.in_(list(sold) or [-1]))
             .order_by(B.expires_on.asc().nullslast(), B.id).with_for_update().all()]
    returned_before = dict(db.query(A.batch_id, func.sum(A.quantity)).join(M, M.id == A.movement_id)
                           .filter(M.bill_id == bill_id, M.product_id == movement.product_id, M.movement_type == "return")
                           .group_by(A.batch_id).all())
    left = units
    for b, qty in taken:
        room = min(-int(qty) - int(returned_before.get(b.id, 0)), b.received_quantity - b.remaining_quantity)
        n = min(left, max(room, 0))
        if n > 0:
            _allocate(db, movement, b, n)
            left -= n
        if left <= 0:
            break


    # Units that came from no batch go back to the unbatched stock (nothing to record).


def add_batch(db: Session, movement: models.StockMovement | None, product: models.Product, quantity: int, batch_number: str | None,
              manufactured_on: date | None, expires_on: date | None, user_id: int | None, unit_cost=None,
              supplier_reference: str | None = None, vendor_id: int | None = None) -> models.StockBatch:
    B = models.StockBatch
    t = finance.today_ist()
    loc = _loc(movement)
    if not batch_number:  # automatic number: delivery date + running number for the product
        n = db.query(func.count(B.id)).filter(B.product_id == product.id).scalar() + 1
        batch_number = f"{t:%Y%m%d}-{n}"
    if db.query(B.id).filter(B.product_id == product.id, B.location_id == loc, func.lower(B.batch_number) == batch_number.lower()).first():
        where = "" if loc == models.STORE_ID else " in the Godown"
        raise HTTPException(status_code=409, detail=f"{product.name} already has a batch numbered {batch_number}{where}")
    batch = B(product_id=product.id, batch_number=batch_number, location_id=loc, manufactured_on=manufactured_on, expires_on=expires_on,
              received_quantity=quantity, remaining_quantity=quantity, received_on=t,
              movement_id=movement.id if movement is not None else None, created_by=user_id, unit_cost=unit_cost,
              supplier_reference=supplier_reference, vendor_id=vendor_id)
    db.add(batch)
    return batch


def adjust_batch(db: Session, movement: models.StockMovement, batch_id: int, change: int) -> models.StockBatch:
    b = db.query(models.StockBatch).filter(models.StockBatch.id == batch_id).with_for_update().first()
    if b is None or b.product_id != movement.product_id:
        raise HTTPException(status_code=404, detail="Batch not found for this product")
    if b.location_id != _loc(movement):
        raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} is {'in the Godown' if b.location_id == models.GODOWN_ID else 'in the Store'}, "
                                                    "not at this location")
    if change < 0 and -change > b.remaining_quantity:
        raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} has only {b.remaining_quantity} unit(s) left")
    if change > 0 and b.remaining_quantity + change > b.received_quantity:
        raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} received {b.received_quantity} unit(s); "
                                                    f"it cannot hold more than that")
    _allocate(db, movement, b, change)
    return b


# ------------------------------------------------------------------ reading

def serialize(b: models.StockBatch, p: models.Product, today: date | None = None) -> dict:
    t = today or finance.today_ist()
    status = expiry_status(b.expires_on, b.remaining_quantity, t)
    return {"id": b.id, "batch_ref": f"GRZ-BATCH-{b.id:05d}", "batch_number": b.batch_number,
            "unit_cost": float(b.unit_cost) if b.unit_cost is not None else None, "supplier_reference": b.supplier_reference,
            "product": {"id": p.id, "name": p.name, "category": p.category, "barcode": p.barcode, "is_active": p.is_active,
                        "unit": p.unit},
            "manufactured_on": b.manufactured_on.isoformat() if b.manufactured_on else None,
            "expires_on": b.expires_on.isoformat() if b.expires_on else None,
            "days_to_expiry": (b.expires_on - t).days if b.expires_on else None,
            "received_quantity": b.received_quantity, "remaining_quantity": b.remaining_quantity,
            "received_on": b.received_on.isoformat(), "status": status, "status_label": STATUS_LABEL[status],
            "location_id": b.location_id, "location": "Store" if b.location_id == models.STORE_ID else "Godown"}


def product_summaries(db: Session, product_ids: list[int], today: date | None = None) -> dict[int, dict]:
    """Per product, from batches with units left:
      next_expiry / expiry_status - the nearest expiry date that has not passed yet and its status; when every dated
        batch has expired, the earliest expired date with status "expired"; "no_expiry" when no batch with units left has
        an expiry date;
      batches_recorded (all batches ever, used up included), batches_in_stock, units_in_batches, units_expired,
      units_expiring_7_days."""
    if not product_ids:
        return {}
    t = today or finance.today_ist()
    B = models.StockBatch
    out: dict[int, dict] = {pid: {"next_expiry": None, "expiry_status": "no_expiry", "batches_recorded": 0, "batches_in_stock": 0,
                                  "units_in_batches": 0, "units_expired": 0, "units_expiring_7_days": 0, "earliest_expired": None}
                            for pid in product_ids}
    store = B.location_id == models.STORE_ID
    for pid, n in db.query(B.product_id, func.count(B.id)).filter(B.product_id.in_(product_ids), store).group_by(B.product_id):
        out[pid]["batches_recorded"] = n
    for b in (db.query(B).filter(B.product_id.in_(product_ids), store, B.remaining_quantity > 0)
              .order_by(B.expires_on.asc().nullslast(), B.id)):
        s = out[b.product_id]
        s["batches_in_stock"] += 1
        s["units_in_batches"] += b.remaining_quantity
        st = expiry_status(b.expires_on, b.remaining_quantity, t)
        if st == "expired":
            s["units_expired"] += b.remaining_quantity
            s["earliest_expired"] = s["earliest_expired"] or b.expires_on.isoformat()
        elif st in ("expiring_today", "expiring_soon"):
            s["units_expiring_7_days"] += b.remaining_quantity
        if s["next_expiry"] is None and b.expires_on is not None and b.expires_on >= t:
            s["next_expiry"], s["expiry_status"] = b.expires_on.isoformat(), st
    for s in out.values():
        if s["next_expiry"] is None and s["earliest_expired"]:  # every dated batch with stock has expired
            s["next_expiry"], s["expiry_status"] = s["earliest_expired"], "expired"
        s["has_expired_stock"] = s["units_expired"] > 0
    return out


def product_expiry_filter(db: Session, query, status: str, today: date):
    """Restrict a Product query the way the Next expiry column reads: expired = has expired units left; expiring
    today / soon / valid = by the nearest upcoming expiry (valid also needs no expired units); no_expiry = no batch with
    units left has an expiry date (products without batches included)."""
    B, P = models.StockBatch, models.Product
    soon = date.fromordinal(today.toordinal() + SOON_DAYS)
    store = B.location_id == models.STORE_ID
    upcoming = (db.query(B.product_id, func.min(B.expires_on).label("d")).filter(store, B.remaining_quantity > 0, B.expires_on >= today)
                .group_by(B.product_id).subquery())
    expired = db.query(B.id).filter(B.product_id == P.id, store, B.remaining_quantity > 0, B.expires_on < today).exists()
    dated = db.query(B.id).filter(B.product_id == P.id, store, B.remaining_quantity > 0, B.expires_on.isnot(None)).exists()
    query = query.outerjoin(upcoming, upcoming.c.product_id == P.id)
    return {"expired": query.filter(expired), "expiring_today": query.filter(upcoming.c.d == today),
            "expiring_soon": query.filter(upcoming.c.d > today, upcoming.c.d <= soon),
            "valid": query.filter(upcoming.c.d > soon, ~expired), "no_expiry": query.filter(~dated)}[status]


def status_filter(q, status: str, today: date):
    """Restrict a StockBatch query to one expiry status (batches with units left)."""
    B = models.StockBatch
    q = q.filter(B.remaining_quantity > 0)
    soon = date.fromordinal(today.toordinal() + SOON_DAYS)
    return {"expired": q.filter(B.expires_on < today), "expiring_today": q.filter(B.expires_on == today),
            "expiring_soon": q.filter(B.expires_on > today, B.expires_on <= soon), "valid": q.filter(B.expires_on > soon),
            "no_expiry": q.filter(B.expires_on.is_(None))}[status]


def summary(db: Session, today: date | None = None, product_id: int | None = None) -> dict:
    """Batches and units by expiry status (only batches with units left), plus unbatched units of counted products."""
    t = today or finance.today_ist()
    B, P = models.StockBatch, models.Product
    base = db.query(B).join(P, P.id == B.product_id).filter(P.is_active.is_(True), B.location_id == models.STORE_ID)
    if product_id:
        base = base.filter(B.product_id == product_id)
    out = {}
    for s in STATUSES:
        q = status_filter(base, s, t)
        out[s] = {"batches": q.count(), "units": int(q.with_entities(func.coalesce(func.sum(B.remaining_quantity), 0)).scalar())}
    in_batches = dict(base.filter(B.remaining_quantity > 0).with_entities(B.product_id, func.sum(B.remaining_quantity))
                      .group_by(B.product_id).all())
    pq = db.query(P.id, P.stock_quantity).filter(P.is_active.is_(True), P.stock_quantity > 0)
    if product_id:
        pq = pq.filter(P.id == product_id)
    out["unbatched_units"] = int(sum(max(0, stock - int(in_batches.get(pid, 0))) for pid, stock in pq.all()))
    out["as_of"] = t.isoformat()
    out["soon_days"] = SOON_DAYS
    return out


DATE_ORDER_ERROR = "Expiry date must be later than manufacturing date."


def check_dates(manufactured_on: date | None, expires_on: date | None, allow_past_expiry: bool) -> None:
    t = finance.today_ist()
    if manufactured_on and manufactured_on > t:
        raise ValueError("The manufacturing date cannot be in the future")
    if manufactured_on and expires_on and expires_on <= manufactured_on:  # strictly later: the same day is not allowed
        raise ValueError(DATE_ORDER_ERROR)
    if expires_on and not allow_past_expiry and expires_on < t:
        raise ValueError("This expiry date has already passed: expired goods should not be received into stock")
    if expires_on and expires_on.year > t.year + 20:
        raise ValueError("Check the expiry date: it is more than 20 years away")


def unbatched_units(db: Session, product: models.Product) -> int:
    B = models.StockBatch
    in_batches = (db.query(func.coalesce(func.sum(B.remaining_quantity), 0))
                  .filter(B.product_id == product.id, B.location_id == models.STORE_ID).scalar())
    return max(0, (product.stock_quantity or 0) - int(in_batches))


# ------------------------------------------------------------------------------------- purchase cost of a batch

def lineage(db: Session, batch: models.StockBatch) -> list[models.StockBatch]:
    """The same purchase lot at every location: the batch it was moved from (source_batch_id, up to the original
    delivery) and every batch moved out of those. They share one purchase cost."""
    B = models.StockBatch
    root = batch
    seen = {root.id}
    while root.source_batch_id is not None and root.source_batch_id not in seen:
        root = db.get(B, root.source_batch_id)
        seen.add(root.id)
    group, frontier = [root], [root.id]
    while frontier:
        kids = db.query(B).filter(B.source_batch_id.in_(frontier)).all()
        kids = [k for k in kids if k.id not in {g.id for g in group}]
        group += kids
        frontier = [k.id for k in kids]
    return group


def set_cost(db: Session, batch_id: int, unit_cost, reason: str, actor_email: str, actor_id: int | None) -> dict:
    """Record (or correct) what the shop paid per unit for a batch. Applied to the whole purchase lot (lineage) that
    has the same recorded cost, never to batches with a different cost. Refused for a batch whose cost is on a posted
    supplier invoice (correct the invoice instead). The ledger is never rewritten: for the original delivery a separate,
    labelled adjustment (Dr/Cr Inventory, Cr/Dr Goods Received Not Invoiced) is posted today for the difference, as
    goods_received would have posted at the time. The caller commits."""
    from app.services import audit, ledger
    B, IL, PI = models.StockBatch, models.PurchaseInvoiceLine, models.PurchaseInvoice
    batch = db.query(B).filter(B.id == batch_id).with_for_update().first()
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")
    new = ledger.money(unit_cost)
    old = batch.unit_cost
    group = [b for b in lineage(db, batch) if b.unit_cost == old or (b.unit_cost is None and old is None)]
    ids = [b.id for b in group]
    invoiced = (db.query(PI.invoice_number, IL.unit_cost).join(PI, PI.id == IL.invoice_id)
                .filter(IL.batch_id.in_(ids), PI.status != "cancelled").first())
    if invoiced is not None:
        raise HTTPException(status_code=409, detail=f"This batch is on supplier invoice {invoiced[0]} at ₹{invoiced[1]} per unit. "
                                                    "Its cost comes from that invoice: correct the invoice instead.")
    if old is not None and ledger.money(old) == new:
        raise HTTPException(status_code=409, detail=f"The purchase cost is already ₹{new}")
    rep = db.query(models.DamageRecovery.damage_id).filter(models.DamageRecovery.batch_id.in_(ids)).first()
    if rep is not None:
        raise HTTPException(status_code=409, detail=f"This batch is a vendor's replacement for damaged stock DMG-{rep[0]:05d}: "
                                                    "its cost is the damaged units' cost and cannot be changed here")
    product = db.get(models.Product, batch.product_id)
    now, entries = models.utcnow(), []
    for b in group:
        db.query(B).filter(B.id == b.id).with_for_update().first()
        b.unit_cost, b.updated_at, b.updated_by = new, now, actor_id
    db.flush()
    for b in group:  # only the original delivery of the lot was posted (or skipped for want of a cost) as goods received
        mv = db.get(models.StockMovement, b.movement_id) if b.movement_id else None
        if b.source_batch_id is not None or mv is None or mv.movement_type != "received" or mv.quantity_change <= 0:
            continue
        diff = ledger.money((new - (old or 0)) * mv.quantity_change)
        if diff == 0:
            continue
        n = db.query(models.JournalEntry.id).filter(models.JournalEntry.source_key.like(f"batch:{b.id}:cost:%")).count() + 1
        up = diff > 0
        e = ledger.post(db, entry_date=finance.today_ist(), source_type="batch_cost", source_id=b.id,
                        description=f"Purchase cost {'recorded' if old is None else 'corrected'} for {product.name} batch {b.batch_number}: "
                                    f"{'none' if old is None else f'₹{old}'} → ₹{new} × {mv.quantity_change}",
                        lines=[("inventory", diff if up else 0, 0 if up else -diff, f"Batch {b.batch_number}"),
                               ("grni", 0 if up else -diff, diff if up else 0, reason)],
                        source_key=f"batch:{b.id}:cost:{n}", actor_id=actor_id)
        if e is not None:
            entries.append(f"JE-{e.id:06d}")
    from app.services import damage   # damaged units of this lot already written off (or waiting for this cost)
    entries += damage.catch_up_cost(db, ids, old, new, actor_id)
    pending_damage = damage.refresh_pending_costs(db, batch_ids=ids)   # reports waiting for approval now see this cost
    from app.services import costing   # units of this lot already sold (and refunded) at an unknown or different cost
    entries += costing.catch_up_sales(db, ids, actor_id)
    audit.record(db, actor_email, "BATCH_COST_SET" if old is None else "BATCH_COST_CORRECTED", module="inventory",
                 entity_type="stock_batch", entity_id=batch.id, reason=reason,
                 details=f"#{product.id} {product.name} batch {batch.batch_number}: purchase cost {'not recorded' if old is None else f'₹{old}'} "
                         f"-> ₹{new} (batches {', '.join(map(str, ids))})" + (f"; ledger {', '.join(entries)}" if entries else "")
                         + (f"; pending damage {', '.join(f'DMG-{d:05d}' for d in pending_damage)} now valued at this cost" if pending_damage else ""),
                 old={"unit_cost": None if old is None else str(old), "batch_ids": ids},
                 new={"unit_cost": str(new), "batch_ids": ids, "journal_entries": entries, "pending_damage_reports": pending_damage})
    return {"batch_id": batch.id, "unit_cost": float(new), "previous_cost": None if old is None else float(old), "updated_batches": ids,
            "journal_entries": entries, "pending_damage_reports": pending_damage, "updated_at": now.isoformat()}
