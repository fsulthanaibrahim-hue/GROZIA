"""Built-in answers for the GROZIA chat when no AI provider is configured (ANTHROPIC_API_KEY not set).

The question is matched to one of GROZIA's read-only lookups by plain keyword rules (no AI), the lookup runs through
ai_assistant.run_tool - so the user's permissions are checked exactly as for AI answers - and the result is written
out as short sentences from the figures themselves. Every built-in answer says that it came from GROZIA with the AI
off; nothing is presented as an AI response. As soon as a key is configured the AI assistant takes over again.
"""

import difflib
import re

from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app import models
from app.db.session import SessionLocal
from app.services import ai
from app.services import ai_assistant as A
from app.services import finance_insights as fin

MODEL_TAG = "grozia-builtin"


FOOTER = ""  # answers carry no technical notes; the chat explains once that full AI conversation is off


PERIOD_WORDS = [("last 7 days", "last_7_days"), ("last 30 days", "last_30_days"), ("last week", "last_week"),
                ("this week", "this_week"), ("last month", "last_month"), ("this month", "this_month"),
                ("last year", "last_year"), ("this year", "this_year"), ("yesterday", "yesterday"), ("today", "today")]


def inr(x) -> str:
    x = float(x or 0)
    whole, frac = f"{abs(x):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    s = ",".join(([head] if head else []) + groups + [tail]) if head or groups else tail
    return f"{'-' if x < 0 else ''}₹{s}.{frac}"


def period(q: str, default: str) -> tuple[str, dict]:
    cal = fin.named_periods()
    key = next((k for w, k in PERIOD_WORDS if w in q), default)
    return key, cal[key]


def rng(p: dict) -> dict:
    return {"date_from": p["date_from"], "date_to": p["date_to"]}


def has(q: str, *words: str) -> bool:
    return any(re.search(rf"\b{w}", q) for w in words)


# ------------------------------------------------------------------ remembering the product being discussed

def product_in(db: Session, text: str) -> str | None:
    """A product of the catalogue named in the text (exact name, one of its words, or a close spelling)."""
    names = [n for (n,) in db.query(models.Product.name).all()]
    low = text.lower()
    for n in sorted(names, key=len, reverse=True):
        if n.lower() in low:
            return n
    words = re.findall(r"[a-z][a-z0-9-]{3,}", low)
    for n in names:
        parts = [p for p in re.findall(r"[a-z][a-z0-9-]{3,}", n.lower()) if p not in {"pack", "bottle", "litre"}]
        if any(w in parts for w in words) or any(difflib.get_close_matches(w, parts, n=1, cutoff=0.85) for w in words):
            return n
    return None


def remembered_product(db: Session, question: str, prior: list[dict]) -> str | None:
    found = product_in(db, question)
    if found:
        return found
    for turn in reversed(prior):  # follow-ups ("how many were sold?") refer to the product discussed last
        if turn["role"] == "user":
            found = product_in(db, turn["content"])
            if found:
                return found
    return None


# ------------------------------------------------------------------ question -> lookup

