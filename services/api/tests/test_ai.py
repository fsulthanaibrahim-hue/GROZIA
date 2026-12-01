"""AI Business Insights: exact figures from the database, access rules, and the Claude integration (through the real
SDK against a stand-in transport - see tests/fake_claude.py)."""
import json
import uuid
from datetime import timedelta

import anthropic
import httpx2 as httpx  # the SDK's HTTP library (maintained fork of httpx); SDK-bound objects must come from it
import pytest

from app.services import ai
from app.services import finance
from app.services import insights_data as data
from app import models
from tests import fake_claude as fc

TODAY = finance.today_ist()


def at(day, hour=11):
    return finance.day_start(day) + timedelta(hours=hour)


@pytest.fixture
def shop(db, login):
    """Today: cash bill 2 Milk + 1 Rice, bill discount 10 (paid 664.00). Yesterday: UPI bill 1 Milk (62.50).
    10 days ago: 1 Bread. 40 days ago: 5 Bread (so Bread is declining). Soap never sold."""
    milk = models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5, cost_price=50)
    rice = models.Product(name="Rice 5kg", category="Grocery", price=549, gst_rate=18, cost_price=480)
    bread = models.Product(name="Bread", category="Bakery", price=45)
    soap = models.Product(name="Soap", category="Household", price=40, cost_price=30)
    db.add_all([milk, rice, bread, soap])
    db.commit()
    cashier = login("cashier")

    def bill(items, when, method="cash", **extra):
        r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "items": items,
                                                       "payment_method": method, "amount_tendered": 2000 if method == "cash" else None, **extra})
        assert r.status_code == 200, r.text
        b = db.get(models.Bill, r.json()["bill"]["id"])
        b.created_at = when
        db.commit()
        return r.json()["bill"]

    a = bill([{"product_id": milk.id, "quantity": 2}, {"product_id": rice.id, "quantity": 1}], at(TODAY), bill_discount=10)
    bill([{"product_id": milk.id, "quantity": 1}], at(TODAY - timedelta(days=1), 19), method="upi")
    bill([{"product_id": bread.id, "quantity": 1}], at(TODAY - timedelta(days=10)))
    bill([{"product_id": bread.id, "quantity": 5}], at(TODAY - timedelta(days=40)))
    return {"cashier": cashier, "bill_a": a, "ids": {"milk": milk.id, "rice": rice.id, "bread": bread.id, "soap": soap.id}}


# ------------------------------------------------------------------ figures (no AI involved)

def test_summary_and_comparison_follow_the_accounting_rules(shop, db):
    s = data.summary(db, TODAY, TODAY, True)
    assert (s["gross_sales"], s["transactions"], s["discounts"], s["average_bill"]) == (664.0, 1, 10.0, 664.0)
    assert s["cogs"] == 580.0 and s["cogs_complete"] is True  # 2 x 50 + 480
    c = data.compare(db, "today", True, TODAY)
    assert (c["current"]["gross_sales"], c["previous"]["gross_sales"], c["change_pct"]["gross_sales"]) == (664.0, 62.5, 962.4)
    no_profit = data.summary(db, TODAY, TODAY, False)
    assert "net_profit" not in no_profit and "cogs" not in no_profit and no_profit["gross_sales"] == 664.0


def test_product_figures_share_the_bill_discount_and_keep_costs_honest(shop, db):
    perf = {p["name"]: p for p in data.product_performance(db, TODAY, TODAY, True, "revenue", 10)["items"]}
    milk, rice = perf["Milk 1L"], perf["Rice 5kg"]
    assert (milk["units_sold"], milk["net_sales"], rice["net_sales"]) == (2, 123.15, 540.85)  # 10 off shared 1.85 / 8.15
    assert milk["cost"] == 100.0 and milk["gross_profit"] == round(milk["revenue_ex_gst"] - 100.0, 2)
    month = {p["name"]: p for p in data.product_performance(db, TODAY - timedelta(days=29), TODAY, True, "units", 10)["items"]}
    assert month["Bread"]["cost"] is None and month["Bread"]["gross_profit"] is None  # no purchase cost: unknown, not zero
    by_profit = data.product_performance(db, TODAY - timedelta(days=29), TODAY, True, "profit", 10)["items"]
    # Rice sells at 549 incl. 18% GST = 458.35 before GST, below its 480 cost: shown as the loss it is, ranked last
    assert [p["name"] for p in by_profit] == ["Milk 1L", "Rice 5kg"] and by_profit[1]["gross_profit"] < 0 < by_profit[0]["gross_profit"]


