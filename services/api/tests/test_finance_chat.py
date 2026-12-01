"""GROZIA AI Financial Chatbot: date resolution, the new lookups, conversation management (create, rename, clear,
delete, ownership), follow-up memory, role-based tools and agreement with the Accountant reports."""
import json
from datetime import date, timedelta

from app.services import ai_finance
from app.services import finance
from app.services import finance_insights as fin
from app.services import finance_reports
from app import models
from tests import fake_claude as fc
from tests.conftest import TODAY
from tests.test_finance_insights import events


def test_relative_dates_are_resolved_in_shop_time():
    cal = fin.named_periods(date(2026, 3, 4))  # a Wednesday
    got = {k: (v["date_from"], v["date_to"]) for k, v in cal.items()}
    assert got["today"] == ("2026-03-04", "2026-03-04") and got["yesterday"] == ("2026-03-03", "2026-03-03")
    assert got["this_week"] == ("2026-03-02", "2026-03-04") and got["last_week"] == ("2026-02-23", "2026-03-01")
    assert got["this_month"] == ("2026-03-01", "2026-03-04") and got["last_month"] == ("2026-02-01", "2026-02-28")
    assert got["this_year"] == ("2026-01-01", "2026-03-04") and got["last_year"] == ("2025-01-01", "2025-12-31")
    assert got["last_7_days"] == ("2026-02-26", "2026-03-04")
    assert fin.named_periods()["today"]["date_from"] == finance.today_ist().isoformat()


def test_daily_sales_and_slowest_products(books, db):
    d = fin.daily_sales(db, TODAY - timedelta(days=2), TODAY)
    assert (d["best_day"]["date"], d["best_day"]["gross_sales"]) == (TODAY.isoformat(), 709.0)
    assert (d["lowest_selling_day"]["gross_sales"], d["days_without_sales"], d["total_gross_sales"]) == (62.5, 1, 771.5)
    assert [r["gross_sales"] for r in d["by_day"]] == [0.0, 62.5, 709.0]
    slow = fin.slow_products(db, TODAY, TODAY)
    assert [(p["name"], p["units_sold"]) for p in slow["items"]] == [("Bread", 1), ("Rice 5kg", 1), ("Milk 1L", 2)]
    empty = fin.daily_sales(db, TODAY - timedelta(days=40), TODAY - timedelta(days=35))
    assert empty["best_day"] is None and empty["days_without_sales"] == 6  # no invented figures for days without sales


def test_answers_use_the_same_numbers_as_the_reports(books, db):
    start = TODAY.replace(day=1)
    res, _, err = ai_finance.run_tool(db, "get_financial_summary", {"date_from": str(start), "date_to": str(TODAY)})
    report = finance_reports.build(db, "monthly", start, TODAY, "week")["summary"]
    assert not err and all(res["current"][k] == v for k, v in report.items())


def test_conversation_management_and_ownership(books, claude, db, login):
    install, _ = claude
    install(lambda body, n: fc.respond([fc.text("Gross sales today were ₹709.00.")], stream=True))
    acc = books["acc"]
    r = acc.post("/api/ai/finance/conversations")
    assert r.status_code == 201 and r.json()["title"] == "New chat"
    cid = r.json()["id"]
    assert acc.post("/api/ai/finance/conversations").json()["id"] == cid  # an empty chat is reused, not piled up
    ev = events(acc.post("/api/ai/finance/ask", json={"question": "What are today's total sales?", "conversation_id": cid}))
    assert ev[-1][0] == "done"
    listed = acc.get("/api/ai/finance/conversations").json()
    assert (listed[0]["id"], listed[0]["title"], listed[0]["messages"]) == (cid, "What are today's total sales?", 2)
    assert acc.patch(f"/api/ai/finance/conversations/{cid}", json={"title": "  Daily   sales  "}).json()["title"] == "Daily sales"
    assert acc.patch(f"/api/ai/finance/conversations/{cid}", json={"title": ""}).status_code == 422
    # another user cannot read, rename, clear or delete it - or even learn that it exists
    other = login("accountant", "acc2@test.local")
    for call in (lambda: other.get(f"/api/ai/finance/conversations/{cid}"), lambda: other.delete(f"/api/ai/finance/conversations/{cid}"),
                 lambda: other.patch(f"/api/ai/finance/conversations/{cid}", json={"title": "x"}),
                 lambda: other.delete(f"/api/ai/finance/conversations/{cid}/messages"),
                 lambda: other.post("/api/ai/finance/ask", json={"question": "hello there", "conversation_id": cid})):
        assert call().status_code == 404
    assert other.get("/api/ai/finance/conversations").json() == []
    # a dashboard (business) conversation is not reachable through the finance chat
    biz = models.AIConversation(user_id=db.query(models.User.id).filter_by(email="accountant@test.local").scalar(), title="b", topic="business")
    db.add(biz)
    db.commit()
    assert acc.get(f"/api/ai/finance/conversations/{biz.id}").status_code == 404
    # clear keeps the chat, delete removes it with its messages
    assert acc.delete(f"/api/ai/finance/conversations/{cid}/messages").status_code == 204
    got = acc.get(f"/api/ai/finance/conversations/{cid}").json()
    assert (got["messages"], got["title"]) == ([], "New chat")
    events(acc.post("/api/ai/finance/ask", json={"question": "Sales today?", "conversation_id": cid}))
    assert acc.delete(f"/api/ai/finance/conversations/{cid}").status_code == 204
    assert acc.get(f"/api/ai/finance/conversations/{cid}").status_code == 404
    assert db.query(models.AIMessage).filter_by(conversation_id=cid).count() == 0
    assert db.query(models.Bill).count() == 3  # chat operations never touch business records


