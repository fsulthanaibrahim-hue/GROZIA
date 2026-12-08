"""One-time consolidation: move all eligible Store stock into the Godown, as ONE recorded stock transfer.

It goes through the ordinary transfer service (app.services.transfers): request -> Owner approval -> dispatch ->
receipt, in one database transaction (the Owner's "move now"). So every unit leaves the Store through a transfer_out
ledger entry and arrives in the Godown through a transfer_in entry, batch by batch (each Store batch arrives as a
Godown batch with the same number, manufacturing and expiry dates, cost and supplier; units counted before batches were
recorded arrive as units without a batch). Nothing is merged, created or deleted; the total stays the same.

Not moved (reported in the preview, left exactly where they are):
  * expired batches: expired stock is never transferred; write it off in Damage & Loss;
  * units under a pending damage report in the Store (the Owner decides the report first);
  * archived products, products never counted in the Store, products with no units on the shelf.

Safety: GET preview reads only. POST executes only for the Owner, with confirm=true and the preview's own total
(expected_units), so stock that changed after the preview is refused instead of moved blindly. It runs under an
advisory lock and a fixed client_request_id, so it can run once only: a second attempt is refused and names the
transfer that did it."""
import uuid
from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app import models
from app.services import finance, locations, transfers

KEY = uuid.uuid5(uuid.NAMESPACE_URL, "grozia:store-to-godown-consolidation:v1")
REASON = "Initial Store stock consolidation into Godown"
NOTES = "Bulk Store-to-Godown migration: every eligible Store batch moved with its batch number, dates and cost."
LOCK = 7_204_301   # pg_advisory_xact_lock key for this operation

P, B, L, T, I = models.Product, models.StockBatch, models.LocationStock, models.StockTransfer, models.StockTransferItem


def done(db: Session) -> models.StockTransfer | None:
    return db.query(T).filter(T.client_request_id == KEY).first()


def preview(db: Session) -> dict:
    """What would move, product by product and batch by batch, and what stays and why. Changes nothing."""
    today = finance.today_ist()
    prior = done(db)
    prods = db.query(P).order_by(P.id).all()
    ids = [p.id for p in prods]
    godown = locations.godown_quantities(db, ids)
    open_b = defaultdict(list)
    for b in (db.query(B).filter(B.product_id.in_(ids or [-1]), B.location_id == models.STORE_ID, B.remaining_quantity > 0)
              .order_by(B.expires_on.asc().nullslast(), B.received_on, B.id)):
        open_b[b.product_id].append(b)
    damage = dict(db.query(models.DamageReport.product_id, func.sum(models.DamageReport.quantity))
                  .filter(models.DamageReport.status == "pending", models.DamageReport.location_id == models.STORE_ID)
                  .group_by(models.DamageReport.product_id).all())
    # Godown batches that would clash (same number, different dates) would stop the move: listed as blockers
    gb = {(b.product_id, b.batch_number.lower()): b for b in db.query(B).filter(B.location_id == models.GODOWN_ID)}

    moving, excluded, blockers = [], [], []
    for p in prods:
        store = p.stock_quantity
        batches = open_b.get(p.id, [])
        expired = [b for b in batches if b.expires_on is not None and b.expires_on < today]
        good = [b for b in batches if b not in expired]
        unbatched = max(0, (store or 0) - sum(b.remaining_quantity for b in batches))
        exp_units = sum(b.remaining_quantity for b in expired)
        base = {"product_id": p.id, "name": p.name, "unit": p.unit, "barcode": p.barcode, "store_before": store,
                "godown_before": godown.get(p.id, 0)}
        reason = None
        if not p.is_active:
            reason = "Archived product: not moved (restore it first if its stock is still usable)"
        elif store is None:
            reason = "Store stock was never counted"
        elif store <= 0:
            reason = "No units in the Store"
        elif damage.get(p.id):
            reason = f"{int(damage[p.id])} unit(s) are under a pending damage report: decide it in Damage & Loss first"
        qty = unbatched + sum(b.remaining_quantity for b in good)
        if reason is None and qty == 0:
            reason = "Every unit in the Store is in an expired batch"
        if reason:
            if store:
                excluded.append({**base, "units": store, "reason": reason,
                                 "expired_batches": [_b(b, today) for b in expired]})
            continue
        for b in good:
            clash = gb.get((p.id, b.batch_number.lower()))
            if clash is not None and (clash.expires_on != b.expires_on or clash.manufactured_on != b.manufactured_on):
                blockers.append(f"{p.name}: batch {b.batch_number} already exists in the Godown with different dates")
        moving.append({**base, "move": qty, "unbatched_units": unbatched, "batches": [_b(b, today) for b in good],
                       "store_after": store - qty, "godown_after": godown.get(p.id, 0) + qty})
        if expired:
            excluded.append({**base, "units": exp_units, "reason": "Expired batch(es): stay in the Store, not for sale. Write them off in Damage & Loss",
                             "expired_batches": [_b(b, today) for b in expired]})

    def per_unit(rows, key) -> dict:
        out = defaultdict(int)
        for r in rows:
            out[r["unit"]] += r[key] or 0
        return dict(out)

    store_all = [{"unit": p.unit, "q": p.stock_quantity} for p in prods if (p.stock_quantity or 0) > 0]
    store_now = defaultdict(int)
    for r in store_all:
        store_now[r["unit"]] += r["q"]
    moved = per_unit(moving, "move")
    open_t = [{"ref": transfers.ref(t.id), "status": transfers.STATUS_LABEL[t.status], "from": locations.name(t.from_location_id),
               "to": locations.name(t.to_location_id)} for t in db.query(T).filter(T.status.in_(transfers.OPEN)).order_by(T.id)]
    return {
        "already_done": None if prior is None else {"id": prior.id, "ref": transfers.ref(prior.id), "status": prior.status,
                                                    "at": prior.received_at.isoformat() if prior.received_at else None},
        "as_of": today.isoformat(),
        "products_checked": len(prods), "products_moving": len(moving),
        "batches_moving": sum(len(m["batches"]) for m in moving),
        "units_moving": sum(m["move"] for m in moving),
        "moving_by_unit": moved,
        "store_before_by_unit": dict(store_now),
        "store_after_by_unit": {u: store_now[u] - moved.get(u, 0) for u in store_now},
        "godown_before_by_unit": per_unit([{"unit": m["unit"], "g": m["godown_before"]} for m in moving], "g"),
        "moving": moving, "excluded": excluded, "blockers": blockers, "open_transfers": open_t,
    }