def plan(db: Session, acc: A.Access, question: str, prior: list[dict]):
    """('text', reply) or ('tool', name, args, period label)."""
    q = " ".join(question.lower().split())
    if re.fullmatch(r"(hi+|hello|hey|hai|namaste|good (morning|afternoon|evening))[\s!.,]*(there|grozia)?[\s!.]*", q):
        return "text", greeting(acc)
    if has(q, "what can you", "help", "what can i ask", "what do you do"):
        return "text", capabilities(acc)
    if has(q, "joke", "poem", "weather", "cricket", "movie", "song", "recipe", "news"):
        return "text", ("I'm here for your shop's business information, so I can't help with that. Try for example:\n"
                        + "\n".join(f"- {s}" for s in A.suggestions(acc, None, 3)))
    named = product_in(db, question)
    # The product discussed earlier is only used for real follow-ups ("what about it?", "how many were sold?").
    follow_up = bool(re.search(r"\b(it|its|it's|that|this one|them|those|were sold|was sold|how much stock|how many left)\b", q))
    product = named or (remembered_product(db, question, prior) if follow_up else None)

    if has(q, "expir", "best before", "use by", "use-by", "out of date"):
        if has(q, "no expiry", "without expiry", "without an expiry", "not recorded", "missing expiry"):
            status = "no_expiry"
        elif has(q, "expires today", "expire today", "expiring today"):
            status = "expiring_today"
        elif has(q, "this month"):
            status = "this_month"
        elif has(q, "7 days", "seven days", "this week", "next week", "soon", "upcoming"):
            status = "next_7_days"
        elif has(q, "expired"):
            status = "expired"
        elif product_in(db, question) or has(q, "next expiry", "when does", "when do"):
            status = "all"
        else:
            status = "at_risk"
        return "tool", "get_expiry_report", {"status": status, **({"product": product} if product else {})}, ""
    if has(q, "stock movement", "stock change", "movements"):
        _, p = period(q, "today")
        return "tool", "get_stock_movements", {**rng(p), **({"product": product} if product_in(db, question) else {})}, p["label"]
    if has(q, "reorder", "replenish", "order more", "restock"):
        return ("tool", "get_reorder_suggestions", {}, "") if acc.inventory else ("tool", "search_products", {"stock": "low", "sort_by": "stock_low"}, "")
    if has(q, "run out", "stock-out", "stockout", "running out"):
        return "tool", "get_stockout_risks", {"within_days": 30 if "month" in q else 7}, ""
    if has(q, "forecast", "demand", "insufficient"):
        return "tool", "get_demand_forecast", ({"trend": "insufficient"} if "insufficient" in q else {}), ""
    if has(q, "slow", "excess", "dead stock"):
        return "tool", "get_slow_moving", {}, ""
    if has(q, "summary", "overview", "attention", "problem", "issue", "pending work", "how is (the|my|our) (business|shop|store|supermarket)",
           "how are we doing", "what happened", "status of the shop"):
        key, p = period(q, "today")
        key = key if key in ("today", "yesterday", "this_week", "last_week", "this_month", "last_month") else "today"
        return "tool", "get_business_overview", {"period": key}, p["label"]
    if has(q, "supplier", "vendor", "payable", "how much do we owe", "purchase invoice", "purchases from"):
        name = next((v.company_name for v in db.query(models.Vendor).all() if v.company_name.lower() in q), None)
        return "tool", "get_vendors_and_purchases", {**({"query": name} if name else {}),
                                                     **({"only_outstanding": True} if has(q, "owe", "outstanding", "due", "overdue", "payable") else {})}, ""
    if has(q, "damage", "damaged", "breakage", "write-off", "written off", "write off"):
        return "tool", "get_damage_and_loss", {"status": "pending" if has(q, "pending", "waiting", "approve") else "all"}, ""
    if has(q, "godown", "warehouse", "back store", "transfer"):
        return "tool", "get_godown_and_store", {**({"product": product} if product else {})}, ""
    if has(q, "expense", "spend", "spent", "cost us"):
        _, p = period(q, "this_month")
        return "tool", "get_expense_analysis", rng(p), p["label"]
    if has(q, "profit", "loss", "margin", "earn", "money did we make", "make money"):
        _, p = period(q, "this_month")
        return "tool", "get_financial_summary", rng(p), p["label"]
    if has(q, "cash verification", "cash count", "cash short", "shortage"):
        _, p = period(q, "this_week")
        return "tool", "get_cash_verification", rng(p), p["label"]
    if has(q, "sold the most", "best sell", "best-sell", "top sell", "top product", "most sold", "highest sales", "sells the most"):
        _, p = period(q, "this_month")
        return "tool", "get_top_products", {**rng(p), "sort_by": "units", "limit": 5}, p["label"]
    if product and has(q, "sold", "sell", "sales"):
        _, p = period(q, "this_month")
        return "tool", "get_product_sales", {"product": product, **rng(p)}, p["label"]
    if has(q, "out of stock"):
        return "tool", "search_products", {"stock": "out"}, ""
    if has(q, "low stock", "low in stock", "below (the |their )?reorder", "lowest stock", "running low"):
        return "tool", "search_products", {"stock": "low", "sort_by": "stock_low"}, ""
    if has(q, "stock situation", "inventory summary", "how is the stock", "stock health", "inventory status"):
        return ("tool", "get_stock_health", {}, "") if acc.inventory else ("tool", "search_products", {"stock": "low", "sort_by": "stock_low"}, "")
    if has(q, "inactive"):
        return "tool", "search_products", {"status": "inactive"}, ""
    if has(q, "how many products", "products do we have", "all products", "product list", "categor"):
        cats = [c for (c,) in db.query(models.Product.category).distinct().all() if c and c.lower() in q]
        return "tool", "search_products", {**({"category": cats[0]} if cats else {}), "limit": 25}, ""
    if has(q, "shift", "clock in", "clock out", "opening cash", "expected cash", "cash in (the |my )?drawer", "drawer"):
        return "tool", "get_my_shift", {}, ""
    if has(q, "bill", "invoice", "receipt"):
        _, p = period(q, "today")
        me = bool(re.search(r"\b(my|i|me)\b", q))
        return "tool", "search_bills", {**rng(p), **({"cashier": "me"} if me else {}), "limit": 5}, p["label"]
    if has(q, "customer"):
        sort = ("most_visits" if has(q, "frequent", "regular", "loyal") else "top_spend" if has(q, "top", "spend", "best customer")
                else "inactive" if has(q, "inactive", "not purchased", "not bought", "haven't", "have not") else "recent")
        return "tool", "search_customers", {"sort_by": sort, "limit": 5}, ""
    if has(q, "complaint"):
        return "tool", "get_complaints", {"status": "unresolved" if has(q, "pending", "open", "unresolved") else "all"}, ""
    if has(q, "refund"):
        _, p = period(q, "this_month")
        return "tool", "get_returns", rng(p), p["label"]
    if has(q, "return"):
        return "tool", "get_returns", {"status": "open"}, ""
    if has(q, "alert"):
        return "tool", "get_alerts", {"status": "open"}, ""
    if has(q, "notification"):
        return "tool", "get_my_notifications", {}, ""
    if has(q, "staff", "user", "employee", "role", "account access"):
        return "tool", "get_users_and_roles", {}, ""
    if has(q, "sales", "revenue", "sold", "sell", "turnover", "takings", "income", "payment"):
        _, p = period(q, "today")
        return "tool", "get_sales_summary", rng(p), p["label"]
    if product:
        return "tool", "search_products", {"query": product}, ""
    if has(q, "what about", "how about", "tell me about", "stock of", "details of"):
        return "text", "I couldn't find that product in the catalogue. Check the name, or ask \"Show all products\" to see the list."
    return "text", ("I'm not sure I understood that. Full AI conversation is off until an AI key is configured for GROZIA, "
                    "so I answer common questions straight from the shop's records. I can answer questions like these:\n"
                    + "\n".join(f"- {s}" for s in A.suggestions(acc, None, 5)))