def test_trends_slow_movers_patterns_and_lookup(shop, db):
    t = data.product_trends(db, 30, TODAY)
    assert [p["name"] for p in t["declining"]] == ["Bread"] and t["declining"][0]["units_before"] == 5
    assert [p["name"] for p in t["rising"]] == ["Milk 1L"]  # 0 -> 3 units
    assert [p["name"] for p in t["slow_movers"]] == ["Soap", "Bread", "Rice 5kg"]  # 0, 1, 1 units in the last 30 days
    p = data.sales_patterns(db, TODAY - timedelta(days=29), TODAY)
    assert p["best_day"] == {"date": TODAY.isoformat(), "gross_sales": 664.0, "transactions": 1}
    assert p["peak_hour"]["hour"] == "11:00–12:00"
    found = data.find_products(db, "milk", True, TODAY)["matches"][0]
    assert (found["last_30_days"]["units_sold"], found["purchase_cost"]) == (3, 50.0)
    assert data.find_products(db, "nothing like this", True)["matches"] == []
    assert any("no recorded stock count" in n for n in data.data_notes(db, True))


def test_paid_refunds_reduce_product_sales(shop, db, login):
    cashier, manager = shop["cashier"], login("manager")
    line = next(l for l in cashier.get(f"/api/returns/bills/{shop['bill_a']['id']}").json()["lines"] if l["name"] == "Milk 1L")
    rr = cashier.post("/api/returns", json={"bill_id": shop["bill_a"]["id"], "bill_item_id": line["bill_item_id"], "quantity": 1,
                                            "reason": "damaged", "item_condition": "damaged", "client_request_id": str(uuid.uuid4())}).json()
    manager.post(f"/api/returns/{rr['id']}/approve", json={})
    cashier.post(f"/api/returns/{rr['id']}/complete", json={"refund_method": "cash"})
    milk = next(p for p in data.product_performance(db, TODAY, TODAY, True)["items"] if p["name"] == "Milk 1L")
    assert (milk["units_returned"], milk["net_sales"]) == (1, round(123.15 - rr["refund_amount"], 2))


def test_empty_shop_has_figures_but_nothing_invented(db, login):
    owner = login("owner")
    snap = owner.get("/api/ai/insights", params={"period": "month"}).json()["figures"]
    assert snap["comparison"]["current"]["gross_sales"] == 0.0 and snap["comparison"]["change_pct"]["gross_sales"] is None
    assert snap["products"]["top_revenue"] == [] and snap["patterns"]["best_day"] is None


def test_date_ranges_are_validated(db):
    with pytest.raises(Exception):
        data.summary(db, TODAY, TODAY + timedelta(days=1), True)
    with pytest.raises(Exception):
        data.summary(db, TODAY - timedelta(days=400), TODAY, True)


# ------------------------------------------------------------------ access

def test_who_can_use_ai_insights(shop, login):
    assert shop["cashier"].get("/api/ai/insights").status_code == 403
    assert shop["cashier"].post("/api/ai/ask", json={"question": "Sales today?"}).status_code == 403
    manager, acc, owner = login("manager"), login("accountant"), login("owner")
    m = manager.get("/api/ai/insights", params={"period": "today"}).json()["figures"]
    assert m["scope"]["profit"] is False and "net_profit" not in m["comparison"]["current"] and m["products"]["top_profit"] == []
    assert all("revenue_ex_gst" not in p for p in m["products"]["top_revenue"])
    for who in (acc, owner):
        f = who.get("/api/ai/insights", params={"period": "today"}).json()["figures"]
        assert f["scope"]["profit"] is True and f["comparison"]["current"]["gross_sales"] == 664.0
    assert acc.get("/api/ai/status").json()["profit_access"] is True and manager.get("/api/ai/status").json()["profit_access"] is False


