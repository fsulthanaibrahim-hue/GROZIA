"""Read-only views of the two-location inventory (Inventory page): what is in the Godown, what is in the Store, the
stock ledger across all products, the summary cards and the expiry plan.

Store stock is products.stock_quantity; Godown stock is location_stock; batches and ledger entries carry their
location_id. Nothing here changes stock: moving units between the locations goes through app.services.transfers, and
the expiry plan's suggestions are only suggestions (a person confirms every move or write-off).

Quantities are only added up within one unit of measurement (pieces, kg, litres ... are reported separately)."""
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app import models
from app.services import batches as batch_svc
from app.services import finance, locations, transfers
from app.services.stock import MOVEMENT_LABEL
from app.utils.pagination import PageParams, envelope, paginate

STORE, GODOWN = models.STORE_ID, models.GODOWN_ID
P, B, L, M = models.Product, models.StockBatch, models.LocationStock, models.StockMovement

# Expiry buckets used by the Inventory page (the 7-day one is the one used everywhere else in GROZIA)
BUCKETS = ("expired", "expiring_today", "expiring_7", "expiring_30", "valid", "no_expiry")
BUCKET_LABEL = {"expired": "Expired", "expiring_today": "Expires today", "expiring_7": "Expiring in 7 days",
                "expiring_30": "Expiring in 30 days", "valid": "Valid", "no_expiry": "No expiry date"}


def bucket(expires_on: date | None, today: date) -> str:
    if expires_on is None:
        return "no_expiry"
    days = (expires_on - today).days
    if days < 0:
        return "expired"
    if days == 0:
        return "expiring_today"
    if days <= batch_svc.SOON_DAYS:
        return "expiring_7"
    if days <= 30:
        return "expiring_30"
    return "valid"


def _bucket_filter(q, name: str, today: date):
    """Restrict a StockBatch query (units left) to one bucket."""
    q = q.filter(B.remaining_quantity > 0)
    d7, d30 = today + timedelta(days=batch_svc.SOON_DAYS), today + timedelta(days=30)
    return {"expired": q.filter(B.expires_on < today), "expiring_today": q.filter(B.expires_on == today),
            "expiring_7": q.filter(B.expires_on > today, B.expires_on <= d7),
            "expiring_30": q.filter(B.expires_on > d7, B.expires_on <= d30),
            "valid": q.filter(B.expires_on > d30), "no_expiry": q.filter(B.expires_on.is_(None))}[name]


def _status(qty: int | None, reorder: int | None) -> str:
    if qty is None:
        return "not_recorded"
    if qty <= 0:
        return "out"
    if reorder and qty <= reorder:
        return "low"
    return "ok"


def _batch(b: models.StockBatch, today: date) -> dict:
    return {"id": b.id, "batch_number": b.batch_number, "location": locations.name(b.location_id),
            "remaining_quantity": b.remaining_quantity, "received_quantity": b.received_quantity,
            "manufactured_on": b.manufactured_on.isoformat() if b.manufactured_on else None,
            "expires_on": b.expires_on.isoformat() if b.expires_on else None,
            "days_to_expiry": (b.expires_on - today).days if b.expires_on else None,
            "bucket": bucket(b.expires_on, today), "bucket_label": BUCKET_LABEL[bucket(b.expires_on, today)],
            "unit_cost": float(b.unit_cost) if b.unit_cost is not None else None, "received_on": b.received_on.isoformat()}


# ------------------------------------------------------------------------------------------- Godown / Store lists

