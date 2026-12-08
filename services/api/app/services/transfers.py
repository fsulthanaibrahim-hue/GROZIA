"""Stock transfers between the Store and the Godown.

  create    Store Manager or Owner: products and quantities from one location to the other   -> pending_approval
  approve   Owner only (never the Manager, so nobody approves a Manager's own request): the approved quantity of each
            line (0 .. requested)                                                              -> approved
  reject    Owner only, with a reason                                                          -> rejected
  dispatch  Store Manager or Owner, after approval: units actually sent (0 .. approved, and no more than the source
            holds, never expired units). The source location loses them now: one transfer_out ledger entry per line,
            batches first-expiry-first-out (units in no batch first), recorded per batch       -> in_transit
  receive   Store Manager or Owner, at the destination: for every line received + damaged + missing = dispatched.
            Received units are added to the destination (one transfer_in entry per line), into batches with the same
            number and dates as the ones they left. Damaged and missing units stay recorded on the line; any of them
            make it a discrepancy, reported to the Owner                                       -> received / partially_received
  cancel    pending: the requester or the Owner; approved but not dispatched: the Owner only, with a reason. Goods in
            transit or received cannot be cancelled (they already moved; a new transfer moves them back)  -> cancelled

A line may name one source batch ("Move to Store" on a batch row): dispatch then sends units of exactly that batch, so
its number, dates and cost arrive unchanged. Expired batches are never transferred in either direction (they are written
off through Damage & Loss instead).

move_now  the Owner only: request, approve, dispatch and receive in one database transaction (every unit accepted). Each
          step is still recorded (statuses, ledger entries, audit), so the history reads the same as the long way round.
          A Store Manager's move always waits for the Owner's approval.

Every step locks the transfer row and checks its status first, so a repeated click or a second user gets a clear
error and stock is moved exactly once. Quantities, statuses and approvals are decided here, never taken from the
client. Each step is written to the audit log and notifies the people concerned."""
from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import finance, locations, notifications
from app.services.audit import record
from app.services.batches import _allocate

T, I, TB = models.StockTransfer, models.StockTransferItem, models.StockTransferBatch

STATUS_LABEL = {"pending_approval": "Pending approval", "approved": "Approved", "rejected": "Rejected",
                "in_transit": "In transit", "received": "Received", "partially_received": "Received with discrepancy",
                "cancelled": "Cancelled"}
OPEN = ("pending_approval", "approved", "in_transit")
MANAGERS = ("Owner", "Store Manager")


def ref(tid: int) -> str:
    return f"TR-{tid:05d}"


def _uid(db: Session, email: str) -> int:
    uid = db.query(models.User.id).filter(models.User.email == email).scalar()
    if uid is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    return uid


def _locked(db: Session, tid: int) -> models.StockTransfer:
    t = db.query(T).filter(T.id == tid).with_for_update().first()
    if t is None:
        raise HTTPException(status_code=404, detail="Transfer not found")
    return t


def _expect(t: models.StockTransfer, *allowed: str, action: str) -> None:
    if t.status not in allowed:
        raise HTTPException(status_code=409, detail=f"{ref(t.id)} is {STATUS_LABEL[t.status].lower()}: it cannot be {action}")


def _owners(db: Session) -> list[int]:
    return [u for (u,) in db.query(models.User.id).filter(models.User.role == "Owner", models.User.is_active.is_(True)).all()]


def _notify(db: Session, t: models.StockTransfer, user_ids, title: str, body: str, priority: str = "normal", skip: int | None = None) -> None:
    ids = [u for u in set(user_ids) if u and u != skip]
    notifications.notify(db, ids, kind="stock_transfer", title=title, body=body, link=f"/products/transfers/{t.id}", priority=priority)


def _route(t: models.StockTransfer) -> str:
    return f"{locations.name(t.from_location_id)} → {locations.name(t.to_location_id)}"


def _lock_products(db: Session, ids) -> dict[int, models.Product]:
    P = models.Product
    return {p.id: p for p in db.query(P).filter(P.id.in_(sorted(set(ids)))).order_by(P.id).with_for_update().all()}


