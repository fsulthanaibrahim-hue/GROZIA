"""AI Inventory Assistant - every stock and demand figure, calculated here from database records only.

The AI never calculates quantities: the Inventory page shows these figures and the assistant reads them through
read-only tools. Nothing here writes to the database; suggestions are advisory.

Data used
  stock on hand     products.stock_quantity (NULL = never counted -> "not recorded", never assumed)
  demand            units on paid bills (bills.payment_status = 'paid'), by the bill's shop date (IST), minus units of
                    completed (refunded) returns, taken off the original sale's date. Unpaid/cancelled bills, pending or
                    rejected returns and stock adjustments (damage, expiry, corrections) are not demand.
  product age       the earliest of: products.created_at, its first sale, its first stock-ledger entry. A product
                    with none of these has an unknown age and is never called slow-moving.

Method (deliberately simple and explainable; documented in the API response under "method")
  observed days     days of the analysis window the product could have sold (window clipped to the product's age)
  demand rate       units/day. With 14+ observed days: weighted moving average, 60% recent half + 40% older half;
                    otherwise the plain average over the observed days.
  trend             recent half vs older half: +25% or more = increasing, -25% or more = decreasing, otherwise
                    stable; needs 14+ observed days and 3+ units in the half it is compared against.
  confidence        high: 28+ observed days and 10+ selling days; medium: 14+ and 4+; low: 7+ days;
                    below 7 observed days: insufficient -> no forecast at all.
  forecast          demand rate x 7 and x 30 days (a level forecast: recent trend is reported, not extrapolated).
  days of cover     stock / demand rate; stock-out date = today + whole days of cover.
  lead time         products.lead_time_days, or an ASSUMED 7 days (reported on every suggestion that uses it).
  safety stock      1.65 x daily-demand std. deviation x sqrt(lead time) (about 95% service) with medium/high
                    confidence; otherwise 3 days of average demand.
  reorder point     demand rate x lead time + safety stock (or the product's own reorder level if higher).
  order quantity    enough to cover lead time + 14 days + safety stock (at least up to the reorder level), less stock.
"""

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import finance

WINDOWS = (30, 60, 90)


DEFAULT_LEAD_TIME_DAYS = 7


REVIEW_DAYS = 14              # an order should last this long after it arrives


SAFETY_Z = 1.65               # ~95% chance of not running out during the lead time


FALLBACK_SAFETY_DAYS = 3


MIN_FORECAST_DAYS = 7


TREND_MIN_DAYS = 14


TREND_MIN_UNITS = 3


TREND_CHANGE = 0.25


RECENT_WEIGHT = 0.6


SLOW_MIN_DAYS = 30            # a product must have been around this long before it can be called slow-moving


VERY_LOW_RATE = 0.1           # fewer than 1 unit per 10 days


DEAD_STOCK_DAYS = 60


EXCESS_COVER_DAYS = 90


RISKS = ("critical", "high", "medium", "low")


RISK_ORDER = {r: i for i, r in enumerate(RISKS)}


METHOD = {
    "demand": "Units on paid bills minus refunded returns (stock adjustments are not demand).",
    "rate": "Weighted moving average with 14+ days of history (60% recent half, 40% older half); plain average otherwise.",
    "trend": f"Recent half vs older half of the window: ±{int(TREND_CHANGE * 100)}% or more is increasing/decreasing.",
    "confidence": "high: 28+ days and 10+ selling days · medium: 14+ days and 4+ selling days · low: 7+ days · "
                  f"under {MIN_FORECAST_DAYS} days of history: no forecast.",
    "lead_time": f"The product's recorded lead time, or an assumed {DEFAULT_LEAD_TIME_DAYS} days (flagged).",
    "safety_stock": f"{SAFETY_Z} × daily-demand std. deviation × √lead time; {FALLBACK_SAFETY_DAYS} days of demand when history is short.",
    "order_quantity": f"Covers lead time + {REVIEW_DAYS} days + safety stock (at least up to the reorder level), minus stock on hand.",
    "risk": "critical: out of stock or runs out within the lead time · high: within lead time + 7 days · "
            "medium: within lead time + 14 days · low: later.",
    "slow_moving": f"Only products known for {SLOW_MIN_DAYS}+ days and not out of stock: no sales, under 1 unit per 10 days, "
                   f"or more than {EXCESS_COVER_DAYS} days of stock.",
}