def location_items(db: Session, location: str, *, search: str = "", category: str | None = None, expiry: str | None = None,
                   stock: str | None = None, p: PageParams | None = None, show_cost: bool = True) -> dict:
    """Products held at one location with their batches there. By default only products with units at that location;
    stock=low / out / not_recorded (Store) widens or narrows that."""
    loc = locations.CODE_TO_ID[location]
    today = finance.today_ist()
    if loc == STORE:
        qty = P.stock_quantity
        q = db.query(P, qty)
    else:
        g = db.query(L.product_id, L.quantity).filter(L.location_id == GODOWN).subquery()
        qty = func.coalesce(g.c.quantity, 0)
        q = db.query(P, qty).outerjoin(g, g.c.product_id == P.id)
    q = q.filter(P.is_active.is_(True))
    term = search.strip()
    if term:
        like = f"%{term}%"
        in_batch = db.query(B.id).filter(B.product_id == P.id, B.location_id == loc, B.batch_number.ilike(like)).exists()
        conds = [P.name.ilike(like), P.category.ilike(like), P.barcode.ilike(like), in_batch]
        if term.isdigit() and len(term) <= 9:
            conds.append(P.id == int(term))
        q = q.filter(or_(*conds))
    if category:
        q = q.filter(P.category == category)
    reorder = func.coalesce(P.reorder_level, 0)
    # A product belongs to a location once it has been stocked or counted there, and it STAYS listed when its quantity
    # reaches 0 (shown as out of stock): its stock row, batches and history are never deleted. Godown: a location_stock
    # row or any batch there. Store: counted (stock_quantity not NULL) or any batch there.
    has_batch = db.query(B.id).filter(B.product_id == P.id, B.location_id == loc).exists()
    belongs = (or_(P.stock_quantity.isnot(None), has_batch) if loc == STORE else
               or_(db.query(L.product_id).filter(L.product_id == P.id, L.location_id == GODOWN).exists(), has_batch))
    if stock == "not_recorded" and loc == STORE:
        q = q.filter(qty.is_(None))
    else:
        q = q.filter(belongs)
    if stock == "low":
        q = q.filter(qty > 0, qty <= reorder)
    elif stock == "out":
        q = q.filter(func.coalesce(qty, 0) <= 0)
    elif stock == "ok":
        q = q.filter(qty > 0, or_(P.reorder_level.is_(None), qty > reorder))
    elif stock == "in_stock":   # hide out-of-stock rows (only when asked)
        q = q.filter(qty > 0)
    if expiry in BUCKETS:
        sub = _bucket_filter(db.query(B.id).filter(B.product_id == P.id, B.location_id == loc), expiry, today)
        q = q.filter(sub.exists())
    rows, total, p = paginate(q.order_by(P.name, P.id), p or PageParams(1, 20))
    ids = [prod.id for prod, _ in rows]
    open_b = defaultdict(list)
    for b in (db.query(B).filter(B.product_id.in_(ids or [-1]), B.location_id == loc, B.remaining_quantity > 0)
              .order_by(B.expires_on.asc().nullslast(), B.received_on, B.id)):
        open_b[b.product_id].append(b)
    last_b = {}
    for b in (db.query(B).filter(B.product_id.in_(ids or [-1]), B.location_id == loc).order_by(B.received_on, B.id)):
        last_b[b.product_id] = b
    last_in = dict(db.query(M.product_id, func.max(M.created_at)).filter(
        M.product_id.in_(ids or [-1]), M.location_id == loc, M.movement_type.in_(("received", "transfer_in")))
        .group_by(M.product_id).all())
    other = locations.godown_quantities(db, ids) if loc == STORE else {prod.id: prod.stock_quantity for prod, _ in rows}
    values = valuation(db, loc, ids) if show_cost else {}
    items = []
    for prod, n in rows:
        bl = open_b.get(prod.id, [])
        n = None if n is None else int(n)
        in_batches = sum(b.remaining_quantity for b in bl)
        first = bl[0] if bl else None
        latest_cost = next((b.unit_cost for b in sorted(bl, key=lambda b: (b.received_on, b.id), reverse=True) if b.unit_cost is not None), None)
        item = {"id": prod.id, "name": prod.name, "category": prod.category, "barcode": prod.barcode, "image_url": prod.image_url,
                "unit": prod.unit, "quantity": n, "reorder_level": prod.reorder_level, "stock_status": _status(n, prod.reorder_level),
                "price": float(prod.price), "gst_rate": float(prod.gst_rate) if prod.gst_rate is not None else None,
                "other_location_quantity": other.get(prod.id, 0) if loc == STORE else other.get(prod.id),
                "batches": [_batch(b, today) for b in bl], "batch_count": len(bl),
                "unbatched_units": max(0, (n or 0) - in_batches),
                "next_batch": _batch(first, today) if first else None,
                # the most recent batch here, even when it is used up (an out-of-stock row still shows its history)
                "last_batch": _batch(last_b[prod.id], today) if prod.id in last_b else None,
                "last_received_at": last_in[prod.id].isoformat() if prod.id in last_in else None}
        if show_cost:
            v = values.get(prod.id, {"value": 0.0, "units_without_cost": 0})
            item["stock_value"] = round(v["value"], 2)
            item["units_without_cost"] = v["units_without_cost"]
            # the latest batch cost actually recorded here; never the product's master cost shown as if it were a batch cost
            item["purchase_cost"] = float(latest_cost) if latest_cost is not None else None
            item["batches_without_cost"] = sum(1 for b in bl if b.unit_cost is None)
            # the purchase costs actually held here: every batch with units left at its own cost, plus the product's
            # cost for units in no batch. Several different costs are shown as a range; the value is batch by batch.
            held = sorted({float(b.unit_cost) for b in bl if b.unit_cost is not None}
                          | ({float(prod.cost_price)} if item["unbatched_units"] and prod.cost_price is not None else set()))
            item["cost_range"] = {"min": held[0], "max": held[-1]} if held else None
            for b in item["batches"]:
                b["stock_value"] = round(b["unit_cost"] * b["remaining_quantity"], 2) if b.get("unit_cost") is not None else None
            if item["unbatched_units"]:
                item["unbatched_cost"] = float(prod.cost_price) if prod.cost_price is not None else None
        else:
            for b in item["batches"]:
                b.pop("unit_cost", None)
            for k in ("next_batch", "last_batch"):
                if item[k]:
                    item[k].pop("unit_cost", None)
        items.append(item)
    cats = (db.query(P.category, func.count(P.id)).filter(P.is_active.is_(True)).group_by(P.category).order_by(P.category).all())
    extra = {}
    if show_cost:   # the whole location (every active product held here), not just this page
        active_ids = [i for (i,) in db.query(P.id).filter(P.is_active.is_(True))]
        whole = valuation(db, loc, active_ids)
        priced = [pid for pid, v in whole.items() if v["value"] or v["units_without_cost"]]
        extra["totals"] = {"stock_value": round(sum(v["value"] for v in whole.values()), 2),
                           "units_without_cost": sum(v["units_without_cost"] for v in whole.values()),
                           "products_without_cost": sum(1 for v in whole.values() if v["units_without_cost"]),
                           "products_valued": len(priced)}
    return envelope(items, total, p, location=locations.name(loc), categories=[{"name": c, "count": k} for c, k in cats], **extra)