# ----------------------------------------------------------------------------------------------------------- create

def _store_untouched(db: Session, p: models.Product) -> bool:
    """A product with no Store history at all (never counted, received, moved or sold there): its Store stock is
    genuinely 0, so a transfer may start tracking it. One that was sold while uncounted still needs a count first,
    because its real shelf quantity is unknown."""
    if p.stock_quantity is not None:
        return False
    moved = db.query(models.StockMovement.id).filter(models.StockMovement.product_id == p.id,
                                                     models.StockMovement.location_id == models.STORE_ID).first()
    sold = db.query(models.BillItem.id).filter(models.BillItem.product_id == p.id).first()
    return moved is None and sold is None


def _check_batch(db: Session, p: models.Product, batch_id: int, location_id: int, units: int, lock: bool = False) -> models.StockBatch:
    """The named source batch must be this product's, at the source location, not expired, with enough units left."""
    B = models.StockBatch
    q = db.query(B).filter(B.id == batch_id)
    b = (q.with_for_update() if lock else q).first()
    if b is None or b.product_id != p.id:
        raise HTTPException(status_code=422, detail=f"That batch does not belong to {p.name}")
    if b.location_id != location_id:
        raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} of {p.name} is not in the {locations.name(location_id)}")
    if b.expires_on is not None and b.expires_on < finance.today_ist():
        raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} of {p.name} expired on {b.expires_on:%d %b %Y}: expired "
                                                    "stock is never transferred. Report it in Damage & Loss for write-off.")
    if units > b.remaining_quantity:
        raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} of {p.name} has only {b.remaining_quantity} unit(s) "
                                                    f"in the {locations.name(location_id)}, so {units} cannot be moved")
    return b



def create(db: Session, user: dict, *, from_location: int, to_location: int, items: list[dict], reason: str,
           notes: str | None, client_request_id=None) -> models.StockTransfer:
    if user.get("role") not in MANAGERS:
        raise HTTPException(status_code=403, detail="Only a Store Manager or the Owner can request a stock transfer")
    if from_location == to_location:
        raise HTTPException(status_code=422, detail="Choose two different locations")
    for loc in (from_location, to_location):
        if db.get(models.StockLocation, loc) is None:
            raise HTTPException(status_code=422, detail="Unknown location")
    if client_request_id is not None:
        done = db.query(T).filter(T.client_request_id == client_request_id).first()
        if done is not None:
            return done
    if not items:
        raise HTTPException(status_code=422, detail="Add at least one product")
    ids = [i["product_id"] for i in items]
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=422, detail="Each product can be listed once per transfer")
    prods = _lock_products(db, ids)
    for i in items:
        p = prods.get(i["product_id"])
        if p is None:
            raise HTTPException(status_code=404, detail="Product not found")
        if not p.is_active:
            raise HTTPException(status_code=409, detail=f"{p.name} is no longer on sale")
        have = locations.quantity(db, p, from_location)
        if have is None:
            raise HTTPException(status_code=409, detail=f"{p.name}'s {locations.name(from_location)} stock was never counted: count it first")
        if i["quantity"] > have:
            raise HTTPException(status_code=409, detail=f"{p.name}: only {have} unit(s) in the {locations.name(from_location)}, "
                                                        f"so {i['quantity']} cannot be requested")
        if to_location == models.STORE_ID and p.stock_quantity is None and not _store_untouched(db, p):
            raise HTTPException(status_code=409, detail=f"{p.name}'s Store stock was never counted: count it first, so the "
                                                        "transferred units add up correctly")
        if i.get("batch_id") is not None:
            _check_batch(db, p, i["batch_id"], from_location, i["quantity"])
    uid = _uid(db, user["sub"])
    t = T(from_location_id=from_location, to_location_id=to_location, status="pending_approval", reason=reason, notes=notes,
          requested_by=uid, requested_at=models.utcnow(), client_request_id=client_request_id)
    db.add(t)
    db.flush()
    for i in items:
        db.add(I(transfer_id=t.id, product_id=i["product_id"], requested_quantity=i["quantity"], note=i.get("note"),
                 source_batch_id=i.get("batch_id")))
    record(db, user["sub"], "TRANSFER_REQUEST", details=f"{ref(t.id)} {_route(t)}: " + ", ".join(
        f"{prods[i['product_id']].name} × {i['quantity']}" for i in items), entity_type="stock_transfer", entity_id=t.id,
        new={"status": t.status, "items": {str(i["product_id"]): i["quantity"] for i in items}}, reason=reason, module="inventory")
    _notify(db, t, _owners(db), f"Transfer {ref(t.id)} needs your approval",
            f"{_route(t)}, {len(items)} product(s), requested by {user['sub']}. Reason: {reason}", priority="high", skip=uid)
    return t


