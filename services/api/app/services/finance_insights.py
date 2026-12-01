"""AI Financial Insights (Accounts) - every figure calculated here, from database records, with the Accountant
module's rules (finance.py): paid bills only, prices include GST, refunds count on the day they are paid, bill
discounts are shared across lines, purchase cost is the one recorded at the time of sale, voided expenses are left
out, and lines sold without a purchase cost are reported, never guessed.

Nothing here writes to the database. The AI only receives (or looks up through read-only tools) these results.
"""

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import finance
from app.services import insights_data as data

COMPARE_KEYS = ("gross_sales", "transactions", "average_bill", "discounts", "refunds", "gst_collected", "net_revenue", "cogs",
                "gross_profit", "operating_expenses", "net_profit", "profit_margin", "gross_margin")


TREND_MONTHS = 6


LOW_MARGIN_PCT = 10.0          # a costed product earning less than 10% gross margin (on revenue excluding GST)


PROFIT_DROP = 0.25             # a product's gross profit falling 25% or more against the previous period


UNUSUAL_RATIO = 1.5            # an expense category at 1.5x (or more) its average of the previous three periods


UNUSUAL_MIN_SHARE = 5.0        # ... and at least 5% of this period's expenses (small categories are not flagged)


EXPENSE_RISE_PCT = 25.0        # a category up 25% or more on the previous period


REVENUE_DROP_PCT = -10.0


MARGIN_DROP_POINTS = 3.0       # gross margin down 3 percentage points or more


DISCOUNT_RISE_POINTS = 2.0     # discount rate up 2 percentage points or more


REFUND_RATE_HIGH = 3.0         # refunds above 3% of gross sales


def r2(x) -> float | None:
    return None if x is None else round(float(x), 2)


def ratio(part: float, whole: float) -> float | None:
    """part / whole as a percentage, or None when the whole is 0 (undefined, not 0%)."""
    return round(part / whole * 100, 2) if whole else None


def previous_range(start: date, end: date) -> tuple[date, date]:
    """What a range is compared with. A month (1st to a later day of the same month) is compared with the same days of
    the previous month - the whole previous month for a whole month - so monthly bills such as rent and salaries fall
    in both periods (as on the Dashboard). Any other range is compared with the span of the same length just before."""
    if start.day == 1 and end > start and (start.year, start.month) == (end.year, end.month):
        prev_last = start - timedelta(days=1)
        pstart = prev_last.replace(day=1)
        whole_month = (end + timedelta(days=1)).day == 1
        return pstart, prev_last if whole_month else pstart.replace(day=min(end.day, prev_last.day))
    days = (end - start).days + 1
    return start - timedelta(days=days), start - timedelta(days=1)


def auto_group(start: date, end: date) -> str:
    days = (end - start).days + 1
    return "day" if days <= 31 else "week" if days <= 120 else "month"


def totals(db: Session, start: date, end: date, group: str = "day") -> tuple[dict, list[dict]]:
    total, series = finance.aggregate(finance.daily_totals(db, start, end), group, start, end)
    t = finance.pnl(total)
    t["average_bill"] = r2(t["gross_sales"] / t["transactions"]) if t["transactions"] else None
    t["gross_margin"] = ratio(t["gross_profit"], t["net_revenue"])
    t["discount_rate"] = ratio(t["discounts"], t["subtotal"])
    t["refund_rate"] = ratio(t["refunds"], t["gross_sales"])
    t["expense_ratio"] = ratio(t["operating_expenses"], t["net_revenue"])
    return t, series


def overview(db: Session, start: date, end: date) -> dict:
    """Totals for the range, the same-length range before it, and the change of each key figure."""
    data.check_range(start, end)
    pstart, pend = previous_range(start, end)
    cur, _ = totals(db, start, end)
    prev, _ = totals(db, pstart, pend)
    change = {k: data.pct_change(cur[k] or 0, prev[k] or 0) for k in COMPARE_KEYS}
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "label": data.label_range(start, end),
            "days": (end - start).days + 1, "current": cur,
            "previous": {"date_from": pstart.isoformat(), "date_to": pend.isoformat(), "label": data.label_range(pstart, pend), **prev},
            "change_pct": change,
            "note": "change_pct is null when the previous period had nothing to compare against."}