def greeting(acc: A.Access) -> str:
    allowed, _ = A.areas_of(acc)
    topics = [A.GREETING_NAME[k] for k in allowed if k in A.GREETING_NAME]
    return ("Hello! I'm GROZIA AI Assistant. I can tell you about your shop's " + ", ".join(topics) + ".\n"
            "For example:\n" + "\n".join(f"- {s}" for s in A.suggestions(acc, None, 3)))


def capabilities(acc: A.Access) -> str:
    allowed, _ = A.areas_of(acc)
    return ("I can answer questions about:\n" + "\n".join(f"- {A.AREA_LABEL[k]}" for k in allowed) +
            "\n\nTry for example:\n" + "\n".join(f"- {s}" for s in A.suggestions(acc, None, 4)))


# ------------------------------------------------------------------ figures -> sentences

def fmt_overview(d: dict, _label: str) -> str:
    out, attention = [f"Business summary for {d['period']['label']}:"], []
    s = d.get("sales")
    if s is not None:
        if s["transactions"]:
            line = f"- Sales: {inr(s['gross_sales'])} from {s['transactions']} bill(s), average bill {inr(s['average_bill'])}"
            out.append(line + (f"; refunds {inr(s['refunds'])}" if s["refunds"] else ""))
        else:
            out.append("- Sales: no bills in this period")
        if "net_profit" in s:
            out.append(f"- Net profit: {inr(s['net_profit'])} (gross profit {inr(s['gross_profit'])}, expenses {inr(s['operating_expenses'])})"
                       + ("" if s["cogs_complete"] else " - some products have no purchase cost, so profit is overstated"))
    st = d.get("stock")
    if st is not None:
        out.append(f"- Stock: {st['out_of_stock']} out of stock, {st['low_stock']} low and {st['stock_not_counted']} never counted, "
                   f"of {st['products_on_sale']} products on sale")
        if st["out_of_stock"] or st["low_stock"]:
            attention.append(f"{st['out_of_stock'] + st['low_stock']} product(s) out of stock or low")
        if st.get("products_needing_reorder"):
            out.append(f"- Reorder: {st['products_needing_reorder']} product(s) have reached their reorder point")
    c = d.get("complaints")
    if c is not None:
        out.append(f"- Complaints: {c['open']} open and {c['replied']} replied (not yet resolved); {c['new_in_period']} new in this period")
        if c["open"]:
            attention.append(f"{c['open']} open complaint(s)")
    a = d.get("alerts")
    if a is not None:
        out.append(f"- Alerts: {a['unresolved']} unresolved ({a['urgent_or_high_unresolved']} urgent or high), {a['unread']} unread")
        if a["urgent_or_high_unresolved"]:
            attention.append(f"{a['urgent_or_high_unresolved']} urgent alert(s)")
    r = d.get("returns")
    if r is not None:
        out.append(f"- Returns ({r['scope']}): {r['waiting_for_decision']} waiting for a decision, "
                   f"{r['approved_refund_not_paid']} approved with the refund not yet paid")
        if r["waiting_for_decision"]:
            attention.append(f"{r['waiting_for_decision']} return request(s) to decide")
    out.append(f"- Notifications: {d['notifications']['unread']} unread")
    out.append("Needs attention: " + ("; ".join(attention) + "." if attention else "nothing urgent right now."))
    if d.get("sections_not_available_to_this_user"):
        out.append("Not included for your access: " + ", ".join(d["sections_not_available_to_this_user"]) + ".")
    return "\n".join(out)