# ------------------------------------------------------------------------------------------------- valuation

def valuation(db: Session, location_id: int, product_ids: list[int] | None = None) -> dict[int, dict]:
    """Stock value at cost per product at one location: every batch with units left at its own purchase cost, units in
    no batch at the product's purchase cost. Units with no known cost are counted, never priced as 0."""
    q = db.query(B.product_id, B.remaining_quantity, B.unit_cost).filter(B.location_id == location_id, B.remaining_quantity > 0)
    if product_ids is not None:
        q = q.filter(B.product_id.in_(product_ids or [-1]))
    in_batches: dict[int, int] = defaultdict(int)
    out: dict[int, dict] = defaultdict(lambda: {"value": 0.0, "units_without_cost": 0})
    for pid, n, cost in q:
        in_batches[pid] += n
        if cost is None:
            out[pid]["units_without_cost"] += n
        else:
            out[pid]["value"] += float(cost) * n
    pq = db.query(P.id, P.stock_quantity, P.cost_price)
    if product_ids is not None:
        pq = pq.filter(P.id.in_(product_ids or [-1]))
    g = locations.godown_quantities(db, [r[0] for r in pq]) if location_id == GODOWN else {}
    for pid, store_qty, cost in pq:
        here = (store_qty or 0) if location_id == STORE else g.get(pid, 0)
        loose = max(0, here - in_batches.get(pid, 0))
        if loose:
            if cost is None:
                out[pid]["units_without_cost"] += loose
            else:
                out[pid]["value"] += float(cost) * loose
    return out


def _total(v: dict[int, dict]) -> dict:
    return {"value": round(sum(x["value"] for x in v.values()), 2), "units_without_cost": sum(x["units_without_cost"] for x in v.values())}


# ------------------------------------------------------------------------------------------------- summary cards