def r1(x: float | None) -> float | None:
    return None if x is None else round(x, 1)


@dataclass
class Row:
    product_id: int
    name: str
    category: str
    reorder_level: int
    stock: int | None
    lead_time_days: int | None
    known_since: date | None
    last_sold: date | None
    godown: int = 0          # units in the Godown (not for sale until moved to the Store)
    in_transit: int = 0      # units dispatched on a transfer and not yet received
    observed_days: int = 0
    units: int = 0
    selling_days: int = 0
    daily: list[int] = field(default_factory=list)
    rate: float | None = None
    recent_rate: float | None = None
    older_rate: float | None = None
    trend: str = "insufficient"
    confidence: str = "insufficient"
    days_cover: float | None = None
    stockout_date: date | None = None
    risk: str | None = None
    status: str = "not_recorded"

    # ------------------------------------------------------------------ derived figures
    @property
    def forecast_available(self) -> bool:
        return self.confidence != "insufficient"

    @property
    def lead_time(self) -> int:
        return self.lead_time_days if self.lead_time_days is not None else DEFAULT_LEAD_TIME_DAYS

    def safety_stock(self) -> int:
        if self.confidence in ("medium", "high") and len(self.daily) >= 2:
            return math.ceil(SAFETY_Z * statistics.pstdev(self.daily) * math.sqrt(self.lead_time))
        return math.ceil((self.rate or 0) * FALLBACK_SAFETY_DAYS)


def _ist_date(column):
    return func.date(func.timezone("Asia/Kolkata", column))


