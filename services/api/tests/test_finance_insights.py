"""AI Financial Insights: figures (hand-worked and cross-checked with the Accounts P&L), access rules, input validation,
the stored AI analysis and the finance assistant (real SDK against a stand-in transport)."""
import json
from datetime import timedelta

import httpx2 as httpx
import pytest

from app.services import ai_finance
from app.services import finance_insights as fin
from app import models
from tests import fake_claude as fc

from tests.conftest import TODAY, YESTERDAY, at


def test_overview_matches_the_accounts_pnl_and_compares_periods(books, db):
    ov = fin.overview(db, TODAY, TODAY)
    cur, prev = ov["current"], ov["previous"]
    assert (cur["gross_sales"], cur["transactions"], cur["average_bill"], cur["cogs"], cur["operating_expenses"]) == (709.0, 2, 354.5, 580.0, 300.0)
    assert (prev["gross_sales"], prev["operating_expenses"], prev["date_from"]) == (62.5, 100.0, YESTERDAY.isoformat())
    assert ov["change_pct"]["gross_sales"] == 1034.4 and ov["change_pct"]["operating_expenses"] == 200.0
    assert cur["gross_margin"] == round(cur["gross_profit"] / cur["net_revenue"] * 100, 2)
    assert cur["discount_rate"] == round(10 / cur["subtotal"] * 100, 2)
    # the same numbers the Accounts > Profit & loss page shows
    pnl = books["acc"].get(f"/api/accounts/pnl?date_from={TODAY}&date_to={TODAY}").json()["totals"]
    assert all(cur[k] == v for k, v in pnl.items())


def test_revenue_breakdown(books, db):
    rev = fin.revenue(db, TODAY, TODAY)
    cats = {c["category"]: c for c in rev["by_category"]}
    assert (cats["Grocery"]["net_sales"], cats["Dairy"]["net_sales"], cats["Bakery"]["net_sales"]) == (540.85, 123.15, 45.0)
    assert cats["Bakery"]["gross_profit"] is None  # no purchase cost: unknown, not zero
    assert [p["name"] for p in rev["loss_making_products"]] == ["Rice 5kg"]  # 549 incl. 18% GST is below its 480 cost
    assert [p["name"] for p in rev["top_profit_products"]] == ["Milk 1L", "Rice 5kg"] and rev["products_without_cost"] == ["Bread"]
    cash = next(m for m in rev["payment_mix"] if m["method"] == "cash")
    assert (cash["amount"], cash["bills"], cash["share_pct"]) == (709.0, 2, 100.0)
    assert rev["group"] == "day" and fin.revenue(db, TODAY - timedelta(days=60), TODAY)["group"] == "week"


def test_expenses_trend_cash_and_notes(books, db):
    ex = fin.expenses(db, TODAY, TODAY)
    rows = {r["category"]: r for r in ex["by_category"]}
    assert (ex["total"], ex["previous_total"], ex["change_pct"]) == (300.0, 100.0, 200.0)
    assert (rows["rent"]["amount"], rows["rent"]["change_pct"], rows["utilities"]["amount"], rows["utilities"]["change_pct"]) == (300.0, None, 0.0, -100.0)
    assert ex["largest"]["category"] == "rent"
    trend = fin.monthly_trend(db, TODAY)
    assert len(trend) == 6 and round(sum(m["gross_sales"] for m in trend), 2) == 771.5
    cash = fin.cash_check(db, YESTERDAY, TODAY)
    assert (cash["days_verified"], cash["shortage"], cash["net_difference"], cash["unverified_cash_days"]) == (1, 1, -10.0, [TODAY.isoformat()])
    notes = fin.snapshot(db, TODAY, TODAY)["data_notes"]
    assert any("no purchase cost" in n and "profit is overstated" in n and "Bread" in n for n in notes)
    assert any("no GST rate" in n for n in notes) and any("no cash verification" in n for n in notes)