def fmt_sales(d: dict, label: str) -> str:
    if not d["transactions"]:
        return f"There were no sales for {label}."
    out = [f"Sales for {label}: {inr(d['gross_sales'])} from {d['transactions']} bill(s) (average bill {inr(d['average_bill'])}).",
           f"- Cash {inr(d['cash_sales'])}, card {inr(d['card_sales'])}, UPI {inr(d['upi_sales'])}",
           f"- Discounts {inr(d['discounts'])}, refunds {inr(d['refunds'])}; net revenue (excluding GST and refunds) {inr(d['net_revenue'])}"]
    if "net_profit" in d:
        out.append(f"- Net profit {inr(d['net_profit'])} after cost of goods {inr(d['cogs'])} and expenses {inr(d['operating_expenses'])}")
    return "\n".join(out)


def fmt_financial(d: dict, label: str) -> str:
    c, ch = d["current"], d["change_pct"]
    if not c["transactions"] and not c["operating_expenses"]:
        return f"There were no sales or expenses for {label}, so there is no profit figure."
    change = "" if ch.get("net_profit") is None else f" ({ch['net_profit']:+.1f}% vs the period before)"
    out = [f"Profit for {label}:", f"- Net revenue: {inr(c['net_revenue'])}", f"- Cost of goods sold: {inr(c['cogs'])}",
           f"- Gross profit: {inr(c['gross_profit'])}", f"- Operating expenses: {inr(c['operating_expenses'])}",
           f"- Net profit: {inr(c['net_profit'])}{change}"]
    if not c["cogs_complete"]:
        out.append(f"Note: {c['uncosted_lines']} sold line(s) have no purchase cost, so cost of goods is understated and profit overstated.")
    return "\n".join(out)


def fmt_expenses(d: dict, label: str) -> str:
    if not d["entries"]:
        return f"No expenses were recorded for {label}."
    out = [f"Expenses for {label}: {inr(d['total'])} in {d['entries']} entr{'y' if d['entries'] == 1 else 'ies'}."]
    out += [f"- {x['category']}: {inr(x['amount'])}" for x in d["by_category"][:8]]
    return "\n".join(out)


def fmt_products(d: dict, _label: str) -> str:
    if not d["items"]:
        hint = f" Did you mean {', '.join(d['did_you_mean'])}?" if d.get("did_you_mean") else ""
        return "No product matches that." + hint
    lines = [f"- {i['name']} ({i['category']}): stock {i['stock_on_hand']} - {i['stock_status']}, reorder level {i['reorder_level']}, "
             f"price {inr(i['selling_price'])}" for i in d["items"]]
    return f"{d['matching']} product(s) found ({d['catalogue']['products_on_sale']} on sale in total):\n" + "\n".join(lines)


