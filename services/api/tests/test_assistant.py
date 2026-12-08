"""GROZIA AI Assistant (the universal chatbot): role-based access built on the existing permissions, every module's
lookup checked against that module's own API, follow-up memory, page context, dates, the answer check, conversation
management and ownership, provider failures, and that asking never changes business records."""
import json
from datetime import timedelta

import httpx2 as httpx

from app.services import ai_assistant as A
from app.services import insights_data as data
from app import models
from tests import fake_claude as fc
from tests.conftest import TODAY
from tests.test_finance_insights import events

FINANCE = {"get_financial_summary", "get_expense_analysis", "get_product_profitability", "get_monthly_trend",
           "get_cash_verification", "get_findings", "get_daily_sales"}
SALES = {"get_sales_summary", "compare_periods", "get_top_products", "get_product_trends", "get_sales_patterns", "find_product"}
INVENTORY = {"get_stock_health", "get_stockout_risks", "get_reorder_suggestions", "get_slow_moving", "get_demand_forecast", "explain_product"}


def access(db, key):
    return A.access_for(db, {"sub": f"{key}@test.local"})


def offered(db, key) -> set[str]:
    return {t["name"] for t in A.tool_defs(access(db, key))}


def run(db, key, name, args=None):
    db.expire_all()  # the API changed records through its own sessions; read them fresh, as a request would
    result, _label, err = A.run_tool(db, access(db, key), name, args or {})
    return result, err


def product(db, name):
    return db.query(models.Product).filter_by(name=name).one()


def shop(books, db, login):
    """books (3 bills, expenses, a cash check) plus a Store Manager, stock counts, complaints and a return request."""
    owner, cashier = books["owner"], books["cashier"]
    manager = login("manager")
    assert owner.post(f"/api/inventory/products/{product(db, 'Milk 1L').id}/stock", json={"kind": "count", "quantity": 1}).status_code == 200
    assert owner.post(f"/api/inventory/products/{product(db, 'Rice 5kg').id}/stock", json={"kind": "count", "quantity": 0}).status_code == 200
    for who, what in (("Anil", "No milk on the shelf"), ("Meena", "Rude service at the till")):
        assert owner.post("/api/complaints", json={"customer_name": who, "description": what,
                                                   "category": "availability" if "milk" in what else "service"}).status_code == 200
    first = db.query(models.Complaint).order_by(models.Complaint.id).first()
    assert owner.patch(f"/api/complaints/{first.id}", json={"status": "resolved"}).status_code == 200
    bill = db.query(models.Bill).order_by(models.Bill.id).first()
    line = next(i for i in bill.items if i.product_name == "Milk 1L")
    r = cashier.post("/api/returns", json={"bill_id": bill.id, "bill_item_id": line.id, "quantity": 1, "reason": "damaged"})
    assert r.status_code == 201, r.text
    return {**books, "manager": manager, "return_id": r.json()["id"]}


# ------------------------------------------------------------------ permissions

def test_each_role_gets_exactly_what_its_pages_allow(books, db, login):
    login("manager")
    everything = {t["name"] for t in A.TOOLS}
    assert offered(db, "owner") == everything
    # Store Manager: no Accounts page -> no profit/expense/cash tools; not the Owner -> no staff list
    assert offered(db, "manager") == everything - FINANCE - {"get_users_and_roles"}
    # Accountant (Customers + Accounts pages): sales, finance, bills, customers; no stock, complaints, alerts or returns
    assert offered(db, "accountant") == ({"get_business_overview", "search_bills", "search_customers", "get_customer_history",
                                          "get_my_notifications", "get_product_sales"} | SALES | FINANCE
                                         # suppliers, Damage & Loss, Godown / Store: the Accountant reads them (as the API allows)
                                         | {"get_vendors_and_purchases", "get_damage_and_loss", "get_godown_and_store"})
    # Cashier (Billing, Returns, Products, Customers): catalogue, bills, customers, own returns; no sales totals or analysis
    assert offered(db, "cashier") == {"get_business_overview", "search_products", "search_bills", "search_customers",
                                      "get_customer_history", "get_returns", "get_my_notifications", "get_stock_movements",
                                      "get_expiry_report", "get_my_shift"}
    # the Owner's page assignment is the source of truth: taking the Products page away removes the catalogue
    cid = db.query(models.User.id).filter_by(email="cashier@test.local").scalar()
    assert books["owner"].put(f"/api/users/{cid}/pages", json={"pages": ["billing", "returns"]}).status_code == 200
    assert "search_products" not in offered(db, "cashier") and "search_customers" not in offered(db, "cashier")