def test_findings_have_evidence(books, db):
    snap = fin.snapshot(db, TODAY, TODAY)
    kinds = [sg["kind"] for sg in snap["signals"]]
    assert kinds == ["net_loss", "margin_decline", "low_margin_product", "missing_costs"], kinds  # 2 days of expenses: too little to call one unusual
    sg = {s["kind"]: s for s in snap["signals"]}
    assert sg["net_loss"]["evidence"]["net_profit"] == snap["overview"]["current"]["net_profit"] < 0
    assert sg["margin_decline"]["evidence"]["previous_gross_margin"] - sg["margin_decline"]["evidence"]["gross_margin"] >= 3
    assert sg["low_margin_product"]["evidence"]["product"] == "Rice 5kg" and sg["low_margin_product"]["severity"] == "high"
    assert all(s["period"] == f"{TODAY:%d %b %Y}" and s["compared_with"] == f"{YESTERDAY:%d %b %Y}" for s in snap["signals"])
    # cash shortages are a cash-control finding and never change profit
    two = fin.snapshot(db, YESTERDAY, TODAY)
    cash = next(s for s in two["signals"] if s["kind"] == "cash_shortage")
    assert cash["evidence"]["total_shortage"] == -10.0 and two["overview"]["current"]["net_profit"] == fin.overview(db, YESTERDAY, TODAY)["current"]["net_profit"]


def test_at_a_glance_low_margin_and_declining_products(books, db):
    glance = {g["period"]: g for g in fin.revenue_at_a_glance(db)}
    assert (glance["today"]["gross_sales"], glance["today"]["change_pct"], glance["today"]["compared_with"]) == (709.0, 1034.4, f"{YESTERDAY:%d %b %Y}")
    assert glance["month"]["gross_sales"] >= 709.0 and set(glance) == {"today", "week", "month"}
    rev = fin.revenue(db, TODAY, TODAY)
    assert [p["name"] for p in rev["low_margin_products"]] == ["Rice 5kg"]  # Milk earns ~14.7%, Bread has no cost
    ex_today = fin.expenses(db, TODAY, TODAY)
    assert ex_today["unusual"] == [] and ex_today["baseline_periods"] == 1 and "not enough expense history" in ex_today["baseline"]
    assert ex_today["increasing"] == []
    # 4 Milk two days ago, 1 yesterday: yesterday's Milk profit fell 75%
    r = books["cashier"].post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "card",
                                                            "items": [{"product_id": 1, "quantity": 4}]})
    b = db.get(models.Bill, r.json()["bill"]["id"])
    b.created_at = at(TODAY - timedelta(days=2))
    db.commit()
    drops = fin.profit_changes(db, YESTERDAY, YESTERDAY)
    assert [(d["name"], d["change_pct"], d["previous_units_sold"]) for d in drops] == [("Milk 1L", -75.0, 4)]


def test_months_are_compared_with_the_same_days_of_last_month():
    from datetime import date
    assert fin.previous_range(date(2026, 11, 1), date(2026, 11, 25)) == (date(2026, 10, 1), date(2026, 10, 25))
    assert fin.previous_range(date(2026, 10, 1), date(2026, 10, 31)) == (date(2026, 9, 1), date(2026, 9, 30))  # whole month
    assert fin.previous_range(date(2026, 3, 1), date(2026, 3, 31)) == (date(2026, 2, 1), date(2026, 2, 28))
    assert fin.previous_range(date(2026, 3, 1), date(2026, 3, 30)) == (date(2026, 2, 1), date(2026, 2, 28))  # clamped
    assert fin.previous_range(date(2026, 11, 23), date(2026, 11, 25)) == (date(2026, 11, 20), date(2026, 11, 22))
    assert fin.previous_range(date(2026, 11, 1), date(2026, 11, 1)) == (date(2026, 10, 31), date(2026, 10, 31))  # one day: the day before