def revenue(db: Session, start: date, end: date) -> dict:
    """Where revenue came from: over time, by payment method, by category and by product (profit included)."""
    data.check_range(start, end)
    group = auto_group(start, end)
    t, series = totals(db, start, end, group)
    pay = [{"method": m, "amount": t[f"{m}_sales"], "bills": t[f"{m}_count"], "share_pct": ratio(t[f"{m}_sales"], t["gross_sales"])}
           for m in ("cash", "card", "upi")]
    products = [pl.out(True) for pl in data.product_lines(db, start, end).values()]
    cats: dict[str, dict] = defaultdict(lambda: {"net_sales": 0.0, "units_sold": 0, "gross_profit": 0.0, "profit_known": True})
    for p in products:
        c = cats[p["category"] or "Removed products"]
        c["net_sales"] += p["net_sales"]
        c["units_sold"] += p["units_sold"]
        if p["gross_profit"] is None:
            c["profit_known"] = False
        else:
            c["gross_profit"] += p["gross_profit"]
    total_sales = sum(c["net_sales"] for c in cats.values())
    by_category = sorted(({"category": k, "net_sales": r2(v["net_sales"]), "units_sold": v["units_sold"],
                           "share_pct": ratio(v["net_sales"], total_sales),
                           "gross_profit": r2(v["gross_profit"]) if v["profit_known"] else None} for k, v in cats.items()),
                         key=lambda c: -c["net_sales"])
    costed = [p for p in products if p["gross_profit"] is not None]
    return {
        "date_from": start.isoformat(), "date_to": end.isoformat(), "group": group,
        "series": [{"key": s["key"], "label": s["label"], "gross_sales": s["gross_sales"], "net_revenue": s["net_revenue"],
                    "gross_profit": s["gross_profit"], "net_profit": s["net_profit"], "transactions": s["transactions"]} for s in series],
        "payment_mix": pay,
        "average_bill": t["average_bill"], "discount_rate": t["discount_rate"], "refund_rate": t["refund_rate"],
        "by_category": by_category,
        "top_revenue_products": sorted(products, key=lambda p: -p["net_sales"])[:5],
        "top_profit_products": sorted(costed, key=lambda p: -p["gross_profit"])[:5],
        "loss_making_products": sorted((p for p in costed if p["gross_profit"] < 0), key=lambda p: p["gross_profit"])[:5],
        # below LOW_MARGIN_PCT, biggest sellers first: high revenue on a thin margin matters most
        "low_margin_products": sorted((p for p in costed if p["margin_pct"] is not None and p["margin_pct"] < LOW_MARGIN_PCT),
                                      key=lambda p: -p["net_sales"])[:8],
        "low_margin_threshold_pct": LOW_MARGIN_PCT,
        "products_without_cost": sorted({p["name"] for p in products if p["gross_profit"] is None}),
    }


def profit_changes(db: Session, start: date, end: date) -> list[dict]:
    """Costed products whose gross profit fell PROFIT_DROP or more against the previous same-length period."""
    pstart, pend = previous_range(start, end)
    cur = {k: pl.out(True) for k, pl in data.product_lines(db, start, end).items()}
    prev = {k: pl.out(True) for k, pl in data.product_lines(db, pstart, pend).items()}
    out = []
    for k, p in prev.items():
        before = p["gross_profit"]
        now = cur.get(k, {"gross_profit": 0.0, "units_sold": 0, "margin_pct": None})
        if before is None or before <= 0 or now["gross_profit"] is None:
            continue
        if now["gross_profit"] <= before * (1 - PROFIT_DROP):
            out.append({"product_id": p["product_id"], "name": p["name"], "category": p["category"],
                        "gross_profit": r2(now["gross_profit"]), "previous_gross_profit": r2(before),
                        "change_pct": data.pct_change(now["gross_profit"], before), "units_sold": now["units_sold"],
                        "previous_units_sold": p["units_sold"], "margin_pct": now.get("margin_pct"), "previous_margin_pct": p["margin_pct"]})
    out.sort(key=lambda r: r["gross_profit"] - r["previous_gross_profit"])
    return out[:8]


