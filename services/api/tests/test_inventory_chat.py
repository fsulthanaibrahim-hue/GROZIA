"""The inventory side of the GROZIA AI Assistant on data shaped like the shop's live records: three counted products
(reorder level 10), two bills on one day and a refunded, restocked return. Checks every product is analysed, sold
quantities (refunds netted, no double counting), the stock ledger, honest 'not enough history' answers, the comparison
lookup, Owner/Manager access and the AI configuration check."""
from datetime import timedelta

import pytest

from app.services import ai
from app.services import ai_assistant as A
from app.services import inventory_data as inv
from app import models
from tests import fake_claude as fc
from tests.conftest import TODAY
from tests.test_finance_insights import events


def run(db, email, name, args=None):
    db.expire_all()
    result, _label, err = A.run_tool(db, A.access_for(db, {"sub": email}), name, args or {})
    return result, err


@pytest.fixture
def shop(db, login):
    biscuit = models.Product(name="Biscuit", category="Bakery", price=20, reorder_level=10)
    cake = models.Product(name="Cake", category="Bakery", price=100, reorder_level=10)
    chips = models.Product(name="Chips", category="Snacks", price=100, reorder_level=10)
    db.add_all([biscuit, cake, chips])
    db.commit()
    owner, manager, cashier, acc = login("owner"), login("manager"), login("cashier"), login("accountant")
    for p, qty in ((biscuit, 5), (cake, 8), (chips, 10)):
        assert owner.post(f"/api/inventory/products/{p.id}/stock", json={"kind": "count", "quantity": qty}).status_code == 200

    def bill(items):
        r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                       "amount_tendered": 1000, "items": items})
        assert r.status_code == 200, r.text
        return r.json()["bill"]

    bill([{"product_id": cake.id, "quantity": 2}, {"product_id": chips.id, "quantity": 1}])
    b2 = bill([{"product_id": chips.id, "quantity": 1}, {"product_id": biscuit.id, "quantity": 1}])
    line = next(l for l in cashier.get(f"/api/returns/bills/{b2['id']}").json()["lines"] if l["name"] == "Biscuit")
    rid = cashier.post("/api/returns", json={"bill_id": b2["id"], "bill_item_id": line["bill_item_id"], "quantity": 1,
                                             "reason": "damaged", "item_condition": "resellable"}).json()["id"]
    assert manager.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert cashier.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    return {"owner": owner, "manager": manager, "cashier": cashier, "acc": acc}


def test_every_product_is_analysed_with_its_real_stock_and_sales(shop, db):
    products = shop["owner"].get("/api/products").json()
    assert sorted((p["name"], p["stock_quantity"]) for p in products) == [("Biscuit", 5), ("Cake", 6), ("Chips", 8)]  # sales deducted, return restocked
    db.expire_all()  # the API recorded stock and sales through its own sessions
    rows, facts = inv.analyse(db, 30)
    assert [r.name for r in rows] == ["Biscuit", "Cake", "Chips"] and facts["shop_history_days"] == 1
    health = inv.health(rows, facts)
    assert (health["total_products"], health["low_stock"], health["out_of_stock"], health["not_recorded"], health["forecast_available"]) == (3, 3, 0, 0, 0)
    page = shop["manager"].get("/api/inventory/insights").json()
    assert page["health"]["total_products"] == 3  # the page and the analysis agree; no product is dropped
    # the Bakery filter is the only way the page shows two products
    assert shop["manager"].get("/api/inventory/insights?category=Bakery").json()["health"]["total_products"] == 2
    # units sold, netting the refunded Biscuit; one row per bill line, so Chips (on two bills) is counted once per unit
    sold, err = run(db, "manager@test.local", "get_product_sales", {"date_from": str(TODAY), "date_to": str(TODAY)})
    got = {i["name"]: (i["units_sold"], i["units_returned"], i["net_units"], i["bills"]) for i in sold["period"]["items"]}
    assert not err and got == {"Cake": (2, 0, 2, 1), "Chips": (2, 0, 2, 2), "Biscuit": (1, 1, 0, 1)}
    assert sold["period"]["products_with_sales"] == 3 and sold["period"]["total_net_units"] == 4
    units_on_bills = db.query(models.BillItem).with_entities(models.BillItem.quantity).all()
    assert sum(q for (q,) in units_on_bills) == sum(v[0] for v in got.values())