def fmt_reorder(d: dict, _label: str) -> str:
    if not d["items"]:
        return "No product has reached its reorder point."
    return "Products to reorder:\n" + "\n".join(
        f"- {i['name']}: {i['stock']} in the Store, {i.get('godown_stock', 0)} in the Godown"
        + (f", {i['in_transit']} in transit" if i.get("in_transit") else "") + f", reorder point {i['reorder_point']} - " +
        (f"move {i['suggested_quantity']} from the Godown to the Store" if i.get("action") == "transfer_from_godown"
         else f"order {i['suggested_quantity']}" if i["suggested_quantity"] is not None else f"quantity not calculable: {i['reason']}")
        for i in d["items"])


def fmt_stockout(d: dict, _label: str) -> str:
    out = []
    if d["items"]:
        out.append("Likely to run out:\n" + "\n".join(
            f"- {i['name']}: {i['stock']} in the Store" + (f" ({i['godown_stock']} more in the Godown)" if i.get("godown_stock") else "") + ", "
            + (f"about {i['days_until_stockout']} days left" if i["days_until_stockout"] else "out of stock now")
            for i in d["items"]))
    else:
        out.append("No product has a predicted run-out date in that time.")
    if d.get("at_risk_without_prediction"):
        out.append("Already at or below their reorder level, with too little sales history to predict a date:\n" + "\n".join(
            f"- {i['name']}: {i['stock']} in stock, reorder level {i['reorder_level']}" for i in d["at_risk_without_prediction"]))
    return "\n".join(out)


def fmt_forecast(d: dict, _label: str) -> str:
    t = d["totals"]
    head = (f"Expected demand: {t['units_next_7_days']} units in the next 7 days, {t['units_next_30_days']} in 30 days."
            if t["products_forecast"] else "There is not enough sales history yet to forecast demand (7 days per product are needed).")
    return head + "\n" + "\n".join(
        f"- {i['name']}: " + (f"{i['forecast_7_days']} in 7 days ({i['trend']})" if i["forecast_7_days"] is not None else i["note"])
        for i in d["items"])


def fmt_slow(d: dict, _label: str) -> str:
    if not d["items"]:
        return f"No slow-moving or excess stock found ({d['too_new_to_judge']} product(s) are too new to judge)."
    return "Slow-moving or excess stock:\n" + "\n".join(f"- {i['name']}: {i['reason']}" for i in d["items"])


def fmt_health(d: dict, _label: str) -> str:
    h = d["health"]
    return (f"Of {h['total_products']} products on sale: {h['out_of_stock']} out of stock, {h['low_stock']} low, {h['sufficient']} "
            f"sufficient, {h['excess']} excess and {h['not_recorded']} never counted. {h['declining_demand']} show declining demand.")


def fmt_bills(d: dict, label: str) -> str:
    out = [f"{d['matching_bills']} bill(s) for {d['period']['label'] if d.get('period') else label}"
           + (f", totalling {inr(d['total_amount'])}" if "total_amount" in d else "") + "."]
    if d.get("by_payment_method"):
        out.append("- " + ", ".join(f"{k}: {v['bills']} ({inr(v['amount'])})" for k, v in d["by_payment_method"].items()))
    out += [f"- {b['bill_number']} at {b['date_time']}: {inr(b['total'])} ({b['payment_method']})" for b in d["items"]]
    return "\n".join(out)


def fmt_shift(d: dict, _label: str) -> str:
    if d["status"] == "none":
        return "You have not started a shift yet. Open **My Shift** and clock in with the opening cash before billing."
    if d["status"] == "no_open_shift":
        s = d["last_shift"]
        return (f"No shift is open right now. Your last shift ({s['opened_at']} to {s['closed_at']}) had {s['bills']} bill(s): "
                f"cash {inr(s['cash_sales'])}, UPI {inr(s['upi_sales'])}, card {inr(s['card_sales'])}, cash refunds {inr(s['cash_refunds'])}. "
                f"Expected cash {inr(s['expected_cash'])}, counted {inr(s['counted_cash'])} (difference {inr(s['difference'])}).")
    return (f"Your shift is open since {d['opened_at']} with {inr(d['opening_cash'])} opening cash.\n"
            f"- Bills: {d['bills']} ({inr(d['sales'])})" + (f", {d['cancelled_bills']} cancelled" if d["cancelled_bills"] else "") + "\n"
            f"- Cash {inr(d['cash_sales'])} · UPI {inr(d['upi_sales'])} · Card {inr(d['card_sales'])}\n"
            f"- Cash refunds paid: {inr(d['cash_refunds'])}\n"
            f"- Expected cash in the drawer: **{inr(d['expected_cash_in_drawer'])}** (UPI and card are not cash)")