def test_unusual_expenses_need_history(db, login):
    acc = login("accountant")

    def spend(days_ago, cat, amount):
        r = acc.post("/api/accounts/expenses", json={"expense_date": (TODAY - timedelta(days=days_ago)).isoformat(), "category": cat,
                                                     "description": cat, "amount": amount, "payment_mode": "bank"})
        assert r.status_code == 201, r.text
    for d in (3, 2, 1):
        spend(d, "transport", 100)
    spend(0, "transport", 400)   # 4x its usual daily spend
    spend(0, "marketing", 250)   # never seen before
    ex = fin.expenses(db, TODAY, TODAY)
    assert ex["baseline_periods"] == 3
    assert [(u["category"], u["times_average"]) for u in ex["unusual"]] == [("transport", 4.0), ("marketing", None)]
    assert "new this period" in ex["unusual"][1]["reason"]
    sg = [s["kind"] for s in fin.snapshot(db, TODAY, TODAY)["signals"]]
    assert sg.count("unusual_expense") == 2 and "expense_increase" in sg  # transport 100 -> 400


def test_empty_books_invent_nothing(db, login):
    snap = fin.snapshot(db, TODAY, TODAY)
    assert snap["overview"]["current"]["gross_sales"] == 0 and snap["overview"]["current"]["profit_margin"] is None
    assert snap["revenue"]["by_category"] == [] and snap["expenses"]["largest"] is None and snap["signals"] == []
    assert any("No sales, refunds or expenses" in n for n in snap["data_notes"])
    r = login("owner").get("/api/ai/finance/insights")
    assert r.status_code == 200 and r.json()["analysis"] is None


def test_api_access_and_validation(books, login, client):
    acc = books["acc"]
    r = acc.get(f"/api/ai/finance/insights?date_from={TODAY}&date_to={TODAY}")
    assert r.status_code == 200 and r.json()["figures"]["overview"]["current"]["gross_sales"] == 709.0
    month = acc.get("/api/ai/finance/insights").json()["figures"]["range"]  # default: this month so far
    assert (month["date_from"], month["date_to"]) == (TODAY.replace(day=1).isoformat(), TODAY.isoformat())
    assert books["owner"].get("/api/ai/finance/insights").status_code == 200
    for who in ("manager", "cashier"):  # no Accounts page: refused by the API, not just hidden
        assert login(who, f"{who}9@test.local").get("/api/ai/finance/insights").status_code == 403
    assert client.get("/api/ai/finance/insights").status_code == 401
    for q, msg in ((f"date_from={TODAY}&date_to={TODAY + timedelta(days=1)}", "future"),
                   (f"date_from={TODAY}&date_to={YESTERDAY}", "before the start"),
                   (f"date_from={TODAY - timedelta(days=400)}&date_to={TODAY}", "366")):
        r = acc.get(f"/api/ai/finance/insights?{q}")
        assert r.status_code == 422 and msg in r.json()["detail"], r.text
    assert acc.get("/api/ai/finance/insights?date_from=yesterday").status_code == 422


# ------------------------------------------------------------------ AI

def analysis_from(body):
    figures = json.loads(fc.question_of(body).split("\n", 1)[1])
    cur = figures["overview"]["current"]
    missing = next(sg["id"] for sg in figures["signals"] if sg["kind"] == "missing_costs")
    return {"headline": f"Net profit {fc.inr(cur['net_profit'])} on gross sales {fc.inr(cur['gross_sales'])}.",
            "revenue_insights": ["r"], "profit_insights": ["p"], "expense_insights": ["e"], "risks": [],
            "recommendations": [
                {"title": "Record Bread's cost", "explanation": "d", "signal_ids": [missing], "priority": "high"},
                {"title": "Invented advice", "explanation": "no finding behind it", "signal_ids": ["S99"], "priority": "high"},
                {"title": "Uncited advice", "explanation": "cites nothing", "signal_ids": [], "priority": "low"}],
            "data_gaps": figures["data_notes"]}