def test_follow_up_lookups_answer_from_records(shop, db):
    one, _ = run(db, "owner@test.local", "get_product_sales", {"product": "biscuit", "date_from": str(TODAY.replace(day=1)), "date_to": str(TODAY)})
    assert one["matched_products"] == ["Biscuit"] and one["period"]["items"][0]["net_units"] == 0
    typo, _ = run(db, "owner@test.local", "get_product_sales", {"product": "Biscit", "date_from": str(TODAY), "date_to": str(TODAY)})
    assert typo["did_you_mean"] == ["Biscuit"]
    stock, _ = run(db, "manager@test.local", "search_products", {"query": "Biscuit"})
    assert (stock["items"][0]["stock_on_hand"], stock["items"][0]["reorder_level"]) == (5, 10)
    bakery, _ = run(db, "manager@test.local", "search_products", {"category": "Bakery"})
    assert [p["name"] for p in bakery["items"]] == ["Biscuit", "Cake"]
    lowest, _ = run(db, "manager@test.local", "search_products", {"sort_by": "stock_low", "limit": 1})
    assert lowest["items"][0]["name"] == "Biscuit"
    # comparison over two periods: nothing was sold before today, so the change is reported as not comparable
    week_ago = TODAY - timedelta(days=7)
    cmp, err = run(db, "owner@test.local", "get_product_sales", {"date_from": str(TODAY), "date_to": str(TODAY),
                                                                 "compare_from": str(week_ago), "compare_to": str(week_ago)})
    assert not err and {c["name"]: (c["now"], c["before"], c["change_pct"]) for c in cmp["change_in_net_units"]}["Cake"] == (2, 0, None)
    bad, err = run(db, "owner@test.local", "get_product_sales", {"date_from": str(TODAY), "date_to": str(TODAY), "compare_from": str(TODAY)})
    assert err and "compare_to" in str(bad)
    # the stock ledger: three counts, three sale lines and the restocked return, all today
    moves, _ = run(db, "manager@test.local", "get_stock_movements", {})
    assert moves["by_type"] == {"count": 3, "sale": 4, "return": 1}
    biscuit, _ = run(db, "manager@test.local", "get_stock_movements", {"product": "Biscuit"})
    assert [(m["type"], m["change"], m["stock_after"]) for m in biscuit["items"]] == [
        ("returned to stock (refund paid)", 1, 5), ("sold at the till", -1, 4), ("stock count", 5, 5)]


def test_not_enough_history_is_reported_not_invented(shop, db):
    why, _ = run(db, "manager@test.local", "explain_product", {"name": "Biscuit"})
    m = why["matches"][0]
    assert m["stock_out"]["risk"] == "high" and m["stock_out"]["days_until_stockout"] is None
    assert "not enough sales history" in m["stock_out"]["reason"]
    week, _ = run(db, "owner@test.local", "get_stockout_risks", {"within_days": 7})
    assert week["matching"] == 0 and [i["name"] for i in week["at_risk_without_prediction"]] == ["Biscuit", "Cake", "Chips"]
    short, _ = run(db, "owner@test.local", "get_demand_forecast", {"trend": "insufficient"})
    assert short["matching"] == 3 and short["totals"]["products_forecast"] == 0
    assert all(i["forecast_7_days"] is None for i in short["items"])
    reorder, _ = run(db, "owner@test.local", "get_reorder_suggestions", {})
    assert reorder["matching"] == 3 and all(i["suggested_quantity"] is None and i["completeness"] == "incomplete" for i in reorder["items"])
    assert any("lead time" in n.lower() for n in reorder["data_notes"])