def expenses(db: Session, start: date, end: date) -> dict:
    """Operating expenses by category, against the previous same-length period and against revenue."""
    data.check_range(start, end)
    pstart, pend = previous_range(start, end)
    cur, prev = data.expense_breakdown(db, start, end), data.expense_breakdown(db, pstart, pend)
    before = {c["category"]: c["amount"] for c in prev["by_category"]}
    now = {c["category"]: c["amount"] for c in cur["by_category"]}
    rows = [{"category": k, "amount": now.get(k, 0.0), "previous": before.get(k, 0.0), "share_pct": ratio(now.get(k, 0.0), cur["total"]),
             "change_pct": data.pct_change(now.get(k, 0.0), before.get(k, 0.0))} for k in sorted(set(now) | set(before))]
    rows.sort(key=lambda r: (-r["amount"], -r["previous"]))
    t, _ = totals(db, start, end)
    # unusual: against the average of up to three earlier comparable periods (one period is too noisy a baseline).
    # Only periods inside the recorded expense history count, and at least two are needed: a young shop's first rent
    # payment is not "unusual", it is just the first one on record.
    E = models.Expense
    first_expense = db.query(func.min(E.expense_date)).filter(E.voided_at.is_(None)).scalar()
    history: dict[str, list[float]] = defaultdict(list)
    periods = 0
    a, z = start, end
    for _ in range(3):
        a, z = previous_range(a, z)
        if first_expense is None or a < first_expense:
            break
        periods += 1
        amounts = {c["category"]: c["amount"] for c in data.expense_breakdown(db, a, z)["by_category"]}
        for k in set(now) | set(amounts):
            history[k].append(amounts.get(k, 0.0))
    unusual = []
    for k, amount in (now.items() if periods >= 2 else ()):
        avg = sum(history[k]) / periods if history[k] else 0.0
        share = ratio(amount, cur["total"]) or 0
        if share >= UNUSUAL_MIN_SHARE and (avg == 0 or amount >= avg * UNUSUAL_RATIO):
            unusual.append({"category": k, "amount": amount, "average_previous_3": r2(avg), "share_pct": share,
                            "times_average": round(amount / avg, 2) if avg else None,
                            "reason": f"new this period (nothing in the {periods} periods before)" if avg == 0
                            else f"{round(amount / avg, 1)}x its average of the {periods} previous periods"})
    unusual.sort(key=lambda r: -r["amount"])
    increasing = sorted((r for r in rows if r["amount"] > r["previous"] and r["previous"] > 0),
                        key=lambda r: -(r["amount"] - r["previous"]))
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "total": cur["total"], "entries": cur["entries"],
            "increasing": [{**r, "increase": r2(r["amount"] - r["previous"])} for r in increasing],
            "unusual": unusual, "baseline_periods": periods,
            "baseline": f"the {periods} previous comparable periods" if periods >= 2
            else "not enough expense history yet (needs two earlier comparable periods)",
            "previous_total": prev["total"], "change_pct": data.pct_change(cur["total"], prev["total"]),
            "expense_ratio": t["expense_ratio"], "net_revenue": t["net_revenue"], "by_category": rows,
            "largest": rows[0] if rows and rows[0]["amount"] else None,
            "biggest_increase": max((r for r in rows if r["change_pct"] is not None and r["change_pct"] > 0),
                                    key=lambda r: r["amount"] - r["previous"], default=None)}


def monthly_trend(db: Session, end: date, months: int = TREND_MONTHS) -> list[dict]:
    """Month by month up to `end` (the last month runs to `end` only)."""
    first = end.replace(day=1)
    for _ in range(months - 1):
        first = (first - timedelta(days=1)).replace(day=1)
    _, series = finance.aggregate(finance.daily_totals(db, first, end), "month", first, end)
    have = {s["key"]: s for s in series}
    out, m = [], first
    while m <= end:
        s = have.get(m.isoformat())
        out.append({"month": f"{m:%b %Y}", "key": m.isoformat(),
                    **{k: (s[k] if s else 0.0) for k in ("gross_sales", "net_revenue", "cogs", "gross_profit", "operating_expenses", "net_profit")},
                    "transactions": s["transactions"] if s else 0, "profit_margin": s["profit_margin"] if s else None})
        m = (m + timedelta(days=32)).replace(day=1)
    return out