def overview(db: Session) -> dict:
    today = finance.today_ist()
    active = P.is_active.is_(True)

    def by_unit(rows) -> list[dict]:
        return [{"unit": u, "quantity": int(qn), "products": int(k)} for u, qn, k in rows]

    store_units = by_unit(db.query(P.unit, func.sum(P.stock_quantity), func.count(P.id)).filter(active, P.stock_quantity > 0)
                          .group_by(P.unit).order_by(P.unit).all())
    godown_units = by_unit(db.query(P.unit, func.sum(L.quantity), func.count(P.id)).join(L, L.product_id == P.id)
                           .filter(active, L.location_id == GODOWN, L.quantity > 0).group_by(P.unit).order_by(P.unit).all())
    store = {"ok": 0, "low": 0, "out": 0, "not_recorded": 0}
    for qn, rl in db.query(P.stock_quantity, P.reorder_level).filter(active):
        store[_status(qn, rl)] += 1
    restock = (db.query(func.count(P.id)).join(L, and_(L.product_id == P.id, L.location_id == GODOWN))
               .filter(active, L.quantity > 0, or_(P.stock_quantity <= 0, P.stock_quantity <= func.coalesce(P.reorder_level, 0))).scalar())
    base = db.query(B).join(P, P.id == B.product_id).filter(active)

    def batches_in(name: str) -> dict:
        out = {"batches": 0, "store": 0, "godown": 0}
        for loc_id, k in _bucket_filter(base, name, today).with_entities(B.location_id, func.count(B.id)).group_by(B.location_id):
            out["batches"] += int(k)
            out["store" if loc_id == STORE else "godown"] += int(k)
        return out

    c = transfers.counts(db)
    active_ids = [i for (i,) in db.query(P.id).filter(active)]
    store_val = _total(valuation(db, STORE, active_ids))
    godown_val = _total(valuation(db, GODOWN, active_ids))
    # in transit: dispatched, not yet received (counted in neither location), valued at the dispatched batches' cost
    TI, TB = models.StockTransferItem, models.StockTransferBatch
    transit_units = by_unit(db.query(P.unit, func.sum(TI.dispatched_quantity), func.count(func.distinct(P.id)))
                            .join(TI, TI.product_id == P.id).join(models.StockTransfer, models.StockTransfer.id == TI.transfer_id)
                            .filter(models.StockTransfer.status == "in_transit").group_by(P.unit).order_by(P.unit).all())
    transit_value = 0.0
    for n, bcost, pcost in (db.query(TB.quantity, B.unit_cost, P.cost_price).join(TI, TI.id == TB.item_id)
                            .join(models.StockTransfer, models.StockTransfer.id == TI.transfer_id).join(P, P.id == TI.product_id)
                            .outerjoin(B, B.id == TB.source_batch_id).filter(models.StockTransfer.status == "in_transit")):
        cost = bcost if bcost is not None else pcost
        transit_value += float(cost) * n if cost is not None else 0
    # unusable stock still on hand: expired batches (not for sale; written off through Damage & Loss) and units under a
    # pending damage report
    expired_units = {loc: int(n) for loc, n in base.filter(B.remaining_quantity > 0, B.expires_on < today)
                     .with_entities(B.location_id, func.sum(B.remaining_quantity)).group_by(B.location_id)}
    D = models.DamageReport
    damaged = {loc: int(n) for loc, n in db.query(D.location_id, func.sum(D.quantity)).filter(D.status == "pending").group_by(D.location_id)}
    return {"active_products": int(db.query(func.count(P.id)).filter(active).scalar()),
            "valuation": {"store": store_val, "godown": godown_val, "in_transit": round(transit_value, 2),
                          "total": round(store_val["value"] + godown_val["value"] + transit_value, 2)},
            "in_transit": {"units": transit_units, "transfers": c["in_transit"]},
            "unusable": {"expired_units": {"store": expired_units.get(STORE, 0), "godown": expired_units.get(GODOWN, 0)},
                         "pending_damage_units": {"store": damaged.get(STORE, 0), "godown": damaged.get(GODOWN, 0)}},
            "store": {"units": store_units, "products": sum(x["products"] for x in store_units), "status": store},
            "godown": {"units": godown_units, "products": sum(x["products"] for x in godown_units)},
            "low_stock": store["low"], "out_of_stock": store["out"], "restock_from_godown": int(restock or 0),
            "expired_batches": batches_in("expired"), "expiring_today": batches_in("expiring_today"),
            "expiring_7": batches_in("expiring_7"), "expiring_30": batches_in("expiring_30"),
            "pending_transfers": {"total": c["pending_approval"] + c["approved"] + c["in_transit"],
                                  "pending_approval": c["pending_approval"], "approved": c["approved"], "in_transit": c["in_transit"]},
            "soon_days": batch_svc.SOON_DAYS}