def fmt_customers(d: dict, _label: str) -> str:
    out = [f"{d['customers_registered']} registered customer(s); {d['bought_in_last_30_days']} bought in the last 30 days."]
    out += [f"- {c['name']}: {c['visits']} visit(s), {inr(c['total_spent'])} spent, last purchase {c['last_purchase'] or 'never'}" for c in d["items"]]
    return "\n".join(out)


def fmt_complaints(d: dict, _label: str) -> str:
    c = d["all_complaints_by_status"]
    out = [f"Complaints: {c['open']} open, {c['replied']} replied and {c['resolved']} resolved."]
    out += [f"- #{i['id']} {i['customer']} ({i['category']}): {i['issue']} - {i['status']}" for i in d["items"]]
    return "\n".join(out)


def fmt_returns(d: dict, _label: str) -> str:
    s = d["requests_by_status"]
    out = [f"Return requests ({d['scope']}): {s['pending_approval']} waiting for a decision, {s['awaiting_information']} awaiting "
           f"information, {s['approved']} approved, {s['completed']} refunded, {s['rejected']} rejected."]
    if d.get("refunds"):
        r = d["refunds"]
        out.append(f"Refunds paid {r['period']}: {r['refunds_paid']} ({inr(r['amount_paid'])}).")
    out += [f"- {r['number']} {r['product']} x{r['quantity']}: {r['status']} ({inr(r['refund_amount'])})" for r in d["items"]]
    return "\n".join(out)


def fmt_alerts(d: dict, _label: str) -> str:
    s = d["summary"]
    out = [f"{s['unresolved']} unresolved alert(s) ({s['urgent_or_high_unresolved']} urgent or high), {s['unread']} unread."]
    out += [f"- {a['title']} ({a['priority']}, {a['status']}), raised {a['raised_at']}" for a in d["items"]]
    return "\n".join(out)


def fmt_notifications(d: dict, _label: str) -> str:
    return f"You have {d['unread']} unread notification(s)." + "".join(f"\n- {n['title']}" for n in d["items"])


EXPIRY_HEAD = {"at_risk": "Expired or expiring within 7 days", "expired": "Expired stock remaining", "expiring_today": "Expiring today",
               "expiring_soon": "Expiring within 7 days", "next_7_days": "Expiring in the next 7 days",
               "this_month": "Expiring this month", "valid": "Valid (more than 7 days left)", "no_expiry": "No expiry date recorded",
               "all": "Batches in stock"}


def _batch_line(i: dict) -> str:
    if not i["expires_on"]:
        return f"- {i['product']} batch {i['batch_number']}: {i['remaining_quantity']} unit(s), no expiry date"
    d = i["days_to_expiry"]
    when = f"{abs(d)} day(s) ago" if d < 0 else "today" if d == 0 else f"in {d} day(s)"
    return f"- {i['product']} batch {i['batch_number']}: {i['remaining_quantity']} unit(s), expires {i['expires_on']} ({when})"


def fmt_expiry(d: dict, _label: str) -> str:
    if "summary_all_products" not in d:
        hint = f" Did you mean {', '.join(d['did_you_mean'])}?" if d.get("did_you_mean") else ""
        return "No product matches that name." + hint
    out = []
    for n in d.get("next_expiry_by_product") or []:
        if n["batches_recorded"] == 0:
            out.append(f"{n['product']}: no batches recorded, so no expiry date is known for its {n['stock_on_hand'] or 0} unit(s) on hand.")
        elif n["next_expiry"] is None:
            out.append(f"{n['product']}: its batches in stock have no expiry date recorded.")
        else:
            state = "expired" if n["expiry_status"] == "expired" else "next expiry"
            out.append(f"{n['product']}: {state} {n['next_expiry']}" + (f"; {n['units_expired']} unit(s) already expired" if n["units_expired"] and n["expiry_status"] != "expired" else "")
                       + (f"; {n['units_without_batch']} unit(s) on hand have no batch (expiry unknown)" if n["units_without_batch"] else "") + ".")
    if d["status"] == "no_expiry":
        prods = d.get("products_without_expiry") or []
        out.append("No expiry date recorded:" if prods else "Every product with stock has an expiry date recorded.")
        out += [f"- {x['product']}: {x['units_without_batch'] + x['units_in_batches_without_date']} of {x['stock_on_hand']} unit(s) without an expiry date"
                for x in prods]
    else:
        label = EXPIRY_HEAD[d["status"]] + (f" (to {d['period_end']})" if d.get("period_end") else "")
        out.append(f"{label}: {d['units']} unit(s) in {d['matching']} batch(es)" + (f" of {', '.join(d['products'])}." if d["products"] else "."))
        out += [_batch_line(i) for i in d["items"]]
    s = d["summary_all_products"]
    out.append(f"Shop-wide: {s['expired']['units']} expired, {s['expiring_today']['units']} expire today, {s['expiring_soon']['units']} within 7 days, "
               f"{s['valid']['units']} valid, {s['no_expiry']['units'] + d['units_without_batch']} with no expiry date recorded.")
    return "\n".join(out)