def test_a_restricted_lookup_is_refused_even_if_the_model_asks_for_it(books, db):
    for key, tool in (("cashier", "get_financial_summary"), ("cashier", "get_sales_summary"), ("cashier", "get_stockout_risks"),
                      ("accountant", "search_products"), ("accountant", "get_complaints"), ("accountant", "get_users_and_roles")):
        result, err = run(db, key, tool, {"date_from": str(TODAY), "date_to": str(TODAY)})
        assert err and result == {"error": "permission_denied", "message": A.PERMISSION_MESSAGE}, (key, tool)
    # the Accountant may see a product's sales but not its stock (stock needs the Inventory page)
    res, err = run(db, "accountant", "find_product", {"name": "Milk"})
    assert not err and res["matches"] and "stock_on_hand" not in res["matches"][0]
    assert "stock_on_hand" in run(db, "owner", "find_product", {"name": "Milk"})[0]["matches"][0]
    assert run(db, "owner", "no_such_tool")[1]


# ------------------------------------------------------------------ every module, checked against its own API

def test_business_overview_agrees_with_the_modules(books, db, login):
    s = shop(books, db, login)
    owner, manager, cashier = s["owner"], s["manager"], s["cashier"]
    o, err = run(db, "owner", "get_business_overview", {"period": "today"})
    assert not err and o["period"]["date_from"] == TODAY.isoformat()
    want = data.summary(db, TODAY, TODAY, True)
    assert (o["sales"]["gross_sales"], o["sales"]["transactions"], o["sales"]["net_profit"]) == (709.0, 2, want["net_profit"])
    assert o["stock"] == {"products_on_sale": 3, "out_of_stock": 1, "low_stock": 1, "stock_not_counted": 1,
                          "at_risk_of_running_out": o["stock"]["at_risk_of_running_out"], "products_needing_reorder": o["stock"]["products_needing_reorder"]}
    counts = owner.get("/api/complaints?page=1&page_size=10").json()["counts"]
    assert (o["complaints"]["open"], o["complaints"]["resolved"], o["complaints"]["new_in_period"]) == (counts["open"], counts["resolved"], 2)
    assert o["alerts"]["unresolved"] == owner.get("/api/alerts/summary").json()["pending_action"] == 1
    assert o["returns"]["waiting_for_decision"] == 1
    assert o["notifications"]["unread"] == owner.get("/api/notifications/unread-count").json()["count"]
    assert o["sections_not_available_to_this_user"] == []
    # a cashier's overview has no sales, alerts or complaints - and says which sections are missing
    c, _ = run(db, "cashier", "get_business_overview", {})
    assert not ({"sales", "alerts", "complaints"} & set(c)) and c["returns"]["scope"] == "your own requests"
    assert "Sales and revenue" in c["sections_not_available_to_this_user"]
    m, _ = run(db, "manager", "get_business_overview", {"period": "this_week"})
    assert "net_profit" not in m["sales"] and m["alerts"]["unresolved"] == manager.get("/api/alerts/summary").json()["pending_action"]
    assert cashier.get("/api/notifications/unread-count").json()["count"] == c["notifications"]["unread"]


def test_product_and_stock_lookups(books, db, login):
    shop(books, db, login)
    low, _ = run(db, "owner", "search_products", {"stock": "low", "sort_by": "stock_low"})
    assert [(p["name"], p["stock_on_hand"], p["stock_status"]) for p in low["items"]] == [
        ("Rice 5kg", 0, "out of stock"), ("Milk 1L", 1, "low (at or below reorder level)")]
    assert low["items"][0]["purchase_cost"] == 480.0 and low["catalogue"]["products_on_sale"] == 3
    never, _ = run(db, "owner", "search_products", {"stock": "not_counted"})
    assert [p["stock_on_hand"] for p in never["items"]] == ["not recorded (never counted)"]  # missing is never shown as 0
    cash, _ = run(db, "cashier", "search_products", {"sort_by": "price_high", "limit": 1})
    assert cash["items"][0]["name"] == "Rice 5kg" and "purchase_cost" not in cash["items"][0]
    typo, _ = run(db, "cashier", "search_products", {"query": "Mlik"})
    assert typo["matching"] == 0 and typo["did_you_mean"] == ["Milk 1L"]
    assert books["owner"].delete(f"/api/products/{product(db, 'Bread').id}").status_code == 200
    inactive, _ = run(db, "owner", "search_products", {"status": "inactive"})
    assert [p["name"] for p in inactive["items"]] == ["Bread"] and inactive["catalogue"]["inactive_products"] == 1
    assert books["owner"].get("/api/products?page=1&page_size=10").json()["active_count"] == 2 == run(db, "owner", "search_products", {})[0]["matching"]
    # the inventory analysis is the Inventory page's own calculation
    risks, err = run(db, "manager", "get_stockout_risks", {"risk": "at_risk"})
    page = books["owner"].get("/api/inventory/insights/stockout?risk=at_risk&page=1&page_size=20").json()
    assert not err and [i["name"] for i in risks["items"]] == [i["name"] for i in page["items"]]