def _b(b: models.StockBatch, today) -> dict:
    return {"id": b.id, "batch_number": b.batch_number, "units": b.remaining_quantity,
            "manufactured_on": b.manufactured_on.isoformat() if b.manufactured_on else None,
            "expires_on": b.expires_on.isoformat() if b.expires_on else None,
            "days_to_expiry": (b.expires_on - today).days if b.expires_on else None,
            "unit_cost": float(b.unit_cost) if b.unit_cost is not None else None}


def execute(db: Session, user: dict, expected_units: int) -> models.StockTransfer:
    """Run the consolidation once (Owner only). The caller commits; any failure leaves everything as it was."""
    if user.get("role") != "Owner":
        raise HTTPException(status_code=403, detail="Only the Owner can move all Store stock to the Godown")
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK})   # one run at a time
    prior = done(db)
    if prior is not None:
        raise HTTPException(status_code=409, detail=f"The Store stock was already moved to the Godown by transfer {transfers.ref(prior.id)}. "
                                                    "It runs only once.")
    plan = preview(db)
    if plan["blockers"]:
        raise HTTPException(status_code=409, detail="Nothing was moved: " + "; ".join(plan["blockers"]))
    if not plan["moving"]:
        raise HTTPException(status_code=409, detail="There is no eligible Store stock to move")
    if plan["units_moving"] != expected_units:
        raise HTTPException(status_code=409, detail=f"Stock changed since the preview ({expected_units} unit(s) then, "
                                                    f"{plan['units_moving']} now). Nothing was moved: review the preview again.")
    t = transfers.create(db, user, from_location=models.STORE_ID, to_location=models.GODOWN_ID,
                         items=[{"product_id": m["product_id"], "quantity": m["move"],
                                 "note": f"Consolidation: {m['move']} of {m['store_before']} in the Store"} for m in plan["moving"]],
                         reason=REASON, notes=NOTES, client_request_id=KEY)
    db.flush()
    t = transfers.move_now(db, user, t, "Bulk Store-to-Godown consolidation, confirmed by the Owner")
    # every line must have arrived in full (no damaged / missing in a bulk move)
    short = [x for x in db.query(I).filter(I.transfer_id == t.id) if x.received_quantity != x.requested_quantity]
    if short:
        raise HTTPException(status_code=409, detail="Nothing was moved: some units could not be transferred")
    return t