# ------------------------------------------------------------------------------------------------- Owner decision

def _owner_only(user: dict, what: str) -> None:
    if user.get("role") != "Owner":
        raise HTTPException(status_code=403, detail=f"Only the Owner can {what} a stock transfer")


def approve(db: Session, user: dict, tid: int, approved: dict[int, int] | None, note: str | None) -> models.StockTransfer:
    _owner_only(user, "approve")
    t = _locked(db, tid)
    _expect(t, "pending_approval", action="approved")
    lines = db.query(I).filter(I.transfer_id == t.id).order_by(I.id).all()
    approved = approved or {}
    unknown = set(approved) - {line.product_id for line in lines}
    if unknown:
        raise HTTPException(status_code=422, detail="Approved quantities can only be given for the products requested")
    for line in lines:
        q = approved.get(line.product_id, line.requested_quantity)
        if q < 0 or q > line.requested_quantity:
            raise HTTPException(status_code=422, detail=f"Approve between 0 and {line.requested_quantity} unit(s) per product")
        line.approved_quantity = q
    if not any(line.approved_quantity for line in lines):
        raise HTTPException(status_code=422, detail="Approve at least one unit, or reject the transfer")
    uid = _uid(db, user["sub"])
    t.status, t.decided_by, t.decided_at, t.decision_note = "approved", uid, models.utcnow(), note
    record(db, user["sub"], "TRANSFER_APPROVE", details=f"{ref(t.id)} {_route(t)}", entity_type="stock_transfer", entity_id=t.id,
           old={"status": "pending_approval"}, new={"status": "approved", "approved": {str(x.product_id): x.approved_quantity for x in lines}},
           reason=note, module="inventory")
    _notify(db, t, [t.requested_by], f"Transfer {ref(t.id)} approved", f"{_route(t)}: approved by the Owner. It can be dispatched now.", skip=uid)
    return t


def reject(db: Session, user: dict, tid: int, note: str) -> models.StockTransfer:
    _owner_only(user, "reject")
    t = _locked(db, tid)
    _expect(t, "pending_approval", action="rejected")
    uid = _uid(db, user["sub"])
    t.status, t.decided_by, t.decided_at, t.decision_note = "rejected", uid, models.utcnow(), note
    record(db, user["sub"], "TRANSFER_REJECT", details=f"{ref(t.id)} {_route(t)}", entity_type="stock_transfer", entity_id=t.id,
           old={"status": "pending_approval"}, new={"status": "rejected"}, reason=note, module="inventory")
    _notify(db, t, [t.requested_by], f"Transfer {ref(t.id)} rejected", f"{_route(t)}. Reason: {note}", skip=uid)
    return t


# --------------------------------------------------------------------------------------------------------- dispatch

def _take_for_transfer(db: Session, mv: models.StockMovement, product: models.Product, units: int, have: int) -> list[tuple[int | None, int]]:
    """Units leaving the source: units in no batch first, then batches first-expiry-first-out. Expired batches are never
    sent. Returns [(source batch id or None, units)]."""
    B = models.StockBatch
    today = finance.today_ist()
    open_batches = (db.query(B).filter(B.product_id == product.id, B.location_id == mv.location_id, B.remaining_quantity > 0)
                    .order_by(B.expires_on.asc().nullslast(), B.received_on, B.id).with_for_update().all())
    unbatched = max(0, have - sum(b.remaining_quantity for b in open_batches))
    out: list[tuple[int | None, int]] = []
    n = min(units, unbatched)
    if n:
        out.append((None, n))
    left = units - n
    for b in open_batches:
        if left <= 0:
            break
        if b.expires_on is not None and b.expires_on < today:
            continue
        k = min(left, b.remaining_quantity)
        _allocate(db, mv, b, -k)
        out.append((b.id, k))
        left -= k
    if left > 0:
        sendable = units - left
        raise HTTPException(status_code=409, detail=f"{product.name}: only {sendable} unit(s) in the {locations.name(mv.location_id)} "
                                                    f"can be sent (expired batches are never transferred)")
    return out