def test_bill_and_customer_lookups(books, db):
    today, err = run(db, "owner", "search_bills", {})
    assert not err and today["period"]["date_from"] == TODAY.isoformat()
    assert (today["matching_bills"], today["total_amount"]) == (2, 709.0) == (data.summary(db, TODAY, TODAY, False)["transactions"], 709.0)
    assert today["by_payment_method"] == {"cash": {"bills": 2, "amount": 709.0}}
    one, _ = run(db, "accountant", "search_bills", {"bill_number": "GZ-000001"})
    assert one["matching_bills"] == 1 and [(l["product"], l["quantity"]) for l in one["items"][0]["lines"]] == [("Milk 1L", 2), ("Rice 5kg", 1)]
    assert one["items"][0]["total"] == books["acc"].get("/api/bills/1").json()["total"]
    assert run(db, "owner", "search_bills", {"bill_number": "nonsense"})[1]
    # a cashier sees bill counts, and totals only for their own bills
    theirs, _ = run(db, "cashier", "search_bills", {"date_from": str(TODAY - timedelta(days=1))})
    assert theirs["matching_bills"] == 3 and "total_amount" not in theirs
    mine, _ = run(db, "cashier", "search_bills", {"date_from": str(TODAY - timedelta(days=1)), "cashier": "me"})
    assert (mine["matching_bills"], mine["total_amount"]) == (3, 771.5)
    future, err = run(db, "owner", "search_bills", {"date_from": str(TODAY), "date_to": str(TODAY + timedelta(days=1))})
    assert err and "future" in json.dumps(future)

    cust, _ = run(db, "cashier", "search_customers", {"sort_by": "most_visits"})
    directory = books["owner"].get("/api/customers/directory").json()
    assert cust["customers_registered"] == len(directory) == 1
    priya = cust["items"][0]
    assert (priya["name"], priya["visits"], priya["total_spent"], priya["phone"]) == ("Priya", 3, 771.5, "XXXXXX3210")
    assert (directory[0]["visits"], directory[0]["total_spent"]) == (3, 771.5)
    assert run(db, "owner", "search_customers", {"sort_by": "inactive"})[0]["matching"] == 0  # Priya bought today
    hist, _ = run(db, "accountant", "get_customer_history", {"customer": "priya"})
    assert len(hist["recent_bills"]) == 3 and hist["most_bought_products"][0] == {"product": "Milk 1L", "units": 3}
    by_phone, _ = run(db, "owner", "get_customer_history", {"customer": "+91 98765 43210"})
    assert by_phone["customer"]["name"] == "Priya"
    none, _ = run(db, "owner", "get_customer_history", {"customer": "Pirya"})
    assert none["matches"] == [] and none["did_you_mean"] == ["Priya"]


