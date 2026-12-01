"""Business figures for AI Business Insights - calculated here, from database records only.

The AI never computes or looks up numbers itself: it receives (or asks, through read-only tools, for) the output
of these functions and explains it. Every figure follows the Accountant module's rules (finance.py): paid bills
only, prices include GST, bill-level discounts are shared across lines, refunds count on the day they are paid,
and missing purchase costs are reported rather than guessed. Stock analysis (stock-outs, reorders, forecasts) lives in
inventory_data.py; here a product lookup only reports its recorded stock on hand.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import finance
from app.services.billing import allocate_bill_discount
from app.services.finance import ZERO, money

PERIODS = ("today", "week", "month", "last_30_days")


PERIOD_LABEL = {"today": "Today", "week": "This week", "month": "This month", "last_30_days": "Last 30 days"}


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


TREND_MIN_UNITS = 3        # a product needs at least this many units in a window before its trend is judged


TREND_CHANGE = 0.25        # +-25% between windows counts as rising / declining


PROFIT_KEYS = ("cogs", "gross_profit", "operating_expenses", "net_profit", "profit_margin", "result", "cogs_complete",
               "uncosted_lines", "uncosted_sales_value", "expenses_by_category")


def f2(x) -> float:
    return float(money(x))


def pct_change(current: float, previous: float) -> float | None:
    """Percentage change, or None when there is nothing to compare against."""
    if not previous:
        return None
    return round((current - previous) / abs(previous) * 100, 1)


def check_range(start: date, end: date) -> None:
    if end > finance.today_ist():
        raise HTTPException(status_code=422, detail="The end date cannot be in the future")
    finance.validate_range(start, end)


def label_range(start: date, end: date) -> str:
    if start == end:
        return f"{start:%d %b %Y}"
    if start.year == end.year:
        return f"{start:%d %b} – {end:%d %b %Y}"
    return f"{start:%d %b %Y} – {end:%d %b %Y}"


# ------------------------------------------------------------------ periods

def period_window(period: str, today: date | None = None) -> tuple[date, date, date, date]:
    """(start, end, previous_start, previous_end): the period so far and the same span just before it."""
    t = today or finance.today_ist()
    if period == "today":
        return t, t, t - timedelta(days=1), t - timedelta(days=1)
    if period == "week":  # Monday..today vs last Monday..same weekday
        start = t - timedelta(days=t.weekday())
        return start, t, start - timedelta(days=7), t - timedelta(days=7)
    if period == "month":  # 1st..today vs 1st..same day of last month (shorter months are clamped)
        start = t.replace(day=1)
        prev_end_month = start - timedelta(days=1)
        prev_start = prev_end_month.replace(day=1)
        prev_end = prev_start.replace(day=min(t.day, prev_end_month.day))
        return start, t, prev_start, prev_end
    if period == "last_30_days":
        start = t - timedelta(days=29)
        return start, t, start - timedelta(days=30), start - timedelta(days=1)
    raise HTTPException(status_code=422, detail=f"Unknown period; use one of {', '.join(PERIODS)}")


# ------------------------------------------------------------------ totals

def summary(db: Session, start: date, end: date, include_profit: bool) -> dict:
    """Sales (and, if allowed, profit) totals for a date range, as the Accountant module computes them."""
    check_range(start, end)
    total, _ = finance.aggregate(finance.daily_totals(db, start, end), "day", start, end)
    out = finance.pnl(total)
    out.update(date_from=start.isoformat(), date_to=end.isoformat(), days=(end - start).days + 1,
               average_bill=round(out["gross_sales"] / out["transactions"], 2) if out["transactions"] else None)
    if not include_profit:
        for k in PROFIT_KEYS:
            out.pop(k, None)
    return out


def compare(db: Session, period: str, include_profit: bool, today: date | None = None) -> dict:
    start, end, pstart, pend = period_window(period, today)
    cur, prev = summary(db, start, end, include_profit), summary(db, pstart, pend, include_profit)
    keys = ["gross_sales", "transactions", "average_bill", "discounts", "refunds", "net_revenue"]
    if include_profit:
        keys += ["gross_profit", "net_profit", "operating_expenses", "cogs"]
    change = {k: pct_change(cur[k] or 0, prev[k] or 0) for k in keys}
    return {
        "period": period, "label": PERIOD_LABEL[period],
        "current": {"label": label_range(start, end), **cur},
        "previous": {"label": label_range(pstart, pend), **prev},
        "change_pct": change,
        "note": "Changes are null when the previous period had no activity to compare against.",
    }


def daily_series(db: Session, start: date, end: date) -> list[dict]:
    days = finance.daily_totals(db, start, end)
    return [{"date": d.isoformat(), "gross_sales": f2(t.gross_sales), "transactions": t.transactions} for d, t in sorted(days.items())]


def sales_patterns(db: Session, start: date, end: date) -> dict:
    """When customers buy: totals by weekday and by hour of day (IST), and the peaks."""
    check_range(start, end)
    lo, hi = finance.bounds(start, end)
    B = models.Bill
    local = func.timezone("Asia/Kolkata", B.created_at)
    rows = (db.query(func.extract("isodow", local), func.extract("hour", local), func.count(B.id), func.coalesce(func.sum(B.total), 0))
            .filter(B.created_at >= lo, B.created_at < hi, finance.PAID)
            .group_by(func.extract("isodow", local), func.extract("hour", local)).all())
    by_day = defaultdict(lambda: [0, ZERO])
    by_hour = defaultdict(lambda: [0, ZERO])
    for dow, hour, n, total in rows:
        by_day[int(dow)][0] += n
        by_day[int(dow)][1] += money(total)
        by_hour[int(hour)][0] += n
        by_hour[int(hour)][1] += money(total)
    weekdays = [{"weekday": WEEKDAYS[d - 1], "bills": v[0], "gross_sales": f2(v[1])} for d, v in sorted(by_day.items())]
    hours = [{"hour": f"{h:02d}:00–{(h + 1) % 24:02d}:00", "bills": v[0], "gross_sales": f2(v[1])} for h, v in sorted(by_hour.items())]
    peak_day = max(weekdays, key=lambda x: x["gross_sales"], default=None)
    peak_hour = max(hours, key=lambda x: x["gross_sales"], default=None)
    days = daily_series(db, start, end)
    best_day = max(days, key=lambda x: x["gross_sales"]) if any(d["gross_sales"] for d in days) else None
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "by_weekday": weekdays, "by_hour": hours,
            "peak_weekday": peak_day, "peak_hour": peak_hour, "best_day": best_day}


def expense_breakdown(db: Session, start: date, end: date) -> dict:
    check_range(start, end)
    E = models.Expense
    rows = (db.query(E.category, E.payment_mode, func.count(E.id), func.coalesce(func.sum(E.amount), 0))
            .filter(E.expense_date >= start, E.expense_date <= end, E.voided_at.is_(None))
            .group_by(E.category, E.payment_mode).all())
    by_cat: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for cat, _, _, amount in rows:
        by_cat[cat] += money(amount)
    total = sum(by_cat.values(), ZERO)
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "total": f2(total), "entries": sum(r[2] for r in rows),
            "by_category": [{"category": k, "amount": f2(v)} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])]}


# ------------------------------------------------------------------ products

@dataclass
class ProductLine:
    key: str
    product_id: int | None
    name: str
    category: str | None = None
    units: int = 0
    net_sales: Decimal = ZERO        # what customers paid for it (GST included), after all discounts, less refunds
    tax: Decimal = ZERO
    cost: Decimal = ZERO
    cost_known: bool = True
    units_returned: int = 0
    bills: int = 0

    def out(self, include_profit: bool) -> dict:
        revenue = self.net_sales - self.tax
        d = {"product_id": self.product_id, "name": self.name, "category": self.category, "units_sold": self.units,
             "units_returned": self.units_returned, "bills": self.bills, "net_sales": f2(self.net_sales)}
        if include_profit:
            d.update(revenue_ex_gst=f2(revenue), cost=f2(self.cost) if self.cost_known else None,
                     gross_profit=f2(revenue - self.cost) if self.cost_known else None,
                     margin_pct=round(float((revenue - self.cost) / revenue * 100), 1) if self.cost_known and revenue > 0 else None)
        return d


def product_lines(db: Session, start: date, end: date) -> dict[str, ProductLine]:
    """Per-product sales in a range: bill discounts shared across lines (as on the receipt), refunds paid in the range
    subtracted, purchase cost from the time of sale. Products deleted from the catalogue keep their sold name."""
    lo, hi = finance.bounds(start, end)
    B, I, P = models.Bill, models.BillItem, models.Product
    rows = (db.query(I.bill_id, B.bill_discount, I.product_id, I.product_name, I.quantity, I.line_total, I.tax_amount, I.unit_cost)
            .join(B, I.bill_id == B.id).filter(B.created_at >= lo, B.created_at < hi, finance.PAID)
            .order_by(I.bill_id, I.id).all())
    by_bill: dict[int, list] = defaultdict(list)
    for r in rows:
        by_bill[r.bill_id].append(r)
    lines: dict[str, ProductLine] = {}

    def line(pid, name) -> ProductLine:
        k = f"p{pid}" if pid else f"n:{name}"
        if k not in lines:
            lines[k] = ProductLine(k, pid, name)
        return lines[k]

    for items in by_bill.values():
        shares = allocate_bill_discount([money(i.line_total) for i in items], money(items[0].bill_discount))
        seen = set()
        for i, share in zip(items, shares):
            pl = line(i.product_id, i.product_name)
            pl.units += i.quantity
            pl.net_sales += money(i.line_total) - share
            pl.tax += money(i.tax_amount or 0)
            if i.unit_cost is None:
                pl.cost_known = False
            else:
                pl.cost += money(i.unit_cost) * i.quantity
            if pl.key not in seen:
                pl.bills += 1
                seen.add(pl.key)

    R = models.ReturnRequest
    for r, unit_cost in (db.query(R, I.unit_cost).join(I, I.id == R.bill_item_id)
                         .filter(R.status == "completed", R.refunded_at >= lo, R.refunded_at < hi).all()):
        pl = line(r.product_id, r.product_name)
        pl.units_returned += r.quantity
        pl.net_sales -= money(r.refund_amount)
        pl.tax -= money(r.refund_tax)
        if r.item_condition in models.RESTOCKABLE_CONDITIONS and unit_cost is not None:
            pl.cost -= money(unit_cost) * r.quantity

    ids = [pl.product_id for pl in lines.values() if pl.product_id]
    cats = dict(db.query(P.id, P.category).filter(P.id.in_(ids)).all()) if ids else {}
    for pl in lines.values():
        pl.category = cats.get(pl.product_id)
    return lines


SORTS = {"units": lambda d: (d["units_sold"], d["net_sales"]), "revenue": lambda d: (d["net_sales"], d["units_sold"]),
         "profit": lambda d: (d["gross_profit"] if d.get("gross_profit") is not None else float("-inf"), d["net_sales"])}


def product_performance(db: Session, start: date, end: date, include_profit: bool, sort_by: str = "revenue",
                        limit: int = 10, category: str | None = None) -> dict:
    check_range(start, end)
    if sort_by == "profit" and not include_profit:
        raise HTTPException(status_code=403, detail="Profit by product needs access to Accounts")
    items = [pl.out(include_profit) for pl in product_lines(db, start, end).values()]
    if category:
        items = [d for d in items if (d["category"] or "").lower() == category.lower()]
    if sort_by == "profit":
        items = [d for d in items if d["gross_profit"] is not None]
    items.sort(key=SORTS[sort_by], reverse=True)
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "sort_by": sort_by, "products_sold": len(items),
            "items": items[:limit]}


def product_trends(db: Session, window_days: int = 30, today: date | None = None, limit: int = 8) -> dict:
    """Last `window_days` vs the `window_days` before: rising and declining products (by units), and slow movers
    (products on sale that sold one unit or fewer in the latest window)."""
    t = today or finance.today_ist()
    cur_start = t - timedelta(days=window_days - 1)
    prev_end = cur_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=window_days - 1)
    cur, prev = product_lines(db, cur_start, t), product_lines(db, prev_start, prev_end)
    declining, rising = [], []
    for k in set(cur) | set(prev):
        c = cur[k].units if k in cur else 0
        p = prev[k].units if k in prev else 0
        name = (cur.get(k) or prev.get(k)).name
        row = {"name": name, "units_now": c, "units_before": p, "change_pct": pct_change(c, p),
               "net_sales_now": f2(cur[k].net_sales) if k in cur else 0.0, "net_sales_before": f2(prev[k].net_sales) if k in prev else 0.0}
        if p >= TREND_MIN_UNITS and c <= p * (1 - TREND_CHANGE):
            declining.append(row)
        elif c >= TREND_MIN_UNITS and (p == 0 or c >= p * (1 + TREND_CHANGE)):
            rising.append(row)
    declining.sort(key=lambda r: (r["units_now"] - r["units_before"]))
    rising.sort(key=lambda r: (r["units_before"] - r["units_now"]))
    P = models.Product
    sold = {k: cur[k].units for k in cur}
    slow = [{"product_id": p.id, "name": p.name, "category": p.category, "units_now": sold.get(f"p{p.id}", 0)}
            for p in db.query(P).filter(P.is_active.is_(True)).order_by(P.name).all() if sold.get(f"p{p.id}", 0) <= 1]
    slow.sort(key=lambda r: (r["units_now"], r["name"]))
    return {"window_days": window_days, "current": label_range(cur_start, t), "previous": label_range(prev_start, prev_end),
            "rule": f"Rising/declining = at least {TREND_MIN_UNITS} units in a window and a change of {int(TREND_CHANGE * 100)}% or more in units sold.",
            "declining": declining[:limit], "rising": rising[:limit], "slow_movers": slow[:limit], "slow_movers_total": len(slow)}


def find_products(db: Session, name: str, include_profit: bool, today: date | None = None) -> dict:
    """Look a product up by name and give its last-30-day sales next to the 30 days before."""
    t = today or finance.today_ist()
    P = models.Product
    matches = db.query(P).filter(P.name.ilike(f"%{name.strip()}%")).order_by(P.is_active.desc(), P.name).limit(5).all()
    if not matches:
        return {"query": name, "matches": [], "note": "No product with that name in the catalogue."}
    cur = product_lines(db, t - timedelta(days=29), t)
    prev = product_lines(db, t - timedelta(days=59), t - timedelta(days=30))
    out = []
    for p in matches:
        k = f"p{p.id}"
        row = {"product_id": p.id, "name": p.name, "category": p.category, "price": f2(p.price), "on_sale": p.is_active,
               "last_30_days": cur[k].out(include_profit) if k in cur else {"units_sold": 0, "net_sales": 0.0},
               "previous_30_days": prev[k].out(include_profit) if k in prev else {"units_sold": 0, "net_sales": 0.0}}
        if include_profit:
            row["purchase_cost"] = f2(p.cost_price) if p.cost_price is not None else None
        out.append(row)
    for row, p in zip(out, matches):
        row["stock_on_hand"] = p.stock_quantity if p.stock_quantity is not None else "not recorded (never counted)"
    return {"query": name, "matches": out}


def data_notes(db: Session, include_profit: bool) -> list[str]:
    """What the figures cannot tell, so neither the page nor the AI over-claims."""
    uncounted = (db.query(func.count(models.Product.id))
                 .filter(models.Product.is_active.is_(True), models.Product.stock_quantity.is_(None)).scalar())
    notes = [f"{uncounted} product(s) on sale have no recorded stock count, so stock advice for them can only be based on sales demand."] if uncounted else []
    if include_profit:
        n = db.query(func.count(models.Product.id)).filter(models.Product.is_active.is_(True), models.Product.cost_price.is_(None)).scalar()
        if n:
            notes.append(f"{n} product(s) on sale have no purchase cost, so profit for their sales is unknown and left out of product profit.")
    return notes


# ------------------------------------------------------------------ the dashboard snapshot

def snapshot(db: Session, period: str, include_profit: bool, today: date | None = None) -> dict:
    """Everything the AI Business Insights panel shows for a period (and what the AI analysis is written from)."""
    t = today or finance.today_ist()
    start, end, _, _ = period_window(period, t)
    trend_start = t - timedelta(days=29)
    pattern_start = min(start, trend_start)  # "today" alone says little about peaks; use at least 30 days
    perf = product_performance(db, start, end, include_profit, "revenue", 50)["items"]
    by_units = sorted(perf, key=SORTS["units"], reverse=True)[:5]
    by_profit = sorted((p for p in perf if p.get("gross_profit") is not None), key=SORTS["profit"], reverse=True)[:5] if include_profit else []
    return {
        "period": {"key": period, "label": PERIOD_LABEL[period], "date_from": start.isoformat(), "date_to": end.isoformat(),
                   "range_label": label_range(start, end)},
        "scope": {"profit": include_profit},
        "comparison": compare(db, period, include_profit, t),
        "trend_30_days": daily_series(db, trend_start, t),
        "patterns": sales_patterns(db, pattern_start, t),
        "products": {"best_sellers": by_units, "top_revenue": perf[:5], "top_profit": by_profit,
                     "trends": product_trends(db, 30, t)},
        "data_notes": data_notes(db, include_profit),
    }