def dispatch(db: Session, user: dict, tid: int, quantities: dict[int, int] | None, note: str | None) -> models.StockTransfer:
    if user.get("role") not in MANAGERS:
        raise HTTPException(status_code=403, detail="Only a Store Manager or the Owner can dispatch a transfer")
    t = _locked(db, tid)
    _expect(t, "approved", action="dispatched")
    lines = db.query(I).filter(I.transfer_id == t.id).order_by(I.id).all()
    quantities = quantities or {}
    if set(quantities) - {line.product_id for line in lines}:
        raise HTTPException(status_code=422, detail="Dispatched quantities can only be given for the products of this transfer")
    for line in lines:
        q = quantities.get(line.product_id, line.approved_quantity)
        if q < 0 or q > line.approved_quantity:
            raise HTTPException(status_code=422, detail=f"Dispatch between 0 and the approved {line.approved_quantity} unit(s) per product")
        line.dispatched_quantity = q
    if not any(line.dispatched_quantity for line in lines):
        raise HTTPException(status_code=422, detail="Dispatch at least one unit, or ask the Owner to cancel the transfer")
    uid = _uid(db, user["sub"])
    prods = _lock_products(db, [line.product_id for line in lines])
    for line in lines:
        q = line.dispatched_quantity
        if not q:
            continue
        p = prods[line.product_id]
        have = locations.quantity(db, p, t.from_location_id, lock=True)
        if have is None or q > have:
            raise HTTPException(status_code=409, detail=f"{p.name}: only {have or 0} unit(s) in the {locations.name(t.from_location_id)} now, "
                                                        f"so {q} cannot be dispatched. Enter what is actually sent.")
        locations.set_quantity(db, p, t.from_location_id, have - q)
        mv = models.StockMovement(product_id=p.id, movement_type="transfer_out", quantity_change=-q, quantity_after=have - q,
                                  location_id=t.from_location_id, transfer_id=t.id, created_by=uid,
                                  reason=f"Transfer {ref(t.id)} to the {locations.name(t.to_location_id)}", reference=ref(t.id))
        db.add(mv)
        db.flush()
        if line.source_batch_id is not None:   # exactly the batch that was asked for
            b = _check_batch(db, p, line.source_batch_id, t.from_location_id, q, lock=True)
            _allocate(db, mv, b, -q)
            db.add(TB(item_id=line.id, source_batch_id=b.id, quantity=q))
            continue
        for bid, n in _take_for_transfer(db, mv, p, q, have):
            db.add(TB(item_id=line.id, source_batch_id=bid, quantity=n))
    t.status, t.dispatched_by, t.dispatched_at, t.dispatch_note = "in_transit", uid, models.utcnow(), note
    record(db, user["sub"], "TRANSFER_DISPATCH", details=f"{ref(t.id)} {_route(t)}", entity_type="stock_transfer", entity_id=t.id,
           old={"status": "approved"}, new={"status": "in_transit", "dispatched": {str(x.product_id): x.dispatched_quantity for x in lines}},
           reason=note, module="inventory")
    _notify(db, t, [t.requested_by, *_owners(db)], f"Transfer {ref(t.id)} dispatched",
            f"{_route(t)}: {sum(x.dispatched_quantity for x in lines)} unit(s) on the way. Receive them at the "
            f"{locations.name(t.to_location_id)}.", skip=uid)
    return t


# ---------------------------------------------------------------------------------------------------------- receive

