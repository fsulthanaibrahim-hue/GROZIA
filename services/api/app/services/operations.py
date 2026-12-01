"""Daily operations figures for the Manager dashboard (GET /api/dashboard/operations).

Every number is counted from the records at request time; nothing is stored or estimated. Store and Godown are counted
separately: Store stock is products.stock_quantity, Godown stock is location_stock, batches by their location_id.

Cards (each opens the matching filtered page):
  low_stock          active products whose Store stock is 1..reorder level            -> /products?stock=low
  pending_transfers  transfers pending approval, approved (to dispatch) or in transit  -> /transfers?status=open
  near_expiry        active products with a batch (Store or Godown, units left) expiring today .. in 7 days
                                                                                       -> /products?expiry=expiring_soon
  pending_returns    return requests waiting for a decision                           -> /returns?status=pending_approval
"""
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import finance, locations, stock, transfers
from app.services.batches import SOON_DAYS


def operations(db: Session) -> dict:
    P, B, L, T = models.Product, models.StockBatch, models.LocationStock, models.StockTransfer
    today = finance.today_ist()
    soon = today + timedelta(days=SOON_DAYS)
    active = P.is_active.is_(True)

    store = {"ok": 0, "low": 0, "out": 0, "not_recorded": 0}
    for prod in db.query(P).filter(active):
        store[stock.stock_status(prod)] += 1
    store_units = int(db.query(func.coalesce(func.sum(P.stock_quantity), 0)).filter(active, P.stock_quantity > 0).scalar())
    g_products, g_units = db.query(func.count(L.product_id), func.coalesce(func.sum(L.quantity), 0)).join(P, P.id == L.product_id).filter(
        active, L.location_id == models.GODOWN_ID, L.quantity > 0).one()

    def batch_counts(location_id: int) -> dict:
        base = db.query(B).join(P, P.id == B.product_id).filter(active, B.location_id == location_id, B.remaining_quantity > 0)
        def units(q):
            return int(q.with_entities(func.coalesce(func.sum(B.remaining_quantity), 0)).scalar())
        expired, today_q = base.filter(B.expires_on < today), base.filter(B.expires_on == today)
        week = base.filter(B.expires_on >= today, B.expires_on <= soon)
        month = base.filter(B.expires_on >= today, B.expires_on <= today + timedelta(days=30))
        return {"expired": {"batches": expired.count(), "units": units(expired)},
                "expiring_today": {"batches": today_q.count(), "units": units(today_q)},
                "expiring_7_days": {"batches": week.count(), "units": units(week)},
                "expiring_30_days": {"batches": month.count(), "units": units(month)}}

    near_expiry = (db.query(func.count(func.distinct(B.product_id))).join(P, P.id == B.product_id)
                   .filter(active, B.remaining_quantity > 0, B.expires_on >= today, B.expires_on <= soon).scalar())
    tc = transfers.counts(db)
    open_transfers = sum(tc[s] for s in transfers.OPEN)
    in_transit = dict(db.query(T.to_location_id, func.count(T.id)).filter(T.status == "in_transit").group_by(T.to_location_id).all())
    pending_returns = db.query(func.count(models.ReturnRequest.id)).filter(models.ReturnRequest.status == "pending_approval").scalar()
    complaints_open = db.query(func.count(models.Complaint.id)).filter(models.Complaint.status != "resolved").scalar()
    shifts = (db.query(models.CashierShift, models.User.email).join(models.User, models.User.id == models.CashierShift.user_id)
              .filter(models.CashierShift.status == "open").order_by(models.CashierShift.opened_at).all())
    M, U = models.StockMovement, models.User
    recent = (db.query(M, P.name, U.email).join(P, P.id == M.product_id).outerjoin(U, U.id == M.created_by)
              .order_by(M.created_at.desc(), M.id.desc()).limit(10).all())
    return {
        "as_of": today.isoformat(),
        "cards": {"low_stock": store["low"], "pending_transfers": open_transfers, "near_expiry": int(near_expiry),
                  "pending_returns": int(pending_returns)},
        "store": {**store, "units": store_units},
        "godown": {"products": int(g_products), "units": int(g_units)},
        "expiry": {"store": batch_counts(models.STORE_ID), "godown": batch_counts(models.GODOWN_ID), "soon_days": SOON_DAYS},
        "transfers": {**tc, "incoming_store": int(in_transit.get(models.STORE_ID, 0)),
                      "incoming_godown": int(in_transit.get(models.GODOWN_ID, 0))},
        "complaints_open": int(complaints_open),
        "active_shifts": [{"id": s.id, "cashier": email, "opened_at": s.opened_at.isoformat()} for s, email in shifts],
        "recent_movements": [{"id": m.id, "product_id": m.product_id, "product": name, "type": m.movement_type,
                              "label": stock.MOVEMENT_LABEL[m.movement_type], "change": m.quantity_change,
                              "location": locations.name(m.location_id), "by": who, "at": m.created_at.isoformat()}
                             for m, name, who in recent],
    }