# ------------------------------------------------------------------ the AI provider (stand-in transport)

@pytest.fixture
def claude(monkeypatch):
    """Install a stand-in Anthropic API; returns (set_reply, recorder)."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-TEST-ONLY-not-a-real-key-0000000000000000000000")
    rec = fc.Recorder()
    holder = {"reply": None}

    def install(reply):
        holder["reply"] = reply
        monkeypatch.setattr(ai, "_client", anthropic.AsyncAnthropic(
            api_key="sk-ant-api03-TEST-ONLY-not-a-real-key-0000000000000000000000", base_url="https://claude.test", max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=fc.transport(reply, rec))))
    return install, rec


def events(resp) -> list[tuple[str, dict]]:
    out = []
    for chunk in resp.text.strip().split("\n\n"):
        name = next(l[7:] for l in chunk.splitlines() if l.startswith("event: "))
        payload = json.loads(next(l[6:] for l in chunk.splitlines() if l.startswith("data: ")))
        out.append((name, payload))
    return out


def answer_of(evts) -> str:
    text = ""
    for name, p in evts:
        if name == "reset":
            text = ""
        elif name == "text":
            text += p["delta"]
    return text


def test_without_a_key_figures_work_and_ai_says_how_to_turn_it_on(shop, login, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    owner = login("owner")
    r = owner.get("/api/ai/insights").json()
    assert r["ai"]["configured"] is False and r["analysis"] is None and r["figures"]["comparison"]["current"]["gross_sales"] >= 664.0
    g = owner.post("/api/ai/insights/generate", json={"period": "week"})
    assert g.status_code == 503 and g.json()["detail"] == "AI is temporarily unavailable. The figures shown come from your store records."  # setup details: Settings only
    # without a key the chat still answers common questions from GROZIA's own lookups, labelled as AI-off answers
    r = owner.post("/api/ai/ask", json={"question": "What were today's sales?"})
    assert r.status_code == 200 and '"builtin": true' in r.text and "ANTHROPIC" not in r.text
    assert owner.get("/api/health").json()["agent_enabled"] is False


def test_analysis_is_written_from_real_figures_stored_and_reused(shop, login, claude, db):
    install, rec = claude
    install(fc.ScriptedBrain())
    owner = login("owner")
    r = owner.post("/api/ai/insights/generate", json={"period": "today"})
    assert r.status_code == 200, r.text
    a = r.json()["analysis"]
    assert a["up_to_date"] is True and r.json()["reused"] is False
    assert a["content"]["headline"] == "Today: gross sales ₹664.00 from 1 bills, +962.4% vs " + data.label_range(TODAY - timedelta(days=1), TODAY - timedelta(days=1)) + "."
    assert any("Rice 5kg" in s for s in a["content"]["product_insights"])
    body, headers = rec.requests[0]["body"], rec.requests[0]["headers"]
    assert body["model"] == "claude-opus-5-5" and body["output_config"]["format"]["type"] == "json_schema"
    assert body["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in headers["anthropic-beta"]
    sent = json.loads(body["messages"][0]["content"].split("\n", 1)[1])
    assert sent["comparison"]["current"]["gross_sales"] == 664.0  # the model is given the database figures
    # same figures -> stored analysis reused, no second AI call
    again = owner.post("/api/ai/insights/generate", json={"period": "today"}).json()
    assert again["reused"] is True and again["analysis"]["id"] == a["id"] and len(rec.requests) == 1
    assert owner.get("/api/ai/insights", params={"period": "today"}).json()["analysis"]["up_to_date"] is True
    # new sale -> the stored analysis is marked out of date, and regenerating calls the AI again
    shop["cashier"].post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "upi",
                                                        "items": [{"product_id": shop["ids"]["soap"], "quantity": 1}]})
    assert owner.get("/api/ai/insights", params={"period": "today"}).json()["analysis"]["up_to_date"] is False
    assert owner.post("/api/ai/insights/generate", json={"period": "today"}).json()["reused"] is False and len(rec.requests) == 2
    assert db.query(models.AIInsightReport).count() == 2


def test_manager_analysis_never_includes_profit(shop, login, claude):
    install, rec = claude
    install(lambda body, n: fc.respond([fc.text(json.dumps({"headline": "h", "sales_insights": [], "profit_insights": ["Profit was X"],
                                                             "product_insights": [], "recommendations": [], "data_gaps": []}))]))
    r = login("manager").post("/api/ai/insights/generate", json={"period": "week"}).json()
    assert r["analysis"]["content"]["profit_insights"] == []  # dropped even if the model wrote some
    sent = json.loads(rec.requests[0]["body"]["messages"][0]["content"].split("\n", 1)[1])
    assert "net_profit" not in sent["comparison"]["current"]


@pytest.mark.parametrize("reply, status, text", [
    (lambda b, n: fc.respond([fc.text("not json")]), 502, "could not read"),
    (lambda b, n: fc.respond([fc.text("{}")], "refusal"), 502, "declined"),
    (lambda b, n: httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "bad key"}}), 503, "could not sign in"),
    (lambda b, n: httpx.Response(429, json={"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}), 429, "busy"),
    (lambda b, n: httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "overloaded"}}), 502, "temporary problem"),
])
def test_analysis_provider_failures_are_explained(shop, login, claude, db, reply, status, text):
    install, _ = claude
    install(reply)
    r = login("owner").post("/api/ai/insights/generate", json={"period": "today"})
    assert r.status_code == status and text in r.json()["detail"]
    assert db.query(models.AIInsightReport).count() == 0


def test_ask_answers_from_a_data_lookup_and_keeps_the_conversation(shop, login, claude, db):
    install, rec = claude
    install(fc.ScriptedBrain())
    owner = login("owner")
    r = owner.post("/api/ai/ask", json={"question": "What were today's total sales?"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evts = events(r)
    names = [n for n, _ in evts]
    assert names[0] == "conversation" and "status" in names and names[-1] == "done"
    assert answer_of(evts) == f"Gross sales {TODAY} to {TODAY}: **₹664.00** from 1 bills. Net profit " + \
        fc.inr(data.summary(db, TODAY, TODAY, True)["net_profit"]) + " (gross profit " + fc.inr(data.summary(db, TODAY, TODAY, True)["gross_profit"]) + ", expenses ₹0.00)."
    status = next(p for n, p in evts if n == "status")
    assert status["text"] == f"Checking sales for {data.label_range(TODAY, TODAY)}"
    conv_id = evts[0][1]["id"]
    # the tool result the model received is the database figure
    tool_result = rec.requests[1]["body"]["messages"][-1]["content"][0]
    assert json.loads(tool_result["content"])["gross_sales"] == 664.0 and tool_result["is_error"] is False
    tools_offered = {t["name"] for t in rec.requests[0]["body"]["tools"]}
    assert "get_expense_breakdown" in tools_offered and all(t["eager_input_streaming"] for t in rec.requests[0]["body"]["tools"])
    # follow-up in the same conversation carries the earlier question and answer
    owner.post("/api/ai/ask", json={"question": "Which product generated the highest revenue this month?", "conversation_id": conv_id})
    third = rec.requests[2]["body"]["messages"]
    assert third[0]["content"] == "What were today's total sales?" and third[1]["role"] == "assistant"
    saved = owner.get(f"/api/ai/conversations/{conv_id}").json()["messages"]
    assert [m["role"] for m in saved] == ["user", "assistant", "user", "assistant"]
    assert saved[1]["data_used"] == [status["text"]] and "Rice 5kg" in saved[3]["content"]
    assert owner.get("/api/ai/conversations").json()[0]["id"] == conv_id


def test_manager_questions_use_sales_only_tools(shop, login, claude):
    install, rec = claude
    install(fc.ScriptedBrain())
    manager = login("manager")
    evts = events(manager.post("/api/ai/ask", json={"question": "What is the current profit this month?"}))
    assert "available to the Owner and the Accountant" in answer_of(evts)
    assert "get_expense_breakdown" not in {t["name"] for t in rec.requests[0]["body"]["tools"]}
    sent = json.loads(rec.requests[1]["body"]["messages"][-1]["content"][0]["content"])
    assert "net_profit" not in sent and sent["gross_sales"] >= 664.0
    # even if the model asks for profit-only data, the server refuses it
    result, _, is_error = ai.run_tool(None, ai.Scope(1, "m", "Store Manager", False), "get_expense_breakdown",
                                      {"date_from": str(TODAY), "date_to": str(TODAY)})
    assert is_error and "Unknown tool" in result["error"]


def test_bad_tool_inputs_come_back_as_errors_the_model_can_explain(shop, login, claude):
    install, rec = claude
    install(fc.ScriptedBrain())
    evts = events(login("owner").post("/api/ai/ask", json={"question": "Sales from today into the future?"}))
    result = rec.requests[1]["body"]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "future" in json.loads(result["content"])["error"]
    assert answer_of(evts).startswith("I couldn't look that up: The end date cannot be in the future")
    r, _, err = ai.run_tool(None, ai.Scope(1, "o", "Owner", True), "get_top_products", {"date_from": "x", "sort_by": "units"})
    assert err and r["error"] == "Invalid input"
    r, _, err = ai.run_tool(None, ai.Scope(1, "o", "Owner", True), "drop_table", {})
    assert err


def test_off_topic_and_refused_questions(shop, login, claude, db):
    install, _ = claude
    install(fc.ScriptedBrain())
    owner = login("owner")
    evts = events(owner.post("/api/ai/ask", json={"question": "Write me a poem about the weather"}))
    assert "only help with GROZIA's business data" in answer_of(evts) and not any(n == "status" for n, _ in evts)
    install(lambda b, n: fc.respond([fc.text("Partial")], "refusal", stream=True))
    evts = events(owner.post("/api/ai/ask", json={"question": "Something the model declines"}))
    assert answer_of(evts).startswith("I can't help with that request") and evts[-1][1]["status"] == "refused"
    assert db.query(models.AIMessage).filter_by(status="refused").count() == 1


def test_provider_failure_during_a_question(shop, login, claude, db):
    install, _ = claude
    install(lambda b, n: httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "bad"}}))
    evts = events(login("owner").post("/api/ai/ask", json={"question": "What were today's total sales?"}))
    assert evts[-1][0] == "error" and "could not sign in" in evts[-1][1]["message"] and ".env" not in evts[-1][1]["message"]
    assert db.query(models.AIMessage).filter_by(role="assistant", status="error").count() == 1


def test_conversations_are_private_and_questions_are_limited(shop, login, claude, db):
    install, _ = claude
    install(fc.ScriptedBrain())
    owner, acc = login("owner"), login("accountant")
    conv = events(owner.post("/api/ai/ask", json={"question": "What were today's total sales?"}))[0][1]["id"]
    assert acc.get(f"/api/ai/conversations/{conv}").status_code == 404
    assert acc.post("/api/ai/ask", json={"question": "Continue", "conversation_id": conv}).status_code == 404
    assert acc.post("/api/ai/ask", json={"question": " "}).status_code == 422
    assert acc.post("/api/ai/ask", json={"question": "x" * 501}).status_code == 422
    uid = db.query(models.User.id).filter_by(email="accountant@test.local").scalar()
    c = models.AIConversation(user_id=uid, title="t")
    db.add(c)
    db.flush()
    db.add_all([models.AIMessage(conversation_id=c.id, user_id=uid, role="user", content="q") for _ in range(ai.QUESTIONS_PER_HOUR)])
    db.commit()
    r = acc.post("/api/ai/ask", json={"question": "One more?"})
    assert r.status_code == 429 and "last hour" in r.json()["detail"]


# ------------------------------------------------------------------ review fixes (regression tests)

def test_an_analysis_for_other_dates_is_not_shown(shop, login, db):
    """'Today' must never show the analysis written for an earlier 'Today'."""
    owner = login("owner")
    uid = db.query(models.User.id).filter_by(email="owner@test.local").scalar()
    y = TODAY - timedelta(days=1)
    db.add(models.AIInsightReport(period="today", date_from=y, date_to=y, include_profit=True, data_fingerprint="x" * 64,
                                  content={"headline": "yesterday"}, model="m", created_by=uid))
    db.commit()
    assert owner.get("/api/ai/insights", params={"period": "today"}).json()["analysis"] is None


def test_long_analyses_are_trimmed_not_rejected(shop, login, claude, db):
    install, _ = claude
    many = [f"Point {i}" for i in range(12)]
    install(lambda b, n: fc.respond([fc.text(json.dumps({"headline": "h", "sales_insights": many, "profit_insights": [],
                                                         "product_insights": many, "recommendations": [], "data_gaps": []}))]))
    r = login("owner").post("/api/ai/insights/generate", json={"period": "today"})
    assert r.status_code == 200 and r.json()["analysis"]["content"]["sales_insights"] == many[:8]


def test_text_from_separate_turns_stays_separate(shop, login, claude, db):
    install, _ = claude

    def reply(body, n):
        if n == 1:
            return fc.respond([fc.text("Let me check today's sales."),
                               fc.tool_use("get_sales_summary", {"date_from": str(TODAY), "date_to": str(TODAY)})], "tool_use", stream=True)
        return fc.respond([fc.text("Gross sales were ₹664.00.")], stream=True)
    install(reply)
    evts = events(login("owner").post("/api/ai/ask", json={"question": "Sales today?"}))
    assert answer_of(evts) == "Let me check today's sales.\n\nGross sales were ₹664.00."
    assert db.query(models.AIMessage).filter_by(role="assistant").one().content == "Let me check today's sales.\n\nGross sales were ₹664.00."


def test_lookup_limit_adds_a_note_without_repeating_the_answer(shop, login, claude, db):
    install, _ = claude
    install(lambda b, n: fc.respond([fc.text("Checking."), fc.tool_use("compare_periods", {"period": "today"}, f"toolu_{n}")],
                                    "tool_use", stream=True))
    evts = events(login("owner").post("/api/ai/ask", json={"question": "Loop forever"}))
    text = answer_of(evts)
    assert text.count("Checking.") == ai.MAX_TOOL_TURNS and text.count("too many lookups") == 1
    assert db.query(models.AIMessage).filter_by(role="assistant").one().content == text


def test_database_work_does_not_block_the_server(shop, db, monkeypatch, claude):
    """While a slow calculation or lookup runs, the event loop keeps serving (a ticker keeps ticking)."""
    import asyncio
    import time
    install, _ = claude
    install(fc.ScriptedBrain())
    owner_id = db.query(models.User.id).filter_by(email="cashier@test.local").scalar()  # any existing user id
    scope = ai.Scope(owner_id, "cashier@test.local", "Owner", True)
    real_snapshot, real_tool = data.snapshot, ai.run_tool
    monkeypatch.setattr(ai.data, "snapshot", lambda *a, **k: (time.sleep(0.6), real_snapshot(*a, **k))[1])
    monkeypatch.setattr(ai, "run_tool", lambda *a, **k: (time.sleep(0.6), real_tool(*a, **k))[1])
    from app.api.endpoints import ai as ai_routes  # the routes call their own imported run_tool
    monkeypatch.setattr(ai_routes, "run_tool", ai.run_tool)

    async def ticks_during(coro_factory):
        ticks, done = 0, False

        async def ticker():
            nonlocal ticks
            while not done:
                ticks += 1
                await asyncio.sleep(0.02)
        task = asyncio.create_task(ticker())
        try:
            await coro_factory()
        finally:
            done = True
            await task
        return ticks

    async def generate():
        await ai_routes.generate_insights(ai.GenerateIn(period="today"), db, scope)

    async def ask():
        resp = ai_routes.ask(ai.AskIn(question="What were today's total sales?"), db, scope)
        async for _ in resp.body_iterator:
            pass

    assert asyncio.run(ticks_during(generate)) >= 15   # 0.6 s of work; a blocked loop would tick once or twice
    assert asyncio.run(ticks_during(ask)) >= 15