def _dest_batch(db: Session, src: models.StockBatch, location_id: int, units: int, uid: int, mv: models.StockMovement) -> models.StockBatch:
    """The destination batch for units of `src`: the same batch number at the destination (topped up if it is already
    there with the same dates), otherwise a new batch carrying the source's number, dates, cost and supplier."""
    B = models.StockBatch
    d = (db.query(B).filter(B.product_id == src.product_id, B.location_id == location_id,
                            func.lower(B.batch_number) == src.batch_number.lower()).with_for_update().first())
    if d is not None and (d.expires_on != src.expires_on or d.manufactured_on != src.manufactured_on):
        raise HTTPException(status_code=409, detail=f"Batch {src.batch_number} already exists in the {locations.name(location_id)} "
                                                    "with different dates. Fix the batch dates first.")
    if d is None:
        d = B(product_id=src.product_id, batch_number=src.batch_number, manufactured_on=src.manufactured_on, expires_on=src.expires_on,
              received_quantity=units, remaining_quantity=0, received_on=finance.today_ist(), movement_id=mv.id, created_by=uid,
              unit_cost=src.unit_cost, supplier_reference=src.supplier_reference, location_id=location_id, source_batch_id=src.id)
        db.add(d)
        db.flush()
    else:
        d.received_quantity += units
    _allocate(db, mv, d, units)
    return d


def receive(db: Session, user: dict, tid: int, lines_in: dict[int, dict], note: str | None) -> models.StockTransfer:
    if user.get("role") not in MANAGERS:
        raise HTTPException(status_code=403, detail="Only a Store Manager or the Owner can receive a transfer")
    t = _locked(db, tid)
    _expect(t, "in_transit", action="received again" if t.status in ("received", "partially_received") else "received")
    lines = db.query(I).filter(I.transfer_id == t.id).order_by(I.id).all()
    sent = [x for x in lines if x.dispatched_quantity]
    if set(lines_in) - {x.product_id for x in sent}:
        raise HTTPException(status_code=422, detail="Received quantities can only be given for the products that were dispatched")
    for line in lines:
        if not line.dispatched_quantity:
            line.received_quantity = line.damaged_quantity = line.missing_quantity = 0
            continue
        r = lines_in.get(line.product_id)
        if r is None:
            raise HTTPException(status_code=422, detail="Enter the received, damaged and missing units of every product dispatched")
        got, dmg, miss = r.get("received", 0), r.get("damaged", 0), r.get("missing", 0)
        if min(got, dmg, miss) < 0 or got + dmg + miss != line.dispatched_quantity:
            p = db.get(models.Product, line.product_id)
            raise HTTPException(status_code=422, detail=f"{p.name}: received + damaged + missing must equal the "
                                                        f"{line.dispatched_quantity} unit(s) dispatched")
        line.received_quantity, line.damaged_quantity, line.missing_quantity = got, dmg, miss
        line.note = r.get("note") or line.note
    uid = _uid(db, user["sub"])
    prods = _lock_products(db, [x.product_id for x in sent])
    B = models.StockBatch
    for line in sent:
        p = prods[line.product_id]
        got = line.received_quantity
        allocs = db.query(TB).filter(TB.item_id == line.id).order_by(TB.id).all()
        left = got
        for a in allocs:  # accepted units fill the dispatched batches in dispatch order (earliest expiry first)
            a.received_quantity = min(left, a.quantity)
            left -= a.received_quantity
        if not got:
            continue
        have = locations.quantity(db, p, t.to_location_id, lock=True)
        if have is None and t.to_location_id == models.STORE_ID and _store_untouched(db, p):
            have = 0   # a new product's first stock on the shelf: the Store starts being tracked with this transfer
        if have is None:
            raise HTTPException(status_code=409, detail=f"{p.name}'s {locations.name(t.to_location_id)} stock was never counted: "
                                                        "count it first")
        locations.set_quantity(db, p, t.to_location_id, have + got)
        mv = models.StockMovement(product_id=p.id, movement_type="transfer_in", quantity_change=got, quantity_after=have + got,
                                  location_id=t.to_location_id, transfer_id=t.id, created_by=uid, reference=ref(t.id),
                                  reason=f"Transfer {ref(t.id)} from the {locations.name(t.from_location_id)}")
        db.add(mv)
        db.flush()
        for a in allocs:
            if a.received_quantity and a.source_batch_id is not None:
                a.dest_batch_id = _dest_batch(db, db.get(B, a.source_batch_id), t.to_location_id, a.received_quantity, uid, mv).id
    discrepancy = any((x.damaged_quantity or 0) + (x.missing_quantity or 0) for x in sent)
    t.status = "partially_received" if discrepancy else "received"
    t.received_by, t.received_at, t.receive_note = uid, models.utcnow(), note
    summary = {str(x.product_id): {"received": x.received_quantity, "damaged": x.damaged_quantity, "missing": x.missing_quantity} for x in sent}
    record(db, user["sub"], "TRANSFER_RECEIVE", details=f"{ref(t.id)} {_route(t)}" + (" (discrepancy)" if discrepancy else ""),
           entity_type="stock_transfer", entity_id=t.id, old={"status": "in_transit"}, new={"status": t.status, "lines": summary},
           reason=note, module="inventory")
    if discrepancy:
        lost = ", ".join(f"{prods[x.product_id].name}: {x.damaged_quantity} damaged, {x.missing_quantity} missing" for x in sent
                         if (x.damaged_quantity or 0) + (x.missing_quantity or 0))
        _notify(db, t, [*_owners(db), t.requested_by], f"Transfer {ref(t.id)} received with a discrepancy",
                f"{_route(t)}. {lost}.", priority="high", skip=uid)
    else:
        _notify(db, t, [*_owners(db), t.requested_by], f"Transfer {ref(t.id)} received",
                f"{_route(t)}: every dispatched unit arrived.", skip=uid)
    return t