def test_analysis_is_written_from_the_figures_stored_and_reused(books, claude, db):
    install, rec = claude
    install(lambda body, n: fc.respond([fc.text(json.dumps(analysis_from(body)))]))
    acc, rng = books["acc"], {"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()}
    r = acc.post("/api/ai/finance/insights/generate", json=rng)
    assert r.status_code == 200 and r.json()["reused"] is False
    a = r.json()["analysis"]
    net = fin.overview(db, TODAY, TODAY)["current"]["net_profit"]
    assert a["content"]["headline"] == f"Net profit {fc.inr(net)} on gross sales ₹709.00." and a["up_to_date"]
    recs = a["content"]["recommendations"]
    assert [r["title"] for r in recs] == ["Record Bread's cost"] and a["content"]["recommendations_dropped"] == 2  # unsupported ones dropped
    assert recs[0]["supporting"][0]["kind"] == "missing_costs" and recs[0]["supporting"][0]["evidence"]["products"] == ["Bread"]
    assert (recs[0]["period"], recs[0]["compared_with"]) == (f"{TODAY:%d %b %Y}", f"{YESTERDAY:%d %b %Y}")
    sent = json.loads(fc.question_of(rec.requests[0]["body"]).split("\n", 1)[1])
    assert sent["overview"]["current"]["gross_sales"] == 709.0  # the model was given GROZIA's figures
    assert rec.requests[0]["body"]["output_config"]["format"]["type"] == "json_schema"
    again = acc.post("/api/ai/finance/insights/generate", json=rng).json()
    assert again["reused"] is True and len(rec.requests) == 1  # unchanged figures: no second AI call
    got = acc.get(f"/api/ai/finance/insights?date_from={TODAY}&date_to={TODAY}").json()
    assert got["analysis"]["id"] == a["id"] and got["analysis"]["up_to_date"] is True
    acc.post("/api/accounts/expenses", json={"expense_date": TODAY.isoformat(), "category": "supplies", "description": "Bags",
                                             "amount": 50, "payment_mode": "cash"})
    assert acc.get(f"/api/ai/finance/insights?date_from={TODAY}&date_to={TODAY}").json()["analysis"]["up_to_date"] is False
    assert db.query(models.AIInsightReport).filter_by(period="finance").count() == 1
    assert db.query(models.AuditLog).filter_by(action="AI_FINANCE_INSIGHTS").count() == 1
    assert acc.get("/api/ai/insights?period=today").json()["analysis"] is None  # the dashboard's analyses are separate


@pytest.mark.parametrize("reply,status,text", [
    (lambda b, n: httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}), 502, "temporary problem"),
    (lambda b, n: fc.respond([fc.text("not json")]), 502, "could not read"),
    (lambda b, n: fc.respond([fc.text("{}")], "refusal"), 502, "declined"),
])
def test_analysis_provider_failures(books, claude, db, reply, status, text):
    install, _ = claude
    install(reply)
    r = books["acc"].post("/api/ai/finance/insights/generate", json={"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()})
    assert r.status_code == status and text in r.json()["detail"]
    assert db.query(models.AIInsightReport).count() == 0


def test_without_a_key_figures_still_work(books, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    acc = books["acc"]
    r = acc.get("/api/ai/finance/insights")
    assert r.status_code == 200 and r.json()["ai"]["configured"] is False
    r = acc.post("/api/ai/finance/insights/generate", json={"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()})
    assert r.status_code == 503 and r.json()["detail"] == "AI is temporarily unavailable. The figures shown come from your store records."  # a written analysis needs the AI
    ev = events(acc.post("/api/ai/finance/ask", json={"question": "What is the net profit this month?"}))
    text = "".join(d["delta"] for e, d in ev if e == "text")
    assert ev[-1][1]["builtin"] is True and text.startswith("Profit for ") and "Net profit:" in text and "ANTHROPIC" not in text


def events(resp):
    out = []
    for chunk in resp.text.strip().split("\n\n"):
        name = next(l[7:] for l in chunk.splitlines() if l.startswith("event: "))
        out.append((name, json.loads(next(l[6:] for l in chunk.splitlines() if l.startswith("data: ")))))
    return out


def test_question_is_answered_from_calculated_figures(books, claude, db, login):
    install, rec = claude
    seen = {}

    def reply(body, n):
        if n == 1:
            return fc.respond([fc.tool_use("get_financial_summary", {"date_from": str(TODAY), "date_to": str(TODAY)})], "tool_use", stream=True)
        d = fc.last_tool_results(body)[0]["data"]
        seen.update(d)
        return fc.respond([fc.text(f"Net profit today is **{fc.inr(d['current']['net_profit'])}**.")], stream=True)

    install(reply)
    acc = books["acc"]
    ev = events(acc.post("/api/ai/finance/ask", json={"question": "What is today's net profit?"}))
    assert ev[-1][0] == "done" and ("status", {"text": f"Calculating profit & loss for {TODAY:%d %b %Y}"}) in ev
    net = fin.overview(db, TODAY, TODAY)["current"]["net_profit"]
    assert seen["current"]["net_profit"] == net
    assert "".join(p["delta"] for e, p in ev if e == "text") == f"Net profit today is **{fc.inr(net)}**."
    assert {t["name"] for t in rec.requests[0]["body"]["tools"]} == {t["name"] for t in ai_finance.tool_defs(False)}  # no stock tool: no Inventory page
    assert "GROZIA Finance AI" in json.dumps(rec.requests[0]["body"]["system"])
    conv = db.query(models.AIConversation).one()
    assert conv.topic == "finance" and len(acc.get("/api/ai/finance/conversations").json()) == 1
    assert acc.get("/api/ai/conversations").json() == []  # the dashboard assistant's threads are separate
    assert login("owner", "owner2@test.local").get(f"/api/ai/finance/conversations/{conv.id}").status_code == 404  # private
    assert login("manager").post("/api/ai/finance/ask", json={"question": "What is the profit?"}).status_code == 403
    # asking changed no financial record
    assert db.query(models.Bill).count() == 3 and db.query(models.Expense).count() == 2


def test_tools_validate_inputs_and_only_read(books, db):
    res, label, err = ai_finance.run_tool(db, "get_product_profitability", {"date_from": str(TODAY), "date_to": str(TODAY), "sort_by": "loss"})
    assert not err and res["items"][0]["name"] == "Rice 5kg" and res["items"][0]["gross_profit"] < 0
    assert ai_finance.run_tool(db, "get_cash_verification", {"date_from": str(YESTERDAY), "date_to": str(TODAY)})[0]["shortage"] == 1
    assert len(ai_finance.run_tool(db, "get_monthly_trend", {"months": 3})[0]["months"]) == 3
    low = ai_finance.run_tool(db, "get_product_profitability", {"date_from": str(TODAY), "date_to": str(TODAY), "sort_by": "low_margin"})[0]
    assert [p["name"] for p in low["items"]] == ["Rice 5kg"]
    found = ai_finance.run_tool(db, "get_findings", {"date_from": str(TODAY), "date_to": str(TODAY)})
    assert found[1] == f"Checking findings for {TODAY:%d %b %Y}" and found[0]["signals"][0]["kind"] == "net_loss"
    bad, _, err = ai_finance.run_tool(db, "get_financial_summary", {"date_from": str(TODAY), "date_to": str(TODAY + timedelta(days=3))})
    assert err and bad["error"] == "Invalid input"
    assert ai_finance.run_tool(db, "get_expense_analysis", {"date_from": str(TODAY), "date_to": str(TODAY), "sql": "DROP TABLE bills"})[2] is True
    assert ai_finance.run_tool(db, "delete_expense", {})[2] is True