def cash_check(db: Session, start: date, end: date) -> dict:
    """Cash verification in the range: matched / short / excess days, the net difference, and days with cash sales not yet
    verified. Read-only and separate from profit: it never changes a verification."""
    data.check_range(start, end)
    V = models.CashVerification
    rows = (db.query(V).filter(V.is_current.is_(True), V.business_date >= start, V.business_date <= end)
            .order_by(V.business_date).all())
    by = {"matched": 0, "shortage": 0, "excess": 0}
    for v in rows:
        by[v.status] += 1
    verified = {v.business_date for v in rows}
    # same rule as the Accountant reports (finance_reports.build): a day with cash sales needs a verification
    cash_days = [d for d, t in finance.daily_totals(db, start, end).items() if t.cash_sales > 0 and d <= finance.today_ist()]
    unverified = sorted(d for d in cash_days if d not in verified)
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "days_verified": len(rows), **by,
            "net_difference": r2(sum(v.difference for v in rows)) if rows else 0.0,
            "total_shortage": r2(sum(v.difference for v in rows if v.difference < 0)) if rows else 0.0,
            "largest_shortage": min(({"date": v.business_date.isoformat(), "difference": r2(v.difference)} for v in rows if v.difference < 0),
                                    key=lambda x: x["difference"], default=None),
            "unverified_cash_days": [d.isoformat() for d in unverified][:31], "unverified_count": len(unverified)}


def revenue_at_a_glance(db: Session, today: date | None = None) -> list[dict]:
    """Today, this week and this month so far, each against the same span just before (as on the Dashboard)."""
    t = today or finance.today_ist()
    out = []
    for key in ("today", "week", "month"):
        start, end, pstart, pend = data.period_window(key, t)
        cur, _ = totals(db, start, end)
        prev, _ = totals(db, pstart, pend)
        out.append({"period": key, "label": data.PERIOD_LABEL[key], "range": data.label_range(start, end),
                    "compared_with": data.label_range(pstart, pend), "date_from": start.isoformat(), "date_to": end.isoformat(),
                    "gross_sales": cur["gross_sales"], "net_revenue": cur["net_revenue"], "net_profit": cur["net_profit"],
                    "transactions": cur["transactions"], "previous_gross_sales": prev["gross_sales"],
                    "change_pct": data.pct_change(cur["gross_sales"], prev["gross_sales"])})
    return out