# ----------------------------------------------------------------------------------------------------------- cancel

def cancel(db: Session, user: dict, tid: int, reason: str) -> models.StockTransfer:
    if user.get("role") not in MANAGERS:
        raise HTTPException(status_code=403, detail="Only a Store Manager or the Owner can cancel a transfer")
    t = _locked(db, tid)
    _expect(t, "pending_approval", "approved", action="cancelled (goods that have left the source are received, then moved back "
                                                     "with a new transfer)" if t.status in ("in_transit",) else "cancelled")
    uid = _uid(db, user["sub"])
    if user.get("role") != "Owner":
        if t.status == "approved":
            raise HTTPException(status_code=403, detail="An approved transfer can be cancelled by the Owner only")
        if t.requested_by != uid:
            raise HTTPException(status_code=403, detail="Only the person who requested it (or the Owner) can cancel this transfer")
    old = t.status
    t.status, t.cancelled_by, t.cancelled_at, t.cancel_reason = "cancelled", uid, models.utcnow(), reason
    record(db, user["sub"], "TRANSFER_CANCEL", details=f"{ref(t.id)} {_route(t)}", entity_type="stock_transfer", entity_id=t.id,
           old={"status": old}, new={"status": "cancelled"}, reason=reason, module="inventory")
    _notify(db, t, [t.requested_by, *_owners(db)], f"Transfer {ref(t.id)} cancelled", f"{_route(t)}. Reason: {reason}", skip=uid)
    return t


# ---------------------------------------------------------------------------------------------------------- reading

def move_now(db: Session, user: dict, t: models.StockTransfer, note: str | None) -> models.StockTransfer:
    """The Owner's one-step move of a transfer just requested: approved, dispatched and received in full, in the
    caller's transaction (nothing is saved unless every step succeeds)."""
    _owner_only(user, "move stock without approval: send it as a request, or ask the Owner to")
    approve(db, user, t.id, None, note or "Moved directly by the Owner")
    db.flush()
    dispatch(db, user, t.id, None, note)
    db.flush()   # the session does not autoflush: receive reads the dispatched batch rows
    lines = db.query(I).filter(I.transfer_id == t.id, I.dispatched_quantity > 0).all()
    return receive(db, user, t.id, {x.product_id: {"received": x.dispatched_quantity} for x in lines}, note)


def _batch_label(db: Session, batch_id: int | None) -> dict | None:
    b = db.get(models.StockBatch, batch_id) if batch_id else None
    return {"id": b.id, "batch_number": b.batch_number, "expires_on": b.expires_on.isoformat() if b.expires_on else None} if b else None