def test_complaints_returns_alerts_notifications_and_staff(books, db, login):
    s = shop(books, db, login)
    comp, _ = run(db, "manager", "get_complaints", {"status": "unresolved"})
    counts = s["owner"].get("/api/complaints?page=1&page_size=10").json()["counts"]
    assert comp["all_complaints_by_status"] == {k: counts[k] for k in ("open", "replied", "resolved")}
    assert [(c["customer"], c["category"]) for c in comp["items"]] == [("Meena", "Service")]
    one, _ = run(db, "manager", "get_complaints", {"complaint_id": 1})
    assert one["items"][0]["status"] == "resolved" and one["items"][0]["category"] == "Out of stock"

    rid = s["return_id"]
    allr, _ = run(db, "owner", "get_returns", {"status": "open"})
    assert allr["matching"] == 1 and allr["items"][0]["number"] == f"RR-{rid:06d}" and allr["scope"] == "all return requests"
    assert run(db, "cashier", "get_returns", {})[0]["matching"] == len(s["cashier"].get("/api/returns").json()) == 1
    login("cashier", "cashier2@test.local")
    assert A.run_tool(db, A.access_for(db, {"sub": "cashier2@test.local"}), "get_returns", {})[0]["matching"] == 0  # own requests only

    al, _ = run(db, "manager", "get_alerts", {})
    summary = s["manager"].get("/api/alerts/summary").json()
    assert (al["summary"]["unresolved"], al["summary"]["unread"]) == (summary["pending_action"], summary["unread"]) == (1, 1)
    assert al["items"][0]["why"]["rule"] == "Cashier Product Return Request" and al["items"][0]["return_request"]["status"] == "pending_approval"
    assert "no low-stock alerts" in al["note"]
    notes, _ = run(db, "manager", "get_my_notifications", {"unread_only": True})
    # the return request alert, plus the two complaints the Owner logged (complaints go to Owner / Store Manager)
    assert notes["unread"] == s["manager"].get("/api/notifications/unread-count").json()["count"] == len(notes["items"]) == 3
    assert sorted(n["kind"] for n in notes["items"]) == ["alert", "complaint", "complaint"]

    # approve and pay the refund: the refund appears in the returns lookup on the day it was paid
    assert s["manager"].post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert s["cashier"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    paid, _ = run(db, "owner", "get_returns", {"date_from": str(TODAY), "date_to": str(TODAY)})
    rr = db.get(models.ReturnRequest, rid)
    assert paid["refunds"]["refunds_paid"] == 1 and paid["refunds"]["amount_paid"] == float(rr.refund_amount)
    assert paid["refunds"]["amount_paid"] == s["acc"].get("/api/accounts/sales").json()["summary"]["refunds"]
    assert run(db, "owner", "get_alerts", {"status": "resolved"})[0]["items"][0]["resolution"] == "approved"

    staff, _ = run(db, "owner", "get_users_and_roles")
    assert {u["email"]: u["role"] for u in staff["users"]}["manager@test.local"] == "Store Manager"
    assert staff["by_role"]["Cashier"] == 2


def test_the_answer_check_flags_amounts_not_in_the_data():
    evidence = [json.dumps({"gross_sales": 709.0, "refunds": 59.11}), "Earlier: sales were ₹1,23,456.50."]
    assert A.unmatched_amounts("Sales were ₹709.00, refunds ₹59.11 and earlier ₹1,23,456.50.", evidence) == []
    assert A.unmatched_amounts("About ₹709 in sales.", evidence) == []  # whole-rupee rounding is fine
    assert A.unmatched_amounts("Sales were ₹710.50 and ₹709.00.", evidence) == ["₹710.50"]
    assert A.validate_answer("No amounts here.", []) is None
    assert "could not match ₹5" in A.validate_answer("It costs ₹5.", evidence)


# ------------------------------------------------------------------ the conversation through the real API and SDK

def ask(client, question, conversation_id=None, page="dashboard"):
    return events(client.post("/api/ai/assistant/ask", json={"question": question, "conversation_id": conversation_id, "page": page}))


def answer_of(evts):
    return "".join(d["delta"] for e, d in evts if e == "text")


def test_question_follow_up_page_context_and_dates(books, claude, db, login):
    install, rec = claude
    s = shop(books, db, login)
    seen = {}

    def reply(body, n):
        results = fc.last_tool_results(body)
        if n == 1:  # "which products are low in stock?" -> the catalogue lookup
            return fc.respond([fc.tool_use("search_products", {"stock": "low"})], "tool_use", stream=True)
        if n == 2:
            seen["low"] = results[0]["data"]
            names = ", ".join(p["name"] for p in results[0]["data"]["items"])
            return fc.respond([fc.text(f"{len(results[0]['data']['items'])} products are low: {names}.")], stream=True)
        if n == 3:  # follow-up "which of them sold the most?" - the earlier turn is in the history
            seen["history"] = body["messages"]
            return fc.respond([fc.tool_use("get_top_products", {"date_from": str(TODAY), "date_to": str(TODAY), "sort_by": "units"})], "tool_use", stream=True)
        top = results[0]["data"]["items"][0]
        return fc.respond([fc.text(f"Of those, {top['name']} sold the most today: {top['units_sold']} units, {fc.inr(top['net_sales'])}.")], stream=True)

    install(reply)
    before = {t: db.query(t).count() for t in (models.Bill, models.Product, models.StockMovement, models.Complaint, models.ReturnRequest)}
    first = ask(s["manager"], "Which products are low in stok?", page="inventory")
    assert [e for e, _ in first][:2] == ["conversation", "status"] and first[1][1]["text"] == "Searching products"
    assert answer_of(first) == "2 products are low: Milk 1L, Rice 5kg." and first[-1][1]["data_used"] == ["Searching products"]
    sent = rec.requests[0]["body"]
    context = sent["messages"][-1]["content"][0]["text"]
    assert sent["system"] == A.SYSTEM and {t["name"] for t in sent["tools"]} == offered(db, "manager")
    assert "Current page: Inventory (products)" in context and "My role: Store Manager" in context
    assert f"today = {TODAY} to {TODAY}" in context and "this year = " in context and "last month = " in context
    assert "Not available to me (answer with the permission message): Accounts; Staff accounts, roles and page access" in context

    cid = first[0][1]["id"]
    second = ask(s["manager"], "Which one has the highest sales?", cid, page="inventory")
    assert [m["role"] for m in seen["history"]] == ["user", "assistant", "user"]
    assert seen["history"][1]["content"] == "2 products are low: Milk 1L, Rice 5kg."
    assert answer_of(second) == "Of those, Milk 1L sold the most today: 2 units, ₹123.15." and "Note:" not in answer_of(second)
    detail = s["manager"].get(f"/api/ai/assistant/conversations/{cid}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail["title"] == "Which products are low in stok?"
    after = {t: db.query(t).count() for t in before}
    assert after == before  # asking never changes business records


def test_unauthorised_question_gets_the_permission_message(books, claude, db):
    install, rec = claude

    def reply(body, n):
        if n == 1:  # a model that tries anyway
            return fc.respond([fc.tool_use("get_financial_summary", {"date_from": str(TODAY), "date_to": str(TODAY)})], "tool_use", stream=True)
        result = fc.last_tool_results(body)[0]
        assert result["is_error"] and result["data"]["error"] == "permission_denied"
        return fc.respond([fc.text(result["data"]["message"])], stream=True)

    install(reply)
    evts = ask(books["cashier"], "What is our net profit this month?", page="billing")
    assert answer_of(evts) == A.PERMISSION_MESSAGE and evts[-1][0] == "done"
    sent = rec.requests[0]["body"]
    assert not FINANCE & {t["name"] for t in sent["tools"]} and not SALES & {t["name"] for t in sent["tools"]}
    assert "Not available to me" in sent["messages"][-1]["content"][0]["text"]
    assert "₹" not in json.dumps(rec.requests[1]["body"]["messages"][-1])  # no restricted figure ever reached the model


def test_an_invented_amount_is_flagged_in_the_answer(books, claude, db):
    install, _ = claude

    def reply(body, n):
        if n == 1:
            return fc.respond([fc.tool_use("get_business_overview", {"period": "today"})], "tool_use", stream=True)
        return fc.respond([fc.text("Today's sales were ₹709.00, about ₹9,999.00 above normal.")], stream=True)

    install(reply)
    evts = ask(books["owner"], "Give me today's business summary.")
    text = answer_of(evts)
    assert text.startswith("Today's sales were ₹709.00") and "could not match ₹9,999.00" in text and "₹709.00 to" not in text
    stored = db.query(models.AIMessage).filter_by(role="assistant").one()
    assert stored.content == text and stored.status == "ok"


def test_info_greeting_and_suggestions_follow_role_and_page(books, db, login):
    login("manager")
    cash = books["cashier"].get("/api/ai/assistant/info?page=billing").json()
    assert cash["role"] == "Cashier" and "sales and revenue" not in cash["greeting"].lower()
    assert "Which payment method is used most this month?" not in cash["suggestions"]  # needs sales access
    assert cash["suggestions"][0] == "How many bills were generated today?" and len(cash["suggestions"]) == 6
    acc = books["acc"].get("/api/ai/assistant/info?page=accounts").json()
    assert acc["suggestions"][:2] == ["What is our net profit this month?", "Which expense category costs the most this month?"]
    assert {a["key"] for a in acc["areas"]} == {"overview", "sales", "finance", "bills", "customers", "notifications",
                                                "vendors", "damage", "locations"}
    assert acc["calendar"]["today"]["date_from"] == TODAY.isoformat()
    assert books["owner"].get("/api/ai/assistant/info?page=nowhere").status_code == 422
    assert books["owner"].post("/api/ai/assistant/ask", json={"question": "hi there", "page": "nowhere"}).status_code == 422


def test_conversations_are_managed_and_private(books, claude, db, login):
    install, _ = claude
    install(lambda body, n: fc.respond([fc.text("Hello! Ask me about the shop.")], stream=True))
    owner = books["owner"]
    cid = owner.post("/api/ai/assistant/conversations").json()["id"]
    assert owner.post("/api/ai/assistant/conversations").json()["id"] == cid  # an empty chat is reused
    ask(owner, "hello there", cid)
    assert owner.get("/api/ai/assistant/conversations").json()[0] | {"updated_at": None, "created_at": None} == \
        {"id": cid, "title": "hello there", "messages": 2, "updated_at": None, "created_at": None}
    assert owner.patch(f"/api/ai/assistant/conversations/{cid}", json={"title": "  Morning   check "}).json()["title"] == "Morning check"
    other = books["cashier"]
    for call in (lambda: other.get(f"/api/ai/assistant/conversations/{cid}"),
                 lambda: other.patch(f"/api/ai/assistant/conversations/{cid}", json={"title": "x"}),
                 lambda: other.delete(f"/api/ai/assistant/conversations/{cid}/messages"),
                 lambda: other.delete(f"/api/ai/assistant/conversations/{cid}"),
                 lambda: other.post("/api/ai/assistant/ask", json={"question": "continue", "conversation_id": cid})):
        assert call().status_code == 404
    # the other assistants' threads are separate
    fin_id = books["acc"].post("/api/ai/finance/conversations").json()["id"]
    assert books["acc"].get(f"/api/ai/assistant/conversations/{fin_id}").status_code == 404
    assert owner.delete(f"/api/ai/assistant/conversations/{cid}/messages").status_code == 204
    assert owner.get(f"/api/ai/assistant/conversations/{cid}").json()["messages"] == []
    assert owner.delete(f"/api/ai/assistant/conversations/{cid}").status_code == 204
    assert owner.get(f"/api/ai/assistant/conversations/{cid}").status_code == 404
    assert db.query(models.AIMessage).filter_by(conversation_id=cid).count() == 0
    assert login("manager").get("/api/ai/assistant/conversations").json() == []


def test_provider_failure_missing_key_and_sign_in(books, claude, db, client, monkeypatch):
    install, _ = claude
    install(lambda b, n: httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}))
    evts = ask(books["owner"], "What are today's total sales?")
    assert evts[-1][0] == "error" and "AI service" in evts[-1][1]["message"]
    assert db.query(models.AIMessage).filter_by(role="assistant", status="error").count() == 1
    install(lambda b, n: httpx.Response(429, json={"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}))
    assert "busy" in ask(books["owner"], "What are today's total sales?")[-1][1]["message"]
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert books["owner"].get("/api/ai/assistant/info").json()["configured"] is False
    evts = ask(books["owner"], "What are today's total sales?")  # built-in answer, clearly labelled
    assert evts[-1][0] == "done" and evts[-1][1]["builtin"] is True
    assert answer_of(evts).startswith("Sales for ") and "ANTHROPIC" not in answer_of(evts)
    assert client.get("/api/ai/assistant/info").status_code == 401
    assert client.post("/api/ai/assistant/ask", json={"question": "hello"}).status_code == 401


def test_greeting_and_capabilities_are_answered_by_the_model(books, claude, db):
    """'Hi' and 'What can you do?' go to the AI like any message (no lookup needed); the instructions ask for a friendly
    introduction limited to the areas this user may access, which are listed in the message."""
    install, rec = claude
    install(lambda body, n: fc.respond([fc.text("Hello! I'm GROZIA AI Assistant. How can I help you today?")], stream=True))
    evts = ask(books["cashier"], "Hi", page="billing")
    assert answer_of(evts) == "Hello! I'm GROZIA AI Assistant. How can I help you today?" and evts[-1][0] == "done"
    sent = rec.requests[0]["body"]
    assert "Reply to greetings" in sent["system"] and "what can you do?" in sent["system"]
    context = sent["messages"][-1]["content"][0]["text"]
    assert "Areas I may access:" in context and "Product catalogue" in context and "Accounts:" not in context.split("Not available")[0]
    assert db.query(models.AIMessage).filter_by(role="assistant", status="ok").count() == 1