def fmt_users(d: dict, _label: str) -> str:
    return "Staff accounts:\n" + "\n".join(f"- {u['email']}: {u['role']} ({', '.join(u['pages']) or 'no pages'})" for u in d["users"])


def fmt_movements(d: dict, _label: str) -> str:
    out = [f"{d['matching']} stock movement(s) for {d['period']['label']}."]
    out += [f"- {m['at']}: {m['product']} {m['type']} {m['change']:+d} (now {m['stock_after']})" for m in d["items"]]
    return "\n".join(out)


def fmt_product_sales(d: dict, _label: str) -> str:
    if "period" not in d:
        return fmt_products({"items": [], **d}, "")
    p = d["period"]
    return f"Units sold, {p['label']}:\n" + "\n".join(
        f"- {i['name']}: {i['units_sold']} sold, {i['units_returned']} returned, {i['net_units']} net ({inr(i['net_sales'])})" for i in p["items"])


def fmt_top(d: dict, label: str) -> str:
    if not d["items"]:
        return f"No products were sold for {label}."
    return f"Best sellers for {label}:\n" + "\n".join(f"- {i['name']}: {i['units_sold']} units, {inr(i['net_sales'])}" for i in d["items"])


def fmt_cash(d: dict, label: str) -> str:
    return (f"Cash verification for {label}: {d['days_verified']} day(s) verified - {d['matched']} matched, {d['shortage']} short, "
            f"{d['excess']} excess; net difference {inr(d['net_difference'])}. {d['unverified_count']} day(s) with cash sales not verified.")


def fmt_vendors(d: dict, _label: str) -> str:
    head = f"Owed to suppliers in all: **{inr(d['total_outstanding'])}**" + (
        f", of which {inr(d['total_overdue'])} is overdue." if d["total_overdue"] else ".")
    if not d["vendors"]:
        return head + "\nNo supplier matches that question."
    rows = [f"- {v['vendor']}: purchases {inr(v['total_purchases'])}, paid {inr(v['total_paid'])}, outstanding {inr(v['outstanding'])}"
            + (f" ({v['overdue_invoices']} overdue invoice(s), {inr(v['overdue_amount'])})" if v["overdue_invoices"] else "")
            for v in d["vendors"]]
    return head + "\n" + "\n".join(rows)


def fmt_damage(d: dict, _label: str) -> str:
    t = d["totals"]
    head = (f"Damage & Loss (Owner-approved reports): cost {inr(t.get('damage_cost_total'))}, confirmed recovery "
            f"{inr(t.get('confirmed_recovery_total'))}, net loss **{inr(t.get('net_loss_total'))}**.")
    rows = [f"- {r.get('ref')}: {r.get('product')} x {r.get('quantity')} ({r.get('reason_label')}), {r.get('status')}"
            + (f", cost {inr(r['cost_value'])}" if r.get("cost_value") is not None else "") for r in d["reports"]]
    return head + ("\n" + "\n".join(rows) if rows else "\nNo damage reports match.")