def serialize(db: Session, t: models.StockTransfer, full: bool = False) -> dict:
    lines = db.query(I).filter(I.transfer_id == t.id).order_by(I.id).all()
    ids = {t.requested_by, t.decided_by, t.dispatched_by, t.received_by, t.cancelled_by} - {None}
    emails = dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_(ids)).all()) if ids else {}
    prods = {p.id: p for p in db.query(models.Product).filter(models.Product.id.in_([x.product_id for x in lines] or [-1]))}
    at = lambda d: d.isoformat() if d else None  # noqa: E731
    out = {"id": t.id, "ref": ref(t.id), "status": t.status, "status_label": STATUS_LABEL[t.status],
           "from": {"id": t.from_location_id, "name": locations.name(t.from_location_id)},
           "to": {"id": t.to_location_id, "name": locations.name(t.to_location_id)},
           "reason": t.reason, "notes": t.notes, "requested_by": emails.get(t.requested_by), "requested_at": at(t.requested_at),
           "decided_by": emails.get(t.decided_by), "decided_at": at(t.decided_at), "decision_note": t.decision_note,
           "dispatched_by": emails.get(t.dispatched_by), "dispatched_at": at(t.dispatched_at), "dispatch_note": t.dispatch_note,
           "received_by": emails.get(t.received_by), "received_at": at(t.received_at), "receive_note": t.receive_note,
           "cancelled_by": emails.get(t.cancelled_by), "cancelled_at": at(t.cancelled_at), "cancel_reason": t.cancel_reason,
           "has_discrepancy": t.status == "partially_received",
           "totals": {k: sum((getattr(x, f"{k}_quantity") or 0) for x in lines)
                      for k in ("requested", "approved", "dispatched", "received", "damaged", "missing")},
           "items": [{"id": x.id, "product_id": x.product_id, "name": prods[x.product_id].name, "unit": prods[x.product_id].unit,
                      "image_url": prods[x.product_id].image_url, "requested": x.requested_quantity, "approved": x.approved_quantity,
                      "dispatched": x.dispatched_quantity, "received": x.received_quantity, "damaged": x.damaged_quantity,
                      "missing": x.missing_quantity, "note": x.note,
                      "requested_batch": _batch_label(db, x.source_batch_id)} for x in lines]}
    if full:
        B = models.StockBatch
        per_item = defaultdict(list)
        for a in db.query(TB).filter(TB.item_id.in_([x.id for x in lines] or [-1])).order_by(TB.id):
            b = db.get(B, a.source_batch_id) if a.source_batch_id else None
            per_item[a.item_id].append({"batch_number": b.batch_number if b else None, "expires_on": at(b.expires_on) if b else None,
                                        "quantity": a.quantity, "received": a.received_quantity})
        moves = defaultdict(list)
        for m in (db.query(models.StockMovement).filter(models.StockMovement.transfer_id == t.id)
                  .order_by(models.StockMovement.id)):
            moves[m.product_id].append({"location": locations.name(m.location_id), "type": m.movement_type,
                                        "before": m.quantity_after - m.quantity_change, "after": m.quantity_after,
                                        "change": m.quantity_change, "at": at(m.created_at)})
        for it in out["items"]:
            it["batches"] = per_item.get(it["id"], [])
            it["stock_moves"] = moves.get(it["product_id"], [])
            src = prods[it["product_id"]]
            it["available_at_source"] = locations.quantity(db, src, t.from_location_id)
        out["history"] = [{"action": a.action, "by": a.user_email, "at": a.created_at.isoformat() + "Z" if a.created_at else None,
                           "reason": a.reason}
                          for a in db.query(models.AuditLog).filter(models.AuditLog.entity_type == "stock_transfer",
                                                                    models.AuditLog.entity_id == str(t.id)).order_by(models.AuditLog.id)]
    return out


def counts(db: Session) -> dict:
    rows = dict(db.query(T.status, func.count(T.id)).group_by(T.status).all())
    return {s: int(rows.get(s, 0)) for s in models.TRANSFER_STATUSES}