# ------------------------------------------------------------------------------------------------ stock ledger

def _ends(m: models.StockMovement) -> tuple[str, str]:
    here = locations.name(m.location_id)
    other = locations.name(GODOWN if m.location_id == STORE else STORE)
    t = m.movement_type
    if t == "transfer_out":
        return here, other
    if t == "transfer_in":
        return other, here
    if t == "received":
        return "Supplier", here
    if t == "sale":
        return here, "Customer"
    if t in ("return", "cancellation"):
        return "Customer", here
    if t == "adjustment":
        return (here, "Written off") if m.quantity_change < 0 else ("Adjustment", here)
    return here, here   # a count corrects the quantity in place


def movements(db: Session, *, kind: str | None = None, location: str | None = None, search: str = "",
              date_from: date | None = None, date_to: date | None = None, product_id: int | None = None,
              p: PageParams | None = None) -> dict:
    U, T = models.User, models.StockTransfer
    q = (db.query(M, P, U.email).join(P, P.id == M.product_id).outerjoin(U, U.id == M.created_by))
    if kind == "transfer":
        q = q.filter(M.movement_type.in_(("transfer_out", "transfer_in")))
    elif kind == "writeoff":
        q = q.filter(M.movement_type == "adjustment", M.quantity_change < 0)
    elif kind:
        q = q.filter(M.movement_type == kind)
    if location:
        q = q.filter(M.location_id == locations.CODE_TO_ID[location])
    if product_id:
        q = q.filter(M.product_id == product_id)
    term = search.strip()
    if term:
        like = f"%{term}%"
        q = q.filter(or_(P.name.ilike(like), P.barcode.ilike(like), M.reference.ilike(like), M.reason.ilike(like)))
    day = func.date(func.timezone("Asia/Kolkata", M.created_at))
    if date_from:
        q = q.filter(day >= date_from)
    if date_to:
        q = q.filter(day <= date_to)
    rows, total, p = paginate(q.order_by(M.created_at.desc(), M.id.desc()), p or PageParams(1, 25))
    ids = [m.id for m, _, _ in rows]
    per = defaultdict(list)
    for mid, num, n in (db.query(models.BatchAllocation.movement_id, B.batch_number, models.BatchAllocation.quantity)
                        .join(B, B.id == models.BatchAllocation.batch_id).filter(models.BatchAllocation.movement_id.in_(ids or [-1]))
                        .order_by(models.BatchAllocation.id)):
        per[mid].append(num)
    for mid, num in db.query(B.movement_id, B.batch_number).filter(B.movement_id.in_(ids or [-1])):
        if num not in per[mid]:
            per[mid].append(num)
    tids = {m.transfer_id for m, _, _ in rows if m.transfer_id}
    tstat = dict(db.query(T.id, T.status).filter(T.id.in_(tids or {-1})).all())
    items = []
    for m, prod, who in rows:
        src, dst = _ends(m)
        items.append({"id": m.id, "type": m.movement_type, "label": MOVEMENT_LABEL[m.movement_type],
                      "product": {"id": prod.id, "name": prod.name, "unit": prod.unit},
                      "batches": per.get(m.id, []), "from": src, "to": dst, "location": locations.name(m.location_id),
                      "change": m.quantity_change, "quantity_before": m.quantity_after - m.quantity_change,
                      "quantity_after": m.quantity_after, "reason": m.reason, "reference": m.reference,
                      "bill_id": m.bill_id, "transfer": {"id": m.transfer_id, "ref": transfers.ref(m.transfer_id),
                                                         "status": transfers.STATUS_LABEL[tstat[m.transfer_id]]} if m.transfer_id else None,
                      "by": who, "created_at": m.created_at.isoformat()})
    return envelope(items, total, p)


# -------------------------------------------------------------------------------------------------- expiry plan

