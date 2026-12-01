"""A stand-in for the Anthropic Messages API, for tests only.

It speaks the real wire format (JSON responses and the SSE event stream with text and tool_use blocks), so the real
`anthropic` SDK, the tool loop in ai.py and the streaming to the browser are all exercised exactly as in production.
Replies are scripted by the test, or by `ScriptedBrain` - a few keyword rules that pick a read-only tool and then
phrase the figures the tool returned. It is not an AI and is never used outside tests and the local E2E check.
"""
import json
import re
from typing import Callable

import httpx2 as httpx  # the SDK's HTTP library (maintained fork of httpx); SDK-bound objects must come from it

MODEL = "claude-opus-5-5"


def message_json(content: list[dict], stop_reason: str = "end_turn", input_tokens: int = 50, output_tokens: int = 40) -> dict:
    return {"id": "msg_test", "type": "message", "role": "assistant", "model": MODEL, "content": content,
            "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens}}


def sse_stream(content: list[dict], stop_reason: str = "end_turn") -> bytes:
    """The event stream the Messages API sends for `content` (text blocks are split into a few deltas)."""
    out = []

    def ev(name, payload):
        out.append(f"event: {name}\ndata: {json.dumps(payload)}\n\n")

    ev("message_start", {"type": "message_start", "message": {**message_json([], None, output_tokens=1), "stop_reason": None}})
    for i, block in enumerate(content):
        if block["type"] == "text":
            ev("content_block_start", {"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
            words = re.findall(r"\S+\s*", block["text"]) or [block["text"]]
            for k in range(0, len(words), 4):
                ev("content_block_delta", {"type": "content_block_delta", "index": i,
                                           "delta": {"type": "text_delta", "text": "".join(words[k:k + 4])}})
        else:
            ev("content_block_start", {"type": "content_block_start", "index": i,
                                       "content_block": {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}})
            ev("content_block_delta", {"type": "content_block_delta", "index": i,
                                       "delta": {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}})
        ev("content_block_stop", {"type": "content_block_stop", "index": i})
    ev("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                         "usage": {"output_tokens": 40}})
    ev("message_stop", {"type": "message_stop"})
    return "".join(out).encode()


def text(t: str) -> dict:
    return {"type": "text", "text": t}


def tool_use(name: str, inp: dict, id_: str = "toolu_1") -> dict:
    return {"type": "tool_use", "id": id_, "name": name, "input": inp}


def last_tool_results(body: dict) -> list[dict]:
    """The tool_result blocks the server just sent back (parsed), or [] if the last turn is a question."""
    last = body["messages"][-1]
    if last["role"] != "user" or isinstance(last["content"], str):
        return []
    return [{**b, "data": json.loads(b["content"])} for b in last["content"] if b.get("type") == "tool_result"]


def question_of(body: dict) -> str:
    last = body["messages"][-1]
    if isinstance(last["content"], str):
        return last["content"]
    texts = [b["text"] for b in last["content"] if b.get("type") == "text"]
    return texts[-1] if texts else ""


class Recorder:
    """Collects the request bodies the SDK sent, so tests can check what the model was given."""

    def __init__(self):
        self.requests: list[dict] = []


def transport(reply: Callable[[dict, int], httpx.Response], recorder: Recorder | None = None) -> httpx.MockTransport:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.startswith("/v1/models/"):  # the free connection check
            model_id = request.url.path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"type": "model", "id": model_id, "display_name": "Claude (test)",
                                             "created_at": "2026-01-01T00:00:00Z"})
        body = json.loads(request.content)
        if recorder is not None:
            recorder.requests.append({"body": body, "headers": dict(request.headers)})
        calls["n"] += 1
        return reply(body, calls["n"])

    return httpx.MockTransport(handler)


def respond(content: list[dict], stop_reason: str = "end_turn", stream: bool = False) -> httpx.Response:
    if stream:
        return httpx.Response(200, content=sse_stream(content, stop_reason), headers={"content-type": "text/event-stream"})
    return httpx.Response(200, json=message_json(content, stop_reason))


def inr(x: float) -> str:
    """₹ with Indian digit grouping, as the system prompt asks the model to write it."""
    neg, x = x < 0, abs(x)
    whole, frac = f"{x:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    s = ",".join(([head] if head else []) + groups + [tail]) if head or groups else tail
    return f"{'−' if neg else ''}₹{s}.{frac}"


class ScriptedBrain:
    """Keyword rules standing in for the model in the local E2E check (see module docstring)."""

    def __call__(self, body: dict, n: int) -> httpx.Response:
        stream = bool(body.get("stream"))
        if body.get("output_config", {}).get("format"):
            return respond([text(json.dumps(self.analysis(body)))], stream=stream)
        results = last_tool_results(body)
        if results:
            return respond([text(self.phrase(results))], stream=stream)
        q = question_of(body).lower()
        today = re.search(r"Today is \w+, (\d{2}) (\w+) (\d{4})", json.dumps(body["messages"][-1]))
        from datetime import datetime
        t = datetime.strptime(" ".join(today.groups()), "%d %B %Y").date() if today else None
        first = t.replace(day=1).isoformat() if t else None
        tools = {tl["name"] for tl in body.get("tools", [])}
        if "get_business_overview" in tools and t:  # the universal GROZIA AI Assistant
            cal = dict(re.findall(r"([a-z0-9 ]+?) = (\d{4}-\d{2}-\d{2} to \d{4}-\d{2}-\d{2})", json.dumps(body["messages"][-1])))
            return self.assistant(q, t, stream, {k.strip(): v.split(" to ") for k, v in cal.items()}, tools)
        if "get_stockout_risks" in tools:  # the AI Inventory Assistant
            return self.inventory(q, stream)
        if "get_financial_summary" in tools and t:  # AI Financial Insights / Financial chatbot
            cal = dict(re.findall(r"([a-z0-9 ]+?) = (\d{4}-\d{2}-\d{2} to \d{4}-\d{2}-\d{2})", json.dumps(body["messages"][-1])))
            return self.finance(q, t, stream, {k.strip(): v.split(" to ") for k, v in cal.items()})
        if any(w in q for w in ("weather", "poem", "joke", "cricket")):
            return respond([text("I can only help with GROZIA's business data - sales, products, profit and expenses.")], stream=stream)
        if "future" in q and t:
            call = tool_use("get_sales_summary", {"date_from": t.isoformat(), "date_to": "2999-01-01"})
        elif "today" in q and t:
            call = tool_use("get_sales_summary", {"date_from": t.isoformat(), "date_to": t.isoformat()})
        elif "declin" in q:
            call = tool_use("get_product_trends", {"window_days": 30})
        elif ("highest revenue" in q or "best" in q or "top" in q) and t:
            call = tool_use("get_top_products", {"date_from": first, "date_to": t.isoformat(), "sort_by": "revenue", "limit": 3})
        elif "profit" in q and t:
            call = tool_use("get_sales_summary", {"date_from": first, "date_to": t.isoformat()})
        elif "compare" in q or "last month" in q or "recommend" in q:
            call = tool_use("compare_periods", {"period": "month"})
        elif "expense" in q and "get_expense_breakdown" in tools and t:
            call = tool_use("get_expense_breakdown", {"date_from": first, "date_to": t.isoformat()})
        else:
            return respond([text("Could you tell me which period or product you mean?")], stream=stream)
        return respond([call], "tool_use", stream=stream)

    @staticmethod
    def assistant(q: str, t, stream: bool, cal: dict, tools: set) -> httpx.Response:
        """Universal assistant: pick the module's lookup from keywords; refuse what this user's tools do not include."""
        if any(w in q for w in ("weather", "poem", "joke", "cricket")):
            return respond([text("I can help with GROZIA's business information - sales, stock, customers, accounts and more.")], stream=stream)
        if re.fullmatch(r"\s*(hi|hello|hey|good (morning|afternoon|evening))[\s!.]*", q):
            return respond([text("Hello! I'm GROZIA AI Assistant. I can help with your shop's figures - ask me anything about it.")], stream=stream)
        if "what can you do" in q or q.strip() in ("help", "help?"):
            areas = [a for a, tool in (("sales", "get_sales_summary"), ("profit and expenses", "get_financial_summary"),
                                       ("products and stock", "search_products"), ("stock forecasts", "get_stockout_risks"),
                                       ("bills", "search_bills"), ("customers", "search_customers"), ("complaints", "get_complaints"),
                                       ("returns", "get_returns"), ("alerts", "get_alerts"), ("staff accounts", "get_users_and_roles"))
                     if tool in tools]
            return respond([text("I can answer questions about:\n" + "\n".join(f"- {a}" for a in areas))], stream=stream)
        rng = {"date_from": t.isoformat(), "date_to": t.isoformat()}
        for word in ("yesterday", "this week", "last week", "this month", "last month", "this year", "last year"):
            if word in q and word in cal:
                rng = {"date_from": cal[word][0], "date_to": cal[word][1]}
                break
        period = next((p for p in ("yesterday", "this_week", "last_week", "this_month", "last_month") if p.replace("_", " ") in q), "today")
        month = {"date_from": t.replace(day=1).isoformat(), "date_to": t.isoformat()}
        sold = re.search(r"how many (\w+) (?:units )?(?:were|was) sold", q)
        about = re.search(r"what about (\w+)", q)
        if sold or about:
            name = (sold or about).group(1)
            tool, args = (("get_product_sales", {"product": name, **month}) if sold else ("search_products", {"query": name}))
            if tool not in tools:
                return respond([text("You don't have permission to access this information. "
                                     "Please contact your administrator if you need access.")], stream=stream)
            return respond([tool_use(tool, args)], "tool_use", stream=stream)
        rules = [
            (("expir", "best before"), "get_expiry_report", {"status": "at_risk"}),
            (("inventory summary", "stock situation"), "get_stock_health", {}),
            (("stock movements",), "get_stock_movements", rng),
            (("insufficient",), "get_demand_forecast", {"trend": "insufficient"}),
            (("below their reorder",), "search_products", {"stock": "low", "sort_by": "stock_low"}),
            (("summary", "attention", "problem", "how is my", "pending work", "what happened"), "get_business_overview", {"period": period}),
            (("which one", "highest sales", "sold the most"), "get_top_products", {**rng, "sort_by": "units", "limit": 5}),
            (("net profit", "gross profit", "profit", "money did we make"), "get_financial_summary", rng),
            (("expense", "spent", "we spend"), "get_expense_analysis", rng),
            (("cash verification", "cash check"), "get_cash_verification", rng),
            (("run out",), "get_stockout_risks", {"within_days": 7}),
            (("reorder", "replenish"), "get_reorder_suggestions", {}),
            (("slow",), "get_slow_moving", {}),
            (("demand", "forecast"), "get_demand_forecast", {}),
            (("low in stock", "low stock", "how is the stock"), "search_products", {"stock": "low", "sort_by": "stock_low"}),
            (("out of stock",), "search_products", {"stock": "out"}),
            (("inactive products", "products are inactive"), "search_products", {"status": "inactive"}),
            (("highest selling price", "most expensive"), "search_products", {"sort_by": "price_high", "limit": 5}),
            (("how many products",), "search_products", {"limit": 1}),
            (("my bills", "bills did i", "my last"), "search_bills", {**rng, "cashier": "me", "limit": 5}),
            (("bill",), "search_bills", rng),
            (("not purchased", "inactive customers"), "search_customers", {"sort_by": "inactive"}),
            (("frequent",), "search_customers", {"sort_by": "most_visits", "limit": 5}),
            (("top customers",), "search_customers", {"sort_by": "top_spend", "limit": 5}),
            (("customer",), "search_customers", {"limit": 5}),
            (("complaint",), "get_complaints", {"status": "unresolved"}),
            (("refund",), "get_returns", rng),
            (("return",), "get_returns", {"status": "open"}),
            (("alert",), "get_alerts", {"status": "open"}),
            (("notification",), "get_my_notifications", {}),
            (("staff", "users", "roles"), "get_users_and_roles", {}),
            (("sales", "revenue"), "get_sales_summary", rng),
        ]
        for words, tool, args in rules:
            if any(w in q for w in words):
                if tool not in tools:
                    return respond([text("You don't have permission to access this information. "
                                         "Please contact your administrator if you need access.")], stream=stream)
                return respond([tool_use(tool, args)], "tool_use", stream=stream)
        return respond([text("Could you tell me a little more - which area, product or period do you mean?")], stream=stream)

    @staticmethod
    def phrase_assistant(d: dict) -> str | None:
        items = d.get("items")
        if "sections_not_available_to_this_user" in d:
            out = [f"Summary for {d['period']['label']}:"]
            if "sales" in d:
                s = d["sales"]
                out.append(f"- Sales: **{inr(s['gross_sales'])}** from {s['transactions']} bills"
                           + (f", net profit {inr(s['net_profit'])}" if "net_profit" in s else ""))
            if "stock" in d:
                st = d["stock"]
                out.append(f"- Stock: {st['out_of_stock']} out of stock, {st['low_stock']} low, {st['stock_not_counted']} never counted")
            if "complaints" in d:
                out.append(f"- Complaints: {d['complaints']['open']} open, {d['complaints']['replied']} replied")
            if "alerts" in d:
                out.append(f"- Alerts: {d['alerts']['unresolved']} unresolved ({d['alerts']['urgent_or_high_unresolved']} urgent or high)")
            if "returns" in d:
                out.append(f"- Returns: {d['returns']['waiting_for_decision']} waiting for a decision")
            out.append(f"- Notifications: {d['notifications']['unread']} unread")
            return "\n".join(out)
        if "catalogue" in d:
            if not items:
                hint = f" Did you mean {', '.join(d['did_you_mean'])}?" if d.get("did_you_mean") else ""
                return "No product matches that." + hint
            return f"{d['matching']} matching product(s):\n" + "\n".join(
                f"- **{i['name']}** ({i['category']}): {inr(i['selling_price'])}, stock {i['stock_on_hand']} - {i['stock_status']}" for i in items)
        if "matching_bills" in d:
            s = f"{d['matching_bills']} bill(s)" + (f" for {d['period']['label']}" if d.get("period") else "")
            if "total_amount" in d:
                s += f", totalling {inr(d['total_amount'])}"
            lines = "\n".join(f"- {b['bill_number']}: {inr(b['total'])} ({b['payment_method']})" for b in items[:5])
            return s + "." + ("\n" + lines if items else "")
        if "customers_registered" in d:
            lines = "\n".join(f"- **{c['name']}**: {c['visits']} visits, {inr(c['total_spent'])} spent" for c in items)
            return f"{d['customers_registered']} registered customers." + ("\n" + lines if items else " None match.")
        if "all_complaints_by_status" in d:
            c = d["all_complaints_by_status"]
            lines = "\n".join(f"- #{i['id']} {i['customer']} ({i['category']}): {i['issue']} - {i['status']}" for i in items)
            return f"{c['open']} open, {c['replied']} replied and {c['resolved']} resolved complaints." + ("\n" + lines if items else "")
        if "requests_by_status" in d:
            s = f"Return requests ({d['scope']}): {d['requests_by_status']['pending_approval']} waiting for a decision."
            if d.get("refunds"):
                s += f" Refunds paid {d['refunds']['period']}: {d['refunds']['refunds_paid']} ({inr(d['refunds']['amount_paid'])})."
            lines = "\n".join(f"- {r['number']} {r['product']}: {r['status']}" for r in items)
            return s + ("\n" + lines if items else "")
        if "alert_rules" in d:
            s = d["summary"]
            lines = "\n".join(f"- **{a['title']}** ({a['priority']}): raised by the rule "
                              f"{a['why']['rule'] if isinstance(a['why'], dict) else a['why']}" for a in items)
            return f"{s['unresolved']} unresolved alert(s), {s['unread']} unread." + ("\n" + lines if items else "")
        if "urgent_or_high_unread" in d:
            lines = "\n".join(f"- {n['title']}" for n in items)
            return f"You have {d['unread']} unread notification(s)." + ("\n" + lines if items else "")
        if "summary_all_products" in d:
            s = d["summary_all_products"]
            head = (f"Expiry check: {s['expired']['units']} unit(s) expired, {s['expiring_today']['units']} expire today, "
                    f"{s['expiring_soon']['units']} within 7 days; {s['no_expiry']['units'] + d['units_without_batch']} unit(s) have no expiry date recorded.")
            lines = "\n".join(f"- **{i['product']}** batch {i['batch_number']}: {i['remaining_quantity']} unit(s), expires {i['expires_on']}" for i in items)
            return head + ("\n" + lines if items else " No batch is expired or expiring within 7 days.")
        if "by_type" in d and "period" in d:
            lines = "\n".join(f"- {m['at']}: **{m['product']}** {m['type']} {m['change']:+d} (now {m['stock_after']})" for m in items)
            return f"{d['matching']} stock movement(s) for {d['period']['label']}." + ("\n" + lines if items else "")
        if "rule" in d and "period" in d and isinstance(d["period"], dict) and "total_net_units" in d["period"]:
            per = d["period"]
            lines = "\n".join(f"- **{i['name']}**: {i['units_sold']} sold, {i['units_returned']} returned, {i['net_units']} net"
                              for i in per["items"])
            return f"Units sold, {per['label']}:" + ("\n" + lines if lines else " none.")
        if "by_role" in d:
            return "Staff accounts:\n" + "\n".join(f"- {u['email']}: {u['role']}" for u in d["users"])
        return None

    @staticmethod
    def inventory(q: str, stream: bool) -> httpx.Response:
        if any(w in q for w in ("weather", "poem", "joke", "cricket")):
            return respond([text("I can only help with GROZIA's inventory - stock levels, reorders and product demand.")], stream=stream)
        why = re.search(r"why is (.+?) (?:marked|critical|flagged)", q)
        if why:
            call = tool_use("explain_product", {"name": why.group(1).strip()})
        elif "run out" in q:
            call = tool_use("get_stockout_risks", {"within_days": 7})
        elif "reorder" in q:
            call = tool_use("get_reorder_suggestions", {})
        elif "slow" in q or "excess" in q:
            call = tool_use("get_slow_moving", {})
        elif "increasing" in q:
            call = tool_use("get_demand_forecast", {"trend": "increasing"})
        elif "demand" in q or "forecast" in q:
            call = tool_use("get_demand_forecast", {})
        else:
            call = tool_use("get_stock_health", {})
        return respond([call], "tool_use", stream=stream)

    @staticmethod
    def finance(q: str, t, stream: bool, cal: dict | None = None) -> httpx.Response:
        if any(w in q for w in ("weather", "poem", "joke", "cricket")):
            return respond([text("I can only help with GROZIA's financial data - revenue, profit, expenses and cash.")], stream=stream)
        rng = {"date_from": t.replace(day=1).isoformat(), "date_to": t.isoformat()}
        if "today" in q:
            rng = {"date_from": t.isoformat(), "date_to": t.isoformat()}
        for word in ("yesterday", "last week", "this week", "last month", "this year", "last year"):
            if cal and word in q and word in cal:
                rng = {"date_from": cal[word][0], "date_to": cal[word][1]}
                break
        if "highest sales" in q or "which day" in q or "best day" in q:
            call = tool_use("get_daily_sales", rng)
        elif "not selling" in q or "selling well" in q:
            call = tool_use("get_product_profitability", {**rng, "sort_by": "slowest", "limit": 5})
        elif "stock" in q:
            call = tool_use("get_stock_overview", {})
        elif "why" in q or "improve" in q:
            call = tool_use("get_findings", rng)
        elif "trend" in q or "months" in q:
            call = tool_use("get_monthly_trend", {"months": 6})
        elif "low profit margin" in q:
            call = tool_use("get_product_profitability", {**rng, "sort_by": "low_margin", "limit": 5})
        elif "highest revenue" in q:
            call = tool_use("get_product_profitability", {**rng, "sort_by": "revenue", "limit": 5})
        elif "lose money" in q or "loss" in q:
            call = tool_use("get_product_profitability", {**rng, "sort_by": "loss", "limit": 5})
        elif "expense" in q or "spending" in q:
            call = tool_use("get_expense_analysis", rng)
        elif "cash" in q:
            call = tool_use("get_cash_verification", rng)
        elif "category" in q or "payment" in q:
            call = tool_use("get_revenue_analysis", rng)
        else:
            call = tool_use("get_financial_summary", rng)
        return respond([call], "tool_use", stream=stream)

    @staticmethod
    def phrase_finance(d: dict) -> str | None:
        if "current" in d and "previous" in d and "change_pct" in d and "gross_margin" in d["current"]:
            c, p, ch = d["current"], d["previous"], d["change_pct"]["net_profit"]
            change = "no earlier figure to compare" if ch is None else f"{ch:+.1f}% vs {p['label']}"
            return (f"For {d['label']}: net profit **{inr(c['net_profit'])}** ({change}) on net revenue {inr(c['net_revenue'])}; "
                    f"gross sales {inr(c['gross_sales'])} from {c['transactions']} bills, expenses {inr(c['operating_expenses'])}.")
        if "months" in d:
            return "Monthly net profit:\n" + "\n".join(f"- {m['month']}: {inr(m['net_profit'])}" for m in d["months"])
        if "best_day" in d and "by_day" in d:
            if not d["best_day"]:
                return f"There were no sales in {d['label']}."
            b = d["best_day"]
            return (f"For {d['label']}: gross sales {inr(d['total_gross_sales'])}. Best day: {b['weekday']} {b['date']} with "
                    f"{inr(b['gross_sales'])}; {d['days_without_sales']} day(s) without sales.")
        if "health" in d and "at_risk" in d:
            h = d["health"]
            return f"Stock: {h['low_stock']} low, {h['out_of_stock']} out, {h['not_recorded']} never counted."
        if "signals" in d and "period" in d:
            if not d["signals"]:
                return f"Nothing stands out for {d['period']['label']}."
            return f"What the figures show for {d['period']['label']} (vs {d['period']['compared_with']}):\n" + "\n".join(
                f"- **{sg['title']}**" for sg in d["signals"][:6])
        if "products_ranked" in d:
            if not d["items"]:
                return "No product matches that in this period."
            if d["sort_by"] == "slowest":
                return "Selling slowest:\n" + "\n".join(f"- **{i['name']}**: {i['units_sold']} sold" for i in d["items"])
            if d["sort_by"] == "revenue":
                return "Highest revenue:\n" + "\n".join(f"- **{i['name']}**: {inr(i['net_sales'])}" for i in d["items"])
            if d["sort_by"] == "low_margin":
                return "Low profit margin:\n" + "\n".join(f"- **{i['name']}**: {i['margin_pct']}% on {inr(i['net_sales'])}" for i in d["items"])
            return "Least profitable products:\n" + "\n".join(f"- **{i['name']}**: {inr(i['gross_profit'])}" for i in d["items"])
        if "expense_ratio" in d and "by_category" in d:
            top = d["largest"]
            chg = "no earlier figure" if d["change_pct"] is None else f"{d['change_pct']:+.1f}%"
            return f"Expenses: {inr(d['total'])} ({chg})" + (f"; largest is {top['category']} at {inr(top['amount'])}." if top else ".")
        if "days_verified" in d:
            return (f"{d['days_verified']} day(s) verified: {d['shortage']} short, net difference {inr(d['net_difference'])}; "
                    f"{d['unverified_count']} cash day(s) not verified.")
        if "payment_mix" in d:
            return "Payment mix: " + ", ".join(f"{m['method']} {inr(m['amount'])}" for m in d["payment_mix"]) + "."
        return None

    @staticmethod
    def finance_analysis(f: dict) -> dict:
        ov = f["overview"]
        c, ch = ov["current"], ov["change_pct"]
        recs = []
        for sg in f["signals"]:
            ev = sg["evidence"]
            if sg["kind"] == "low_margin_product" and len(recs) < 3:
                recs.append({"title": f"Review the price or cost of {ev['product']}", "priority": sg["severity"], "signal_ids": [sg["id"]],
                             "explanation": f"It earns {ev['margin_pct']}% margin on {inr(ev['net_sales'])} of sales."})
            elif sg["kind"] == "missing_costs":
                recs.append({"title": "Record missing purchase costs", "priority": "medium", "signal_ids": [sg["id"]],
                             "explanation": "Without them cost of goods sold is understated and profit overstated."})
            elif sg["kind"] in ("expense_increase", "unusual_expense") and len(recs) < 5:
                recs.append({"title": f"Review {ev['category']} spending", "priority": "medium", "signal_ids": [sg["id"]],
                             "explanation": f"{inr(ev['amount'])} this period."})
        growth = "" if ch["gross_sales"] is None else f" ({ch['gross_sales']:+.1f}%)"
        return {"headline": f"{ov['label']}: net profit {inr(c['net_profit'])} on net revenue {inr(c['net_revenue'])}.",
                "revenue_insights": [f"Gross sales {inr(c['gross_sales'])} from {c['transactions']} bills{growth}."],
                "profit_insights": [f"Gross margin {c['gross_margin']}%." if c["gross_margin"] is not None else "No revenue, so no margin."],
                "expense_insights": [f"Expenses {inr(c['operating_expenses'])}."], "risks": [], "recommendations": recs,
                "data_gaps": f["data_notes"]}

    @staticmethod
    def phrase_inventory(d: dict) -> str | None:
        items = d.get("items")
        if "health" in d:
            h = d["health"]
            return (f"Of {h['total_products']} products on sale: {h['low_stock']} low, {h['out_of_stock']} out of stock, "
                    f"{h['excess']} excess and {h['not_recorded']} not counted.")
        if items is not None and "risk_rule" in d:
            if not items:
                undated = d.get("at_risk_without_prediction") or []
                return "No counted product has a predicted run-out date within that time." + ("" if not undated else
                    " These are already at or below their reorder level, but there is too little sales history to predict a date:\n"
                    + "\n".join(f"- **{i['name']}**: {i['stock']} on hand, reorder level {i['reorder_level']}" for i in undated))
            return "Likely to run out:\n" + "\n".join(
                f"- **{i['name']}**: {i['stock']} on hand, " + (f"about {i['days_until_stockout']} days left ({i['stockout_date']})"
                                                               if i["days_until_stockout"] else "out of stock now") for i in items)
        if items is not None and "method" in d and "order_quantity" in d["method"]:
            if not items:
                return "Nothing needs reordering right now."
            return "Reorder today:\n" + "\n".join(
                f"- **{i['name']}**: " + (f"order {i['suggested_quantity']} ({i['reason']})" if i["suggested_quantity"] is not None
                                          else f"quantity not calculable - {i['reason']}") for i in items)
        if items is not None and "too_new_to_judge" in d:
            if not items:
                return f"No slow-moving stock found ({d['too_new_to_judge']} products are too new to judge)."
            return "Slow-moving or excess:\n" + "\n".join(f"- **{i['name']}**: {i['reason']}" for i in items)
        if items is not None and "totals" in d:
            t = d["totals"]
            if not t["products_forecast"]:
                return "There is not enough sales history yet to forecast demand:\n" + "\n".join(
                    f"- **{i['name']}**: {i.get('note') or 'not enough history'}" for i in items)
            lines = [f"- **{i['name']}**: {i['forecast_7_days']} units in 7 days ({i['trend']})" for i in items if i["forecast_7_days"] is not None]
            return f"Expected demand: {t['units_next_7_days']} units in the next 7 days.\n" + "\n".join(lines)
        if "matches" in d and "query" in d and d["matches"] and "stock_status" in d["matches"][0]:
            m = d["matches"][0]
            so = m.get("stock_out") or {}
            return f"**{m['name']}** is {so.get('risk') or m['stock_status']}: {so.get('reason', 'no stock-out prediction')}."
        return None

    @staticmethod
    def phrase(results: list[dict]) -> str:
        r = results[0]
        d = r["data"]
        if r.get("is_error"):
            return d.get("message") or f"I couldn't look that up: {d.get('error')}."
        inv = ScriptedBrain.phrase_assistant(d) or ScriptedBrain.phrase_inventory(d) or ScriptedBrain.phrase_finance(d)
        if inv:
            return inv
        if "items" in d and "sort_by" in d:
            if not d["items"]:
                return "No products were sold in that period."
            lines = [f"- **{p['name']}**: {inr(p['net_sales'])} from {p['units_sold']} units" for p in d["items"]]
            return f"Top products by revenue, {d['date_from']} to {d['date_to']}:\n" + "\n".join(lines)
        if "declining" in d:
            if not d["declining"]:
                return f"No product is declining over the last {d['window_days']} days ({d['current']} vs {d['previous']})."
            return "Declining products:\n" + "\n".join(f"- **{p['name']}**: {p['units_now']} units now vs {p['units_before']} before"
                                                         for p in d["declining"])
        if "current" in d and "change_pct" in d:
            c, p, ch = d["current"], d["previous"], d["change_pct"]["gross_sales"]
            trend = "no sales to compare against" if ch is None else f"{ch:+.1f}%"
            return (f"{d['label']} ({c['label']}): gross sales {inr(c['gross_sales'])} from {c['transactions']} bills, "
                    f"vs {inr(p['gross_sales'])} in {p['label']} ({trend}).")
        if "by_category" in d:
            return f"Expenses {d['date_from']} to {d['date_to']}: {inr(d['total'])} across {d['entries']} entries."
        if "gross_sales" in d:
            s = f"Gross sales {d['date_from']} to {d['date_to']}: **{inr(d['gross_sales'])}** from {d['transactions']} bills."
            if "net_profit" in d:
                s += f" Net profit {inr(d['net_profit'])} (gross profit {inr(d['gross_profit'])}, expenses {inr(d['operating_expenses'])})."
            elif d.get("note"):
                s += " Profit figures are available to the Owner and the Accountant."
            return s
        return "Here is what I found: " + json.dumps(d)[:300]

    @staticmethod
    def analysis(body: dict) -> dict:
        figures = json.loads(question_of(body).split("\n", 1)[1])
        if "overview" in figures:
            return ScriptedBrain.finance_analysis(figures)
        cmp = figures["comparison"]
        cur, prev, ch = cmp["current"], cmp["previous"], cmp["change_pct"]
        trend = "with no sales in the previous period to compare against" if ch["gross_sales"] is None else f"{ch['gross_sales']:+.1f}% vs {prev['label']}"
        top = figures["products"]["top_revenue"]
        declining = figures["products"]["trends"]["declining"]
        rising = figures["products"]["trends"]["rising"]
        out = {
            "headline": f"{cmp['label']}: gross sales {inr(cur['gross_sales'])} from {cur['transactions']} bills, {trend}.",
            "sales_insights": [f"Average bill {inr(cur['average_bill'] or 0)} over {cur['transactions']} bills."],
            "profit_insights": [], "product_insights": [], "recommendations": [], "data_gaps": figures["data_notes"],
        }
        if figures["scope"]["profit"]:
            out["profit_insights"].append(f"Net profit {inr(cur['net_profit'])} on net revenue {inr(cur['net_revenue'])}.")
        if top:
            out["product_insights"].append(f"{top[0]['name']} earned the most: {inr(top[0]['net_sales'])} from {top[0]['units_sold']} units.")
            out["recommendations"].append({"title": f"Keep {top[0]['name']} well stocked", "priority": "high",
                                           "detail": f"It is the top seller by revenue ({inr(top[0]['net_sales'])})."})
        for p in declining[:2]:
            out["product_insights"].append(f"{p['name']} is declining: {p['units_now']} units vs {p['units_before']} before.")
            out["recommendations"].append({"title": f"Review {p['name']}", "priority": "medium",
                                           "detail": f"Sales fell from {p['units_before']} to {p['units_now']} units."})
        for p in rising[:1]:
            out["recommendations"].append({"title": f"Watch demand for {p['name']}", "priority": "medium",
                                           "detail": f"Units rose from {p['units_before']} to {p['units_now']}; check it is well stocked."})
        return out