def analyse(db: Session, window_days: int = 30, today: date | None = None, category: str | None = None) -> tuple[list[Row], dict]:
    """Per-product stock and demand figures for products on sale, plus shop-wide data facts."""
    if window_days not in WINDOWS:
        raise HTTPException(status_code=422, detail=f"window_days must be one of {', '.join(map(str, WINDOWS))}")
    t = today or finance.today_ist()
    start = t - timedelta(days=window_days - 1)
    lo, hi = finance.bounds(start, t)
    P, B, I, R, M = models.Product, models.Bill, models.BillItem, models.ReturnRequest, models.StockMovement

    q = db.query(P).filter(P.is_active.is_(True))
    if category:
        q = q.filter(func.lower(P.category) == category.strip().lower())
    products = q.order_by(P.name, P.id).all()
    ids = [p.id for p in products]

    sold: dict[int, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    first_sale, last_sale, first_move = {}, {}, {}
    if ids:
        day = _ist_date(B.created_at)
        for pid, d, units in (db.query(I.product_id, day, func.sum(I.quantity)).join(B, B.id == I.bill_id)
                              .filter(I.product_id.in_(ids), B.created_at >= lo, B.created_at < hi, finance.PAID)
                              .group_by(I.product_id, day)):
            sold[pid][d] += int(units)
        for pid, d, units in (db.query(R.product_id, day, func.sum(R.quantity)).join(B, B.id == R.bill_id)
                              .filter(R.product_id.in_(ids), R.status == "completed", B.created_at >= lo, B.created_at < hi, finance.PAID)
                              .group_by(R.product_id, day)):
            sold[pid][d] -= int(units)
        for pid, first, last in (db.query(I.product_id, func.min(_ist_date(B.created_at)), func.max(_ist_date(B.created_at)))
                                 .join(B, B.id == I.bill_id).filter(I.product_id.in_(ids), finance.PAID).group_by(I.product_id)):
            first_sale[pid], last_sale[pid] = first, last
        first_move = dict(db.query(M.product_id, func.min(_ist_date(M.created_at))).filter(M.product_id.in_(ids)).group_by(M.product_id).all())
    shop_first = db.query(func.min(_ist_date(B.created_at))).filter(finance.PAID).scalar()

    from app.services import locations
    godown = locations.godown_quantities(db, ids)
    TI, TR = models.StockTransferItem, models.StockTransfer
    transit = dict(db.query(TI.product_id, func.sum(TI.dispatched_quantity)).join(TR, TR.id == TI.transfer_id)
                   .filter(TR.status == "in_transit", TI.product_id.in_(ids or [-1])).group_by(TI.product_id).all())
    rows = []
    for p in products:
        created = p.created_at.astimezone(finance.IST).date() if p.created_at else None
        known = min((d for d in (created, first_sale.get(p.id), first_move.get(p.id)) if d is not None), default=None)
        row = Row(p.id, p.name, p.category, p.reorder_level or 0, p.stock_quantity, p.lead_time_days, known, last_sale.get(p.id),
                  godown=int(godown.get(p.id, 0)), in_transit=int(transit.get(p.id, 0) or 0))
        _demand(row, sold.get(p.id, {}), start, t)
        _stock(row, t)
        rows.append(row)
    facts = {"today": t.isoformat(), "window_days": window_days, "date_from": start.isoformat(), "date_to": t.isoformat(),
             "first_sale_in_shop": shop_first.isoformat() if shop_first else None,
             "shop_history_days": (t - shop_first).days + 1 if shop_first else 0}
    return rows, facts


def _demand(row: Row, by_day: dict[date, int], start: date, t: date) -> None:
    if row.known_since is None:
        return  # age unknown and never sold or counted: nothing to judge demand from
    first = max(start, row.known_since)
    if first > t:
        return
    row.daily = [by_day.get(first + timedelta(days=i), 0) for i in range((t - first).days + 1)]
    n = row.observed_days = len(row.daily)
    row.units = max(0, sum(row.daily))
    row.selling_days = sum(1 for u in row.daily if u > 0)
    if n < MIN_FORECAST_DAYS:
        return
    row.confidence = ("high" if n >= 28 and row.selling_days >= 10 else
                      "medium" if n >= TREND_MIN_DAYS and row.selling_days >= 4 else "low")
    if n >= TREND_MIN_DAYS:
        half = n // 2
        older, recent = row.daily[:n - half], row.daily[n - half:]
        row.older_rate = max(0, sum(older)) / len(older)
        row.recent_rate = max(0, sum(recent)) / len(recent)
        row.rate = RECENT_WEIGHT * row.recent_rate + (1 - RECENT_WEIGHT) * row.older_rate
        if sum(older) >= TREND_MIN_UNITS and row.recent_rate <= row.older_rate * (1 - TREND_CHANGE):
            row.trend = "decreasing"
        elif sum(recent) >= TREND_MIN_UNITS and row.recent_rate >= row.older_rate * (1 + TREND_CHANGE):
            row.trend = "increasing"
        elif row.units >= TREND_MIN_UNITS:
            row.trend = "stable"
    else:
        row.rate = row.units / n


def _stock(row: Row, t: date) -> None:
    if row.stock is None:
        return
    if row.stock <= 0:
        row.days_cover, row.stockout_date, row.risk = 0.0, t, "critical"
    elif row.forecast_available and row.rate:
        row.days_cover = row.stock / row.rate
        row.stockout_date = t + timedelta(days=int(row.days_cover))
        L = row.lead_time
        row.risk = ("critical" if row.days_cover <= L else "high" if row.days_cover <= L + 7
                    else "medium" if row.days_cover <= L + 14 else "low")
    elif row.reorder_level and row.stock <= row.reorder_level:
        row.risk = "high"  # at/below the shop's own reorder level; the date cannot be predicted without demand data
    # status for the stock-health summary
    if row.stock <= 0:
        row.status = "out"
    elif (row.reorder_level and row.stock <= row.reorder_level) or row.risk in ("critical", "high"):
        row.status = "low"
    elif row.forecast_available and ((row.rate and row.days_cover and row.days_cover > EXCESS_COVER_DAYS)
                                     or (not row.rate and row.observed_days >= SLOW_MIN_DAYS)):
        row.status = "excess"
    else:
        row.status = "sufficient"


# ------------------------------------------------------------------ the five views

def base(row: Row) -> dict:
    # "stock" is the Store shelf (what billing can sell); the Godown and goods in transit are reported separately
    return {"product_id": row.product_id, "name": row.name, "category": row.category, "stock": row.stock,
            "store_stock": row.stock, "godown_stock": row.godown, "in_transit": row.in_transit,
            "reorder_level": row.reorder_level}


def health(rows: list[Row], facts: dict) -> dict:
    counts = {k: 0 for k in ("out", "low", "sufficient", "excess", "not_recorded")}
    for r in rows:
        counts[r.status] += 1
    return {"total_products": len(rows), "out_of_stock": counts["out"], "low_stock": counts["low"],
            "sufficient": counts["sufficient"], "excess": counts["excess"], "not_recorded": counts["not_recorded"],
            "declining_demand": sum(1 for r in rows if r.trend == "decreasing"),
            "forecast_available": sum(1 for r in rows if r.forecast_available), **facts}


def stockout_row(r: Row) -> dict:
    if r.stock is not None and r.stock <= 0:
        reason = "Out of stock now" + (" (recorded stock is below zero: recount needed)" if r.stock < 0 else "")
    elif r.days_cover is not None:
        reason = (f"{r.stock} on hand at {r1(r.rate)} units/day lasts about {r1(r.days_cover)} days; "
                  f"lead time {r.lead_time} days{'' if r.lead_time_days is not None else ' (assumed)'}")
    elif r.risk == "high":
        reason = f"At or below the reorder level of {r.reorder_level}; not enough sales history to predict a date"
    elif r.forecast_available:
        reason = "No sales in the analysis period, so no stock-out is expected"
    else:
        reason = f"Not enough sales history ({r.observed_days} of {MIN_FORECAST_DAYS} days needed) to predict a stock-out"
    return {**base(r), "average_daily_sales": r1(r.rate), "days_until_stockout": r1(r.days_cover),
            "stockout_date": r.stockout_date.isoformat() if r.stockout_date else None, "risk": r.risk,
            "lead_time_days": r.lead_time, "lead_time_assumed": r.lead_time_days is None, "confidence": r.confidence,
            "reason": reason}


def stockout(rows: list[Row], risk: str | None = None) -> list[dict]:
    """Counted products, most urgent first. risk: one level, 'at_risk' (critical+high+medium) or None (all counted)."""
    out = [r for r in rows if r.stock is not None]
    if risk == "at_risk":
        out = [r for r in out if r.risk in ("critical", "high", "medium")]
    elif risk:
        out = [r for r in out if r.risk == risk]
    out.sort(key=lambda r: (RISK_ORDER.get(r.risk, 9), r.days_cover if r.days_cover is not None else 1e9, r.name))
    return [stockout_row(r) for r in out]


def reorder_row(r: Row) -> dict | None:
    """What to do about a product whose Store shelf is low: move units from the Godown when it has them (no supplier
    order needed), otherwise a supplier order sized on everything the shop holds (Store + Godown + in transit)."""
    if r.stock is None:
        return None
    store_short = r.stock <= 0 or (r.reorder_level and r.stock <= r.reorder_level) or r.risk in ("critical", "high")
    if store_short and r.godown > 0:
        target = (math.ceil(r.rate * (r.lead_time + REVIEW_DAYS) + r.safety_stock()) if r.forecast_available and r.rate
                  else max(r.reorder_level * 2, 1))
        qty = max(1, min(r.godown, target - max(r.stock, 0)))
        return {**base(r), "action": "transfer_from_godown", "average_daily_demand": r1(r.rate), "suggested_quantity": qty,
                "reorder_point": r.reorder_level, "safety_stock": None, "lead_time_days": 0, "lead_time_assumed": False,
                "coverage_after_days": r1((max(r.stock, 0) + qty) / r.rate) if r.rate else None, "confidence": r.confidence,
                "completeness": "complete", "risk": r.risk, "assumptions": [],
                "reason": f"The Store has {max(r.stock, 0)} on the shelf and the Godown holds {r.godown}: move {qty} to the Store "
                          "(a transfer, no supplier order needed)."}
    if r.godown or r.in_transit:   # size a supplier order on everything the shop already holds
        import dataclasses
        whole = dataclasses.replace(r, stock=r.stock + r.godown + r.in_transit)
        s = _supplier_row(whole)
        if s is not None:
            s.update(base(r))
            s["reason"] += f" (Counts {r.godown} in the Godown and {r.in_transit} in transit.)"
        return s
    return _supplier_row(r)


def _supplier_row(r: Row) -> dict | None:
    """A supplier-order suggestion for a counted product that has reached its reorder point, or None."""
    if r.stock is None:
        return None
    on_hand = max(r.stock, 0)
    note = None if r.lead_time_days is not None else f"Lead time not recorded: assumed {DEFAULT_LEAD_TIME_DAYS} days."
    if not r.forecast_available or not r.rate:
        if not (r.stock <= 0 or (r.reorder_level and r.stock <= r.reorder_level)):
            return None
        why = "Out of stock" if r.stock <= 0 else f"At or below the reorder level of {r.reorder_level}"
        detail = (f"not enough sales history ({r.observed_days} of {MIN_FORECAST_DAYS} days) to size an order"
                  if not r.forecast_available else "no sales in the analysis period, so there is no demand to size an order from")
        return {**base(r), "action": "order_from_supplier", "average_daily_demand": r1(r.rate), "suggested_quantity": None, "reorder_point": r.reorder_level,
                "safety_stock": None, "lead_time_days": r.lead_time, "lead_time_assumed": r.lead_time_days is None,
                "coverage_after_days": None, "confidence": r.confidence, "completeness": "incomplete",
                "reason": f"{why}; {detail}. Decide the quantity manually.", "assumptions": [n for n in [note] if n],
                "risk": r.risk}
    L = r.lead_time
    safety = r.safety_stock()
    rop = max(math.ceil(r.rate * L + safety), r.reorder_level)
    if r.stock > rop:
        return None
    target = max(r.rate * (L + REVIEW_DAYS) + safety, r.reorder_level)
    qty = math.ceil(target - on_hand)
    if qty <= 0:
        return None
    why = ("Out of stock" if r.stock <= 0 else
           f"{r.stock} on hand lasts about {r1(r.days_cover)} days, within the lead time" if r.days_cover is not None and r.days_cover <= L else
           f"{r.stock} on hand is at or below the reorder point of {rop}")
    trend = {"increasing": " Demand is increasing, so watch this product closely.",
             "decreasing": " Recent sales are lower, but that may be because it ran out of stock rather than lower demand."
             if r.stock <= 0 else " Demand is decreasing; consider ordering less."}.get(r.trend, "")
    assumptions = [n for n in [note] if n]
    if r.confidence == "low":
        assumptions.append("Little sales history: safety stock is 3 days of average demand.")
    return {**base(r), "action": "order_from_supplier", "average_daily_demand": r1(r.rate), "suggested_quantity": qty, "reorder_point": rop,
            "safety_stock": safety, "lead_time_days": L, "lead_time_assumed": r.lead_time_days is None,
            "coverage_after_days": r1((on_hand + qty) / r.rate), "confidence": r.confidence,
            "completeness": "assumed_lead_time" if r.lead_time_days is None else "complete",
            "reason": f"{why}. {qty} units cover {L} days of lead time + {REVIEW_DAYS} days + {safety} safety stock at {r1(r.rate)} units/day.{trend}",
            "assumptions": assumptions, "risk": r.risk}


def reorder(rows: list[Row]) -> list[dict]:
    out = [s for s in (reorder_row(r) for r in rows) if s]
    out.sort(key=lambda s: (s["completeness"] == "incomplete", RISK_ORDER.get(s["risk"], 9), s["name"]))
    return out


def slow_row(r: Row, window_days: int, t: date) -> dict | None:
    if r.known_since is None or r.observed_days < SLOW_MIN_DAYS:
        return None
    if r.stock is not None and r.stock <= 0:
        return None  # out of stock: no sales may simply mean nothing was on the shelf (it is in the stock-out list)
    flags, reasons = [], []
    since = (t - r.last_sold).days if r.last_sold else None
    if r.units == 0:
        flags.append("no_sales")
        reasons.append(f"No sales in the last {r.observed_days} days" + (f" (last sold {since} days ago)" if since is not None else " (never sold)"))
    elif r.rate is not None and r.rate < VERY_LOW_RATE:
        flags.append("very_low_sales")
        reasons.append(f"Only {r.units} unit(s) sold in {r.observed_days} days")
    if r.stock is not None and r.stock > 0:
        if r.rate and r.days_cover and r.days_cover > EXCESS_COVER_DAYS:
            flags.append("excess_stock")
            reasons.append(f"{r.stock} on hand is about {round(r.days_cover)} days of sales")
        idle = since if since is not None else (t - r.known_since).days
        if r.units == 0 and idle >= DEAD_STOCK_DAYS:
            flags.append("dead_stock_risk")
            reasons.append(f"{r.stock} unit(s) on the shelf with no sale for {idle} days: may become dead stock")
    if not flags:
        return None
    return {**base(r), "units_sold": r.units, "average_daily_sales": r1(r.rate), "analysis_days": r.observed_days,
            "window_days": window_days, "last_sold": r.last_sold.isoformat() if r.last_sold else None,
            "days_since_last_sale": since, "flags": flags, "reason": "; ".join(reasons)}


def slow_moving(rows: list[Row], window_days: int, t: date) -> tuple[list[dict], int]:
    """Flagged products, and how many on-sale products are too new (or of unknown age) to judge."""
    out = [s for s in (slow_row(r, window_days, t) for r in rows) if s]
    out.sort(key=lambda s: ("dead_stock_risk" not in s["flags"], s["units_sold"], -(s["stock"] or 0), s["name"]))
    too_new = sum(1 for r in rows if r.known_since is None or r.observed_days < SLOW_MIN_DAYS)
    return out, too_new


def forecast_row(r: Row) -> dict:
    ok = r.forecast_available
    return {**base(r), "units_sold": r.units, "observed_days": r.observed_days, "selling_days": r.selling_days,
            "average_daily_demand": r1(r.rate) if ok else None,
            "forecast_7_days": r1(r.rate * 7) if ok and r.rate is not None else None,
            "forecast_30_days": r1(r.rate * 30) if ok and r.rate is not None else None,
            "recent_daily": r1(r.recent_rate), "earlier_daily": r1(r.older_rate),
            "trend": r.trend, "confidence": r.confidence,
            "note": None if ok else (f"Not enough history: {r.observed_days} of {MIN_FORECAST_DAYS} days" if r.known_since
                                     else "Never sold or counted, so its history is unknown")}


def forecast(rows: list[Row], trend: str | None = None) -> tuple[list[dict], dict]:
    avail = [r for r in rows if r.forecast_available]
    totals = {"products_forecast": len(avail), "products_unavailable": len(rows) - len(avail),
              "units_next_7_days": r1(sum(r.rate * 7 for r in avail if r.rate)),
              "units_next_30_days": r1(sum(r.rate * 30 for r in avail if r.rate)),
              "increasing": sum(1 for r in rows if r.trend == "increasing"),
              "decreasing": sum(1 for r in rows if r.trend == "decreasing"),
              "stable": sum(1 for r in rows if r.trend == "stable")}
    out = [r for r in rows if not trend or r.trend == trend]
    out.sort(key=lambda r: (not r.forecast_available, -(r.rate or 0), r.name))
    return [forecast_row(r) for r in out], totals


def data_notes(rows: list[Row], facts: dict) -> list[str]:
    notes = []
    days = facts["shop_history_days"]
    if days == 0:
        notes.append("No paid bills yet, so there is no sales history to analyse.")
    elif days < facts["window_days"]:
        notes.append(f"GROZIA has {days} day(s) of sales history (since {facts['first_sale_in_shop']}), "
                     f"less than the {facts['window_days']}-day analysis period. Forecasts need {MIN_FORECAST_DAYS}+ days per product.")
    n = sum(1 for r in rows if r.stock is None)
    if n:
        notes.append(f"{n} product(s) have no recorded stock count: stock health, stock-out and reorder figures leave them out until counted.")
    n = sum(1 for r in rows if r.stock is not None and r.lead_time_days is None)
    if n:
        notes.append(f"{n} counted product(s) have no lead time recorded: reorder suggestions assume {DEFAULT_LEAD_TIME_DAYS} days for them.")
    n = sum(1 for r in rows if r.stock is not None and r.stock < 0)
    if n:
        notes.append(f"{n} product(s) show stock below zero (more sold than counted): recount them.")
    return notes


def find(rows: list[Row], name: str, window_days: int, t: date) -> list[dict]:
    """Everything known about matching products, with the inputs behind each figure (for 'why' questions)."""
    term = name.strip().lower()
    hits = [r for r in rows if term in r.name.lower()][:5]
    out = []
    for r in hits:
        out.append({**base(r), "stock_status": r.status, "lead_time_days": r.lead_time_days,
                    "known_since": r.known_since.isoformat() if r.known_since else None,
                    "last_sold": r.last_sold.isoformat() if r.last_sold else None,
                    "stock_out": stockout_row(r) if r.stock is not None else None,
                    "reorder": reorder_row(r), "slow_moving": slow_row(r, window_days, t), "forecast": forecast_row(r)})
    return out