def signals(ov: dict, rev: dict, exp: dict, drops: list[dict], cash: dict) -> list[dict]:
    """Findings computed from the figures, each with its evidence. AI recommendations must cite these (by id): a
    recommendation without a finding behind it is dropped by the server."""
    cur, prev, ch = ov["current"], ov["previous"], ov["change_pct"]
    period, compared = ov["label"], ov["previous"]["label"]
    out: list[dict] = []

    def add(kind: str, title: str, severity: str, evidence: dict):
        out.append({"id": f"S{len(out) + 1}", "kind": kind, "title": title, "severity": severity,
                    "period": period, "compared_with": compared, "evidence": evidence})

    if ch["gross_sales"] is not None and ch["gross_sales"] <= REVENUE_DROP_PCT:
        add("revenue_decline", f"Gross sales fell {abs(ch['gross_sales'])}%", "high",
            {"gross_sales": cur["gross_sales"], "previous_gross_sales": prev["gross_sales"], "change_pct": ch["gross_sales"]})
    if cur["net_profit"] < 0:
        add("net_loss", "The shop made a net loss", "high",
            {"net_profit": cur["net_profit"], "gross_profit": cur["gross_profit"], "operating_expenses": cur["operating_expenses"]})
    elif ch["net_profit"] is not None and ch["net_profit"] <= -25 and prev["net_profit"] > 0:
        add("profit_decline", f"Net profit fell {abs(ch['net_profit'])}%", "high",
            {"net_profit": cur["net_profit"], "previous_net_profit": prev["net_profit"], "change_pct": ch["net_profit"]})
    if cur["gross_margin"] is not None and prev["gross_margin"] is not None and prev["gross_margin"] - cur["gross_margin"] >= MARGIN_DROP_POINTS:
        add("margin_decline", f"Gross margin down {round(prev['gross_margin'] - cur['gross_margin'], 2)} points", "medium",
            {"gross_margin": cur["gross_margin"], "previous_gross_margin": prev["gross_margin"]})
    for r in exp["increasing"]:
        if r["change_pct"] is not None and r["change_pct"] >= EXPENSE_RISE_PCT:
            add("expense_increase", f"{r['category']} expenses up {r['change_pct']}%", "medium",
                {"category": r["category"], "amount": r["amount"], "previous": r["previous"], "increase": r["increase"]})
    for r in exp["unusual"]:
        add("unusual_expense", f"Unusual {r['category']} spending", "medium",
            {"category": r["category"], "amount": r["amount"], "average_before": r["average_previous_3"], "reason": r["reason"]})
    for p in rev["low_margin_products"][:5]:
        add("low_margin_product", f"{p['name']} earns a {p['margin_pct']}% margin" if p["margin_pct"] >= 0 else f"{p['name']} sells at a loss",
            "high" if p["gross_profit"] < 0 else "medium",
            {"product": p["name"], "net_sales": p["net_sales"], "revenue_ex_gst": p["revenue_ex_gst"], "cost": p["cost"],
             "gross_profit": p["gross_profit"], "margin_pct": p["margin_pct"], "units_sold": p["units_sold"]})
    for p in drops[:3]:
        add("declining_product_profit", f"{p['name']}'s gross profit fell {abs(p['change_pct'])}%", "medium",
            {"product": p["name"], "gross_profit": p["gross_profit"], "previous_gross_profit": p["previous_gross_profit"],
             "units_sold": p["units_sold"], "previous_units_sold": p["previous_units_sold"]})
    if cur["discount_rate"] is not None and cur["discount_rate"] >= DISCOUNT_RISE_POINTS and (
            prev["discount_rate"] is None or cur["discount_rate"] - prev["discount_rate"] >= DISCOUNT_RISE_POINTS):
        add("discount_increase", f"Discounts at {cur['discount_rate']}% of list price", "medium",
            {"discounts": cur["discounts"], "discount_rate": cur["discount_rate"], "previous_discount_rate": prev["discount_rate"]})
    if cur["refund_rate"] is not None and cur["refund_rate"] >= REFUND_RATE_HIGH:
        add("high_refunds", f"Refunds at {cur['refund_rate']}% of gross sales", "medium",
            {"refunds": cur["refunds"], "refund_count": cur["refund_count"], "refund_rate": cur["refund_rate"],
             "previous_refunds": prev["refunds"]})
    if cur["uncosted_lines"]:
        add("missing_costs", "Purchase costs are missing for some sales", "medium",
            {"uncosted_lines": cur["uncosted_lines"], "uncosted_sales_value": cur["uncosted_sales_value"],
             "products": rev["products_without_cost"][:8], "effect": "COGS understated, profit overstated"})
    if cash["shortage"]:
        add("cash_shortage", f"Cash was short on {cash['shortage']} day(s)", "medium",
            {"days_short": cash["shortage"], "total_shortage": cash["total_shortage"], "largest_shortage": cash["largest_shortage"],
             "note": "Cash verification compares counted cash with expected cash; it does not change profit."})
    return out


def notes(ov: dict, rev: dict, cash: dict) -> list[str]:
    """What the figures cannot tell, so neither the page nor the AI over-claims."""
    cur, out = ov["current"], []
    if not cur["transactions"] and not cur["refunds"] and not cur["operating_expenses"]:
        out.append("No sales, refunds or expenses were recorded in this period.")
    if cur["uncosted_lines"]:
        out.append(f"{cur['uncosted_lines']} sold line(s) worth ₹{cur['uncosted_sales_value']:,.2f} have no purchase cost, so "
                   "cost of goods sold is understated and profit is overstated for them" +
                   (f" ({', '.join(rev['products_without_cost'][:5])})." if rev["products_without_cost"] else "."))
    if cur["lines_without_gst_rate"]:
        out.append(f"{cur['lines_without_gst_rate']} sold line(s) have no GST rate, so GST collected may be understated.")
    if cash["unverified_count"]:
        out.append(f"{cash['unverified_count']} day(s) with cash sales have no cash verification yet.")
    if ov["previous"]["transactions"] == 0:
        out.append(f"The previous period ({ov['previous']['label']}) had no sales, so percentage changes are not available.")
    return out