def _advice(b: models.StockBatch, today: date, store_qty: int | None, reorder: int | None, open_b: list) -> dict:
    """What to do with one batch. Suggestions only: moves and write-offs are confirmed by a person."""
    days = (b.expires_on - today).days if b.expires_on else None
    here_store = b.location_id == STORE
    live = [x for x in open_b if x.id != b.id and (x.expires_on is None or x.expires_on >= today)]
    if days is not None and days < 0:
        return {"action": "write_off", "label": "Quarantine & write off",
                "text": ("Expired: take it off the shelf now. " if here_store else "Expired: keep it apart in the Godown. ")
                        + "Report it in Damage & Loss for the Owner to approve the write-off. Never move it back for sale."}
    if here_store:
        sooner = [x for x in live if x.location_id == GODOWN and x.expires_on is not None
                  and (b.expires_on is None or x.expires_on < b.expires_on)]
        if days is not None and days <= batch_svc.SOON_DAYS:
            return {"action": "sell_first", "label": "Sell first",
                    "text": f"{'Expires today' if days == 0 else f'Expires in {days} day(s)'}: keep it at the front of the shelf; "
                            "consider a markdown if it will not sell in time."}
        if sooner:
            s = min(sooner, key=lambda x: x.expires_on)
            return {"action": "none", "label": "Sell the Godown batch first",
                    "text": f"Godown batch {s.batch_number} expires sooner ({s.expires_on:%d %b %Y}): move it to the Store and sell it before this one."}
        return {"action": "none", "label": "No action", "text": "On the shelf with no earlier-expiring stock waiting."}
    # in the Godown
    store_later = [x for x in live if x.location_id == STORE and b.expires_on is not None
                   and (x.expires_on is None or x.expires_on > b.expires_on)]
    if store_later and days is not None:
        return {"action": "move_to_store", "label": "Move to Store",
                "text": f"Expires before the Store's stock (batch {store_later[0].batch_number}): move it to the Store so it sells first (FEFO)."}
    if days is not None and days <= 30:
        return {"action": "move_to_store", "label": "Move to Store",
                "text": f"Expires in {days} day(s): move it to the Store for priority sale."}
    if store_qty is not None and store_qty <= (reorder or 0):
        return {"action": "move_to_store", "label": "Move to Store",
                "text": "The Store is " + ("out of" if store_qty <= 0 else "low on") + " this product: move units to the Store."}
    return {"action": "keep", "label": "Keep in Godown",
            "text": "Expiry is later than the Store's stock: keep it in the Godown until the Store needs it."}


def expiry_plan(db: Session, *, bucket_name: str | None = None, location: str | None = None, search: str = "",
                p: PageParams | None = None) -> dict:
    today = finance.today_ist()
    q = db.query(B, P).join(P, P.id == B.product_id).filter(P.is_active.is_(True), B.remaining_quantity > 0)
    if location:
        q = q.filter(B.location_id == locations.CODE_TO_ID[location])
    if bucket_name in BUCKETS:
        q = _bucket_filter(q, bucket_name, today)
    term = search.strip()
    if term:
        like = f"%{term}%"
        q = q.filter(or_(P.name.ilike(like), P.barcode.ilike(like), B.batch_number.ilike(like)))
    rows, total, p = paginate(q.order_by(B.expires_on.asc().nullslast(), P.name, B.id), p or PageParams(1, 25))
    ids = {prod.id for _, prod in rows}
    open_b = defaultdict(list)
    for x in db.query(B).filter(B.product_id.in_(ids or {-1}), B.remaining_quantity > 0).order_by(B.expires_on.asc().nullslast(), B.id):
        open_b[x.product_id].append(x)
    items = []
    for b, prod in rows:
        items.append({**_batch(b, today), "location_code": "store" if b.location_id == STORE else "godown",
                      "product": {"id": prod.id, "name": prod.name, "unit": prod.unit, "barcode": prod.barcode, "image_url": prod.image_url,
                                  "store_quantity": prod.stock_quantity, "reorder_level": prod.reorder_level},
                      "advice": _advice(b, today, prod.stock_quantity, prod.reorder_level, open_b[prod.id])})
    counts = {}
    base = db.query(B).join(P, P.id == B.product_id).filter(P.is_active.is_(True))
    if location:
        base = base.filter(B.location_id == locations.CODE_TO_ID[location])
    for name in BUCKETS:
        counts[name] = int(_bucket_filter(base, name, today).count())
    return envelope(items, total, p, counts=counts, labels=BUCKET_LABEL)