def test_follow_up_questions_carry_the_conversation(books, claude, db):
    install, rec = claude
    answers = iter(["This month's gross sales are ₹771.50.", "Last month had no sales.", "This month performed better: ₹771.50 vs ₹0.00."])
    install(lambda body, n: fc.respond([fc.text(next(answers))], stream=True))
    acc = books["acc"]
    conv = None
    for q in ("How much were our sales this month?", "What about last month?", "Which month performed better?"):
        ev = events(acc.post("/api/ai/finance/ask", json={"question": q, "conversation_id": conv}))
        conv = next(p["id"] for n, p in ev if n == "conversation")
    third = rec.requests[-1]["body"]["messages"]
    texts = json.dumps(third)
    # the third question goes out with both earlier exchanges, in order, so "which month" can be resolved
    assert [m["role"] for m in third] == ["user", "assistant", "user", "assistant", "user"]
    assert "How much were our sales this month?" in texts and "Last month had no sales." in texts
    cal = fin.named_periods()
    assert f"last month = {cal['last_month']['date_from']} to {cal['last_month']['date_to']}" in texts  # dates resolved by GROZIA
    assert len(acc.get(f"/api/ai/finance/conversations/{conv}").json()["messages"]) == 6


def test_tools_follow_the_users_access(books, claude, db, login):
    install, rec = claude
    install(lambda body, n: fc.respond([fc.text("ok")], stream=True))
    events(books["acc"].post("/api/ai/finance/ask", json={"question": "Which products are low in stock?"}))
    events(books["owner"].post("/api/ai/finance/ask", json={"question": "Which products are low in stock?"}))
    acc_tools = {t["name"] for t in rec.requests[0]["body"]["tools"]}
    owner_tools = {t["name"] for t in rec.requests[1]["body"]["tools"]}
    assert "get_stock_overview" not in acc_tools and "get_stock_overview" in owner_tools  # Accountant has no Inventory page
    assert "get_daily_sales" in acc_tools
    # even if the model asks for it, a tool outside the user's access is refused
    res, _, err = ai_finance.run_tool(db, "get_stock_overview", {}, can_see_stock=False)
    assert err and "Unknown tool" in res["error"]
    ok, _, err = ai_finance.run_tool(db, "get_stock_overview", {}, can_see_stock=True)
    assert not err and ok["health"]["not_recorded"] == 3


def test_who_can_use_the_chat(books, login, client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    info = books["acc"].get("/api/ai/finance/chat-info").json()
    assert info["greeting"].startswith("Hello! I'm GROZIA AI Financial Assistant") and info["configured"] is False
    assert info["calendar"]["today"]["date_from"] == TODAY.isoformat()
    for who in ("manager", "cashier"):  # no Accounts page: no financial chat
        c = login(who, f"{who}7@test.local")
        assert c.get("/api/ai/finance/chat-info").status_code == 403
        assert c.post("/api/ai/finance/conversations").status_code == 403
        assert c.get("/api/ai/finance/conversations").status_code == 403
    assert client.post("/api/ai/finance/conversations").status_code == 401


def test_question_validation_and_rate_limit(books, claude, db):
    install, _ = claude
    install(lambda body, n: fc.respond([fc.text("ok")], stream=True))
    acc = books["acc"]
    assert acc.post("/api/ai/finance/ask", json={"question": " "}).status_code == 422
    assert acc.post("/api/ai/finance/ask", json={"question": "x" * 501}).status_code == 422
    uid = db.query(models.User.id).filter_by(email="accountant@test.local").scalar()
    conv = models.AIConversation(user_id=uid, title="t", topic="finance")
    db.add(conv)
    db.flush()
    db.add_all(models.AIMessage(conversation_id=conv.id, user_id=uid, role="user", content="q") for _ in range(30))
    db.commit()
    r = acc.post("/api/ai/finance/ask", json={"question": "What are today's sales?"})
    assert r.status_code == 429 and "30 questions" in r.json()["detail"]


def test_conversation_list_pages(books, db, login):
    """With ?page the list is paged over every conversation (newest first, none lost or repeated); without it, unchanged."""
    acc = books["acc"]
    me = db.query(models.User).filter(models.User.email == acc.get("/api/me").json()["email"]).one()
    for i in range(23):
        db.add(models.AIConversation(user_id=me.id, topic="finance", title=f"Chat {i:02d}"))
        db.commit()
    first = acc.get("/api/ai/finance/conversations?page=1&page_size=10").json()
    assert (first["total"], first["pages"], len(first["items"])) == (23, 3, 10)
    ids = [c["id"] for p in (1, 2, 3) for c in acc.get(f"/api/ai/finance/conversations?page={p}&page_size=10").json()["items"]]
    assert len(ids) == len(set(ids)) == 23
    assert acc.get("/api/ai/finance/conversations?page=9&page_size=10").json()["page"] == 3  # clamped to the last page
    assert isinstance(acc.get("/api/ai/finance/conversations").json(), list)  # old callers still get a plain list
    assert acc.get("/api/ai/finance/conversations?page=1&page_size=7").status_code == 422
    other = login("accountant", "acc9@test.local")
    assert other.get("/api/ai/finance/conversations?page=1&page_size=10").json()["total"] == 0  # only your own
