"""AI Inventory Assistant - read-only API for the figures (inventory_data.py does the calculations).

Access: users with the Inventory (products) page, except Cashiers (they keep their read-only product list).
Every endpoint takes the analysis period (window_days: 30, 60 or 90) and an optional category; the lists are
paginated with the standard envelope. Nothing here changes stock, prices, bills or orders.
"""

from datetime import date, timedelta

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.services import batches as BT
from app.services import finance
from app.services import inventory_data as inv
from app.services.stock import stock_status
from app.services.units import unit_word
from app.utils.pagination import PageParams, clamp, envelope

INVENTORY_AI_DENIED = "The AI Inventory Assistant is available to staff with the Inventory page, except Cashiers."


def inventory_user(db: Session, user: dict) -> models.User:
    u = db.query(models.User).filter(models.User.email == user["sub"]).first()
    if u is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    has_page = db.query(models.UserPage.id).filter(models.UserPage.user_id == u.id, models.UserPage.page == "products").first()
    if u.role == "Cashier" or not has_page:
        raise HTTPException(status_code=403, detail=INVENTORY_AI_DENIED)
    return u


def require_inventory_analyst(db: Session = Depends(get_db), user: dict = Depends(get_current_user)) -> models.User:
    return inventory_user(db, user)


def window_q(window_days: int = Query(default=30, description="Analysis period in days: 30, 60 or 90")) -> int:
    if window_days not in inv.WINDOWS:
        raise HTTPException(status_code=422, detail="window_days must be 30, 60 or 90")
    return window_days


def category_q(category: str | None = Query(default=None, max_length=80)) -> str | None:
    return (category or "").strip() or None


def page_of(items: list, p: PageParams | None, **extra) -> dict:
    p = clamp(p or PageParams(1, 10), len(items))
    return envelope(items[p.offset:p.offset + p.page_size], len(items), p, **extra)


# ------------------------------------------------------------------ the AI Inventory Assistant page (one simple summary)

PAGE_ROWS = 50  # per list; the Products and Expiry & batches tabs have the full lists


ACTION = {"out": "Out of stock – reorder immediately", "low": "Restock soon",
          "expired": "Expired – remove from sale", "soon": "Expiring soon – sell first or review stock"}


NO_HISTORY = "Not enough sales history to calculate a reliable order quantity yet."


def page_summary(db: Session, today: date | None = None) -> dict:
    """Everything the page shows, from the same records and rules as the chat's answers:
    stock status = stock.stock_status (low = at or below the reorder level; never-counted stock is not low);
    expiry = batches with units left (expired = date before today; expiring soon = today to 7 days ahead);
    stock without an expiry date is never counted as expired. Reorder quantities only where sales history allows."""
    t = today or finance.today_ist()
    P, B = models.Product, models.StockBatch
    products = db.query(P).filter(P.is_active.is_(True)).order_by(P.name).all()
    status = {p.id: stock_status(p) for p in products}

    near = (db.query(B, P).join(P, P.id == B.product_id)
            .filter(P.is_active.is_(True), B.remaining_quantity > 0, B.expires_on.isnot(None), B.expires_on <= t + timedelta(days=BT.SOON_DAYS))
            .order_by(B.expires_on, P.name, B.id).all())
    lists: dict[str, list[dict]] = {"expired": [], "today": [], "next_7_days": []}
    expired_ids, soon_ids = set(), set()
    for b, p in near:
        days = (b.expires_on - t).days
        key = "expired" if days < 0 else "today" if days == 0 else "next_7_days"
        (expired_ids if days < 0 else soon_ids).add(p.id)
        lists[key].append({"product": p.name, "batch_number": b.batch_number, "expires_on": b.expires_on.isoformat(),
                           "days": days, "units": b.remaining_quantity, "unit": p.unit,
                           "location": "Store" if b.location_id == models.STORE_ID else "Godown"})

    flagged = [p for p in products if status[p.id] in ("out", "low") or p.id in expired_ids or p.id in soon_ids]
    sums = BT.product_summaries(db, [p.id for p in flagged], t)
    from app.services import locations
    godown = locations.godown_quantities(db, [p.id for p in flagged])
    attention = []
    for p in flagged:
        e = sums.get(p.id, {})
        if p.id in expired_ids:
            expiry = {"status": "expired", "date": e.get("earliest_expired") or e.get("next_expiry")}
        elif e.get("batches_in_stock"):
            expiry = {"status": e.get("expiry_status") or "no_expiry", "date": e.get("next_expiry")}
        else:
            expiry = {"status": "no_expiry", "date": None}
        if expiry["date"] is not None and not isinstance(expiry["date"], str):
            expiry["date"] = expiry["date"].isoformat()
        g = int(godown.get(p.id, 0))
        restock = ([f"Store {'out of stock' if status[p.id] == 'out' else 'low'} – move from the Godown ({g} there)"] if g > 0
                   else [ACTION[status[p.id]]]) if status[p.id] in ("out", "low") else []
        actions = ([ACTION["expired"]] if p.id in expired_ids else []) + restock + ([ACTION["soon"]] if p.id in soon_ids else [])
        attention.append({"product_id": p.id, "product": p.name, "stock": p.stock_quantity, "godown_stock": g, "reorder_level": p.reorder_level, "unit": p.unit,
                          "expiry": expiry, "actions": actions,
                          "_order": (status[p.id] != "out", p.id not in expired_ids, p.id not in soon_ids, p.name.lower())})
    attention.sort(key=lambda r: r.pop("_order"))

    rows, _facts = inv.analyse(db, 30, today=t)
    sized, unsized = [], []
    units = dict(db.query(P.id, P.unit).all())
    for s in inv.reorder(rows):
        if s["suggested_quantity"] is None:
            unsized.append(s["name"])
            continue
        rate = s["average_daily_demand"] or 0
        stock = max(s["stock"] or 0, 0)
        why = ("Out of stock" if stock == 0 else
               f"About {max(1, round(stock / rate))} day{'s' if round(stock / rate) > 1 else ''} of stock left" if rate else
               "At or below its reorder level")
        unit = units.get(s["product_id"], "piece")
        if s.get("action") == "transfer_from_godown":   # no supplier order: the Godown has it
            sized.append({"product": s["name"], "stock": s["stock"], "suggested_quantity": s["suggested_quantity"], "unit": unit,
                          "action": "transfer_from_godown", "godown_stock": s["godown_stock"], "reason": s["reason"]})
            continue
        sized.append({"product": s["name"], "stock": s["stock"], "suggested_quantity": s["suggested_quantity"], "unit": unit,
                      "action": "order_from_supplier", "godown_stock": s.get("godown_stock", 0),
                      "reason": f"{why}; sells about {inv.r1(rate):g} {unit_word(unit, inv.r1(rate))} a day" if rate else why})

    return {
        "as_of": t.isoformat(),
        "overview": {"total_products": len(products),
                     "low_stock": sum(1 for v in status.values() if v == "low"),
                     "out_of_stock": sum(1 for v in status.values() if v == "out"),
                     "expired": len(expired_ids), "expiring_soon": len(soon_ids - expired_ids)},
        "attention": attention[:PAGE_ROWS], "attention_total": len(attention),
        "reorder": {"items": sized[:PAGE_ROWS], "not_enough_history": unsized, "message": NO_HISTORY if unsized and not sized else None},
        "expiry": {k: v[:PAGE_ROWS] for k, v in lists.items()} | {f"{k}_total": len(v) for k, v in lists.items()},
    }