def fmt_locations(d: dict, _label: str) -> str:
    out = ["Stock by location:"]
    for loc in ("store", "godown"):
        if loc in d:
            names = [str(i.get("name") or i.get("product") or "") for i in d[loc]["products"][:8]]
            out.append(f"- {loc.title()}: {d[loc]['total_products']} product(s) with units there"
                       + (f" ({', '.join(n for n in names if n)})" if any(names) else ""))
    tr = d.get("recent_transfers") or []
    if tr:
        out.append("Recent transfers: " + ", ".join(f"{x.get('ref')} ({x.get('status')})" for x in tr[:5]))
    return "\n".join(out)


FORMAT = {"get_vendors_and_purchases": fmt_vendors, "get_damage_and_loss": fmt_damage, "get_godown_and_store": fmt_locations,
          "get_business_overview": fmt_overview, "get_sales_summary": fmt_sales, "get_financial_summary": fmt_financial,
          "get_expense_analysis": fmt_expenses, "search_products": fmt_products, "get_reorder_suggestions": fmt_reorder,
          "get_stockout_risks": fmt_stockout, "get_demand_forecast": fmt_forecast, "get_slow_moving": fmt_slow,
          "get_stock_health": fmt_health, "search_bills": fmt_bills, "search_customers": fmt_customers,
          "get_complaints": fmt_complaints, "get_returns": fmt_returns, "get_alerts": fmt_alerts,
          "get_my_notifications": fmt_notifications, "get_expiry_report": fmt_expiry, "get_users_and_roles": fmt_users, "get_stock_movements": fmt_movements,
          "get_product_sales": fmt_product_sales, "get_my_shift": fmt_shift, "get_top_products": fmt_top, "get_cash_verification": fmt_cash}


def answer(db: Session, acc: A.Access, question: str, prior: list[dict]) -> tuple[str, list[dict]]:
    """(answer text, lookups used). Never raises for an unexpected question: it explains what it can answer."""
    from app.services import inventory_answers
    q = " ".join(question.lower().split())
    # Damage & Loss (cost, recovery, approvals) for the roles that see that page; others keep the stock-ledger answer
    damage_q = acc.damage and has(q, "damage", "damaged", "breakage", "write-off", "written off", "write off")
    inv = None if damage_q else inventory_answers.answer(db, acc, question, prior, product_in, remembered_product)
    if inv is not None:  # stock, expiry and batch questions: plain-English answers with small tables
        return inv
    step = plan(db, acc, question, prior)
    if step[0] == "text":
        return step[1] + FOOTER, []
    _, name, args, label = step
    result, tool_label, is_error = A.run_tool(db, acc, name, args)
    used = [{"tool": name, "input": args, "label": tool_label, "error": result.get("error") if is_error else None}]
    if is_error:
        if result.get("error") != "permission_denied":
            ai.log.info("Built-in answer lookup %s failed: %s", name, result.get("error"))  # details for developers only
        text = (result.get("message") if result.get("error") == "permission_denied" else
                "Sorry, I couldn't get that information. Please check the dates or names in your question and try again.")
        return (text if result.get("error") == "permission_denied" else text + FOOTER), used
    return FORMAT[name](result, label) + FOOTER, used


def respond(db: Session, body, user: dict, topic: str) -> StreamingResponse:
    """Answer without AI, as the same Server-Sent Events the AI uses (conversation -> status -> text -> done), and store it."""
    acc = A.access_for(db, user)
    conv_id, prior = ai.start_question(db, body, acc.user_id, topic)

    async def events():
        yield ai.sse("conversation", {"id": conv_id})
        db2 = SessionLocal()
        try:
            def work():
                text, used = answer(db2, acc, body.question, prior)
                msg = models.AIMessage(conversation_id=conv_id, user_id=acc.user_id, role="assistant", content=text,
                                       tools=used or None, status="ok", model=MODEL_TAG)
                db2.add(msg)
                db2.query(models.AIConversation).filter(models.AIConversation.id == conv_id).update({models.AIConversation.updated_at: models.utcnow()})
                db2.commit()
                return text, used, msg.id

            try:
                text, used, message_id = await run_in_threadpool(work)
            except Exception:
                ai.log.exception("Built-in answer failed")
                db2.rollback()
                yield ai.sse("error", {"message": "Something went wrong while preparing the answer. Please try again."})
                return
            for u in used:
                yield ai.sse("status", {"text": u["label"]})
            yield ai.sse("text", {"delta": text})
            yield ai.sse("done", {"message_id": message_id, "status": "ok", "builtin": True,
                                  "data_used": [u["label"] for u in used if not u["error"]]})
        finally:
            db2.close()

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