def test_owner_and_manager_get_the_inventory_chatbot_others_do_not(shop, db):
    owner, manager = (A.tool_defs(A.access_for(db, {"sub": e})) for e in ("owner@test.local", "manager@test.local"))
    need = {"get_stock_health", "get_stockout_risks", "get_reorder_suggestions", "get_demand_forecast", "explain_product",
            "get_stock_movements", "get_product_sales", "search_products"}
    assert need <= {t["name"] for t in owner} and need <= {t["name"] for t in manager}
    for email, tool in (("cashier@test.local", "get_stockout_risks"), ("cashier@test.local", "get_product_sales"),
                        ("accountant@test.local", "get_stock_movements"), ("accountant@test.local", "get_stock_health")):
        res, err = run(db, email, tool, {"date_from": str(TODAY), "date_to": str(TODAY)})
        assert err and res["error"] == "permission_denied", (email, tool)
    # the Inventory analysis pages keep their own rule: not for Cashiers
    assert shop["cashier"].get("/api/inventory/insights").status_code == 403


def test_inventory_conversation_with_follow_up(shop, claude, db):
    install, rec = claude

    def reply(body, n):
        res = fc.last_tool_results(body)
        if n == 1:
            return fc.respond([fc.tool_use("search_products", {"stock": "low"})], "tool_use", stream=True)
        if n == 2:
            return fc.respond([fc.text("Below reorder level: " + ", ".join(f"{i['name']} ({i['stock_on_hand']} of {i['reorder_level']})"
                                                                            for i in res[0]["data"]["items"]) + ".")], stream=True)
        if n == 3:
            return fc.respond([fc.tool_use("get_product_sales", {"product": "Biscuit", "date_from": str(TODAY.replace(day=1)), "date_to": str(TODAY)})],
                              "tool_use", stream=True)
        i = res[0]["data"]["period"]["items"][0]
        return fc.respond([fc.text(f"This month {i['name']} sold {i['units_sold']}, {i['units_returned']} came back: {i['net_units']} net.")], stream=True)

    install(reply)
    first = events(shop["manager"].post("/api/ai/assistant/ask", json={"question": "Which products are low in stock?", "page": "inventory"}))
    assert "".join(d["delta"] for e, d in first if e == "text") == "Below reorder level: Biscuit (5 of 10), Cake (6 of 10), Chips (8 of 10)."
    cid = first[0][1]["id"]
    second = events(shop["manager"].post("/api/ai/assistant/ask", json={"question": "How many Biscuits were sold this month?",
                                                                         "conversation_id": cid, "page": "inventory"}))
    assert "".join(d["delta"] for e, d in second if e == "text") == "This month Biscuit sold 1, 1 came back: 0 net."
    assert rec.requests[2]["body"]["messages"][1]["content"].startswith("Below reorder level")  # the follow-up carried the history
    assert "Current page: Inventory (products)" in rec.requests[0]["body"]["messages"][-1]["content"][0]["text"]
    assert shop["owner"].get(f"/api/ai/assistant/conversations/{cid}").status_code == 404  # private to the Manager


def test_ai_configuration_check(monkeypatch, login):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert "not set" in ai.config_problem()
    info = login("manager").get("/api/ai/assistant/info?page=inventory").json()
    assert info["configured"] is False and "not set" in info["setup_problem"] and "ANTHROPIC" not in str(info.get("model"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "my-key")
    assert "does not look like" in ai.config_problem()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-" + "x" * 60)
    assert ai.config_problem() is None


def test_blank_base_url_falls_back_to_anthropic(monkeypatch):
    """A blank ANTHROPIC_BASE_URL= line must not turn every question into 'cannot reach the AI service'."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-" + "x" * 60)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "")
    assert str(ai.make_client().base_url).rstrip("/") == "https://api.anthropic.com"
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:8199")
    assert str(ai.make_client().base_url).rstrip("/") == "http://127.0.0.1:8199"