def named_periods(today: date | None = None) -> dict[str, dict]:
    """The calendar the chatbot works with, resolved here in shop time (IST) so the model never does date arithmetic."""
    t = today or finance.today_ist()
    week = t - timedelta(days=t.weekday())
    month = t.replace(day=1)
    last_month_end = month - timedelta(days=1)
    year = t.replace(month=1, day=1)
    ranges = {
        "today": (t, t), "yesterday": (t - timedelta(days=1), t - timedelta(days=1)),
        "this_week": (week, t), "last_week": (week - timedelta(days=7), week - timedelta(days=1)),
        "this_month": (month, t), "last_month": (last_month_end.replace(day=1), last_month_end),
        "this_year": (year, t), "last_year": (year.replace(year=year.year - 1), year - timedelta(days=1)),
        "last_7_days": (t - timedelta(days=6), t), "last_30_days": (t - timedelta(days=29), t),
    }
    return {k: {"date_from": a.isoformat(), "date_to": b.isoformat(), "label": data.label_range(a, b)} for k, (a, b) in ranges.items()}


def daily_sales(db: Session, start: date, end: date) -> dict:
    """Sales day by day (days without sales included), with the best and the lowest selling day."""
    data.check_range(start, end)
    days = finance.daily_totals(db, start, end)
    rows = []
    d = start
    while d <= end:
        t = finance.pnl(days[d]) if d in days else None
        rows.append({"date": d.isoformat(), "weekday": data.WEEKDAYS[d.weekday()], "gross_sales": t["gross_sales"] if t else 0.0,
                     "net_revenue": t["net_revenue"] if t else 0.0, "transactions": t["transactions"] if t else 0})
        d += timedelta(days=1)
    selling = [r for r in rows if r["transactions"]]
    total = sum(r["gross_sales"] for r in rows)
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "label": data.label_range(start, end), "days": len(rows),
            "total_gross_sales": r2(total), "average_per_day": r2(total / len(rows)) if rows else None,
            "best_day": max(selling, key=lambda r: r["gross_sales"], default=None),
            "lowest_selling_day": min(selling, key=lambda r: r["gross_sales"], default=None),
            "days_without_sales": len(rows) - len(selling),
            "by_day": rows if len(rows) <= 62 else rows[-62:],
            "note": None if len(rows) <= 62 else "by_day lists the last 62 days; best and lowest days cover the whole range."}


def slow_products(db: Session, start: date, end: date, limit: int = 10) -> dict:
    """Products on sale that sold the fewest units in the range (unsold ones included), slowest first."""
    data.check_range(start, end)
    lines = data.product_lines(db, start, end)
    P = models.Product
    out = []
    for p in db.query(P).filter(P.is_active.is_(True)).all():
        pl = lines.get(f"p{p.id}")
        added = p.created_at.astimezone(finance.IST).date() if p.created_at else None
        out.append({"product_id": p.id, "name": p.name, "category": p.category, "units_sold": pl.units if pl else 0,
                    "net_sales": r2(pl.net_sales) if pl else 0.0, "stock_on_hand": p.stock_quantity,
                    "added_during_period": bool(added and added > start), "added_on": added.isoformat() if added else None})
    out.sort(key=lambda r: (r["units_sold"], r["net_sales"], r["name"]))
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "products_on_sale": len(out), "items": out[:limit],
            "note": "Products added during the period had less time to sell; say so rather than calling them slow."}


def snapshot(db: Session, start: date, end: date) -> dict:
    """Everything the AI Financial Insights page shows for a range (and what the AI analysis is written from)."""
    ov = overview(db, start, end)
    rev = revenue(db, start, end)
    exp = expenses(db, start, end)
    cash = cash_check(db, start, end)
    drops = profit_changes(db, start, end)
    return {"range": {"date_from": start.isoformat(), "date_to": end.isoformat(), "label": ov["label"], "days": ov["days"],
                      "compared_with": ov["previous"]["label"]},
            "at_a_glance": revenue_at_a_glance(db), "overview": ov, "revenue": rev, "expenses": exp,
            "profit_changes": drops, "trend": monthly_trend(db, end), "cash": cash,
            "signals": signals(ov, rev, exp, drops, cash), "data_notes": notes(ov, rev, cash)}
