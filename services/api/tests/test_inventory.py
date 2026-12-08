"""Stock tracking and the AI Inventory Assistant: the ledger, the calculations (checked against hand-worked figures),
the API with its filters and permissions, and the assistant through the real SDK against a stand-in transport."""
import json
import uuid
from datetime import timedelta
from decimal import Decimal

import anthropic
import httpx2 as httpx
import pytest

from app.services import ai
from app.services import finance
from app.services import inventory_data as inv
from app import models
from tests import fake_claude as fc

TODAY = finance.today_ist()


def at(day, hour=11):
    return finance.day_start(day) + timedelta(hours=hour)


def sell(db, product, qty, days_ago, status="paid"):
    """A bill for `qty` units, dated `days_ago` days back (direct insert, so the date is exact)."""
    cust = db.query(models.Customer).filter_by(phone="9876543210").first()
    if cust is None:
        cust = models.Customer(name="Priya", phone="9876543210", credit_limit=0)
        db.add(cust)
        db.flush()
    total = Decimal(str(product.price)) * qty
    b = models.Bill(customer_id=cust.id, cashier_email="cashier@test.local", subtotal=total, discount_total=0, bill_discount=0,
                    total=total, payment_method="cash", payment_status=status, created_at=at(TODAY - timedelta(days=days_ago)))
    b.items.append(models.BillItem(product_id=product.id, product_name=product.name, unit_price=product.price, quantity=qty,
                                   discount=0, line_total=total))
    db.add(b)
    return b


@pytest.fixture
def store(db):
    """Hand-worked shop, 30-day window (day 0 = today):
      Milk   Dairy, reorder 5, lead 3, stock 5; 2/day every day         -> 2.0/day, 2.5 days left: critical, reorder 29
      Bread  Bakery, stock 100, no lead time; 2/day in the last 15 days -> 0.6x2 + 0.4x0 = 1.2/day, increasing
      Butter Dairy, reorder 2, stock 400; 2/day only in the older 15    -> 0.8/day, decreasing, 500 days of stock: excess
      Soap   Household, reorder 5, stock 50, never sold (60 days old)   -> excess, dead-stock risk
      Tea    Beverages, reorder 10, stock 2, added 3 days ago, 1/day    -> too new to forecast; low; incomplete reorder
      Rice   Grocery, never counted; 1 unit on days 1,3,5,7,9           -> 0.2/day, increasing, stock "not recorded"
      Oil    Grocery, reorder 3, stock 0, never sold                    -> out of stock, incomplete reorder
    Plus noise that must not count: an unpaid 50-unit Milk bill, and a removed product."""
    old = at(TODAY - timedelta(days=60))
    P = models.Product
    p = {
        "milk": P(name="Milk 1L", category="Dairy", price=60, reorder_level=5, lead_time_days=3, stock_quantity=5, created_at=old),
        "bread": P(name="Bread", category="Bakery", price=45, reorder_level=0, stock_quantity=100, created_at=old),
        "butter": P(name="Butter", category="Dairy", price=55, reorder_level=2, stock_quantity=400, created_at=old),
        "soap": P(name="Soap", category="Household", price=40, reorder_level=5, stock_quantity=50, created_at=old),
        "tea": P(name="Green Tea", category="Beverages", price=150, reorder_level=10, stock_quantity=2,
                 created_at=at(TODAY - timedelta(days=2))),
        "rice": P(name="Rice 5kg", category="Grocery", price=549, reorder_level=10, created_at=old),
        "oil": P(name="Sunflower Oil", category="Grocery", price=180, reorder_level=3, stock_quantity=0, created_at=old),
        "gone": P(name="Old Biscuit", category="Bakery", price=10, stock_quantity=0, created_at=old, is_active=False),
    }
    db.add_all(p.values())
    db.flush()
    for d in range(30):
        sell(db, p["milk"], 2, d)
        if d < 15:
            sell(db, p["bread"], 2, d)
        else:
            sell(db, p["butter"], 2, d)
    for d in range(3):
        sell(db, p["tea"], 1, d)
    for d in (1, 3, 5, 7, 9):
        sell(db, p["rice"], 1, d)
    sell(db, p["milk"], 50, 0, status="pending")  # not paid: not demand
    db.commit()
    return {k: v.id for k, v in p.items()}


def rows_by_name(db, **kw):
    rows, facts = inv.analyse(db, 30, today=TODAY, **kw)
    return {r.name: r for r in rows}, rows, facts


# ------------------------------------------------------------------ calculations

def test_demand_rates_trends_and_confidence(store, db):
    by, rows, _ = rows_by_name(db)
    assert "Old Biscuit" not in by  # removed from sale: not analysed
    m = by["Milk 1L"]
    assert (m.observed_days, m.units, m.selling_days, m.rate, m.trend, m.confidence) == (30, 60, 30, 2.0, "stable", "high")
    assert by["Bread"].rate == pytest.approx(1.2) and by["Bread"].trend == "increasing"
    assert by["Butter"].rate == pytest.approx(0.8) and by["Butter"].trend == "decreasing"
    assert by["Rice 5kg"].rate == pytest.approx(0.2) and by["Rice 5kg"].trend == "increasing"
    assert (by["Soap"].units, by["Soap"].rate, by["Soap"].confidence) == (0, 0.0, "low")
    tea = by["Green Tea"]
    assert (tea.observed_days, tea.units, tea.confidence, tea.rate) == (3, 3, "insufficient", None)


def test_stock_health_counts(store, db):
    _, rows, facts = rows_by_name(db)
    h = inv.health(rows, facts)
    assert {k: h[k] for k in ("total_products", "out_of_stock", "low_stock", "sufficient", "excess", "not_recorded", "declining_demand")} == \
        {"total_products": 7, "out_of_stock": 1, "low_stock": 2, "sufficient": 1, "excess": 2, "not_recorded": 1, "declining_demand": 1}
    assert {r.name: r.status for r in rows} == {"Milk 1L": "low", "Green Tea": "low", "Sunflower Oil": "out", "Bread": "sufficient",
                                               "Butter": "excess", "Soap": "excess", "Rice 5kg": "not_recorded"}


def test_stockout_predictions_and_risk(store, db):
    _, rows, _ = rows_by_name(db)
    out = inv.stockout(rows)
    assert [r["name"] for r in out] == ["Sunflower Oil", "Milk 1L", "Green Tea", "Bread", "Butter", "Soap"]
    milk = out[1]
    assert (milk["average_daily_sales"], milk["days_until_stockout"], milk["stockout_date"], milk["risk"], milk["lead_time_assumed"]) == \
        (2.0, 2.5, (TODAY + timedelta(days=2)).isoformat(), "critical", False)
    tea = out[2]
    assert (tea["risk"], tea["days_until_stockout"], tea["stockout_date"]) == ("high", None, None)
    assert "not enough sales history" in tea["reason"]
    assert (out[3]["risk"], out[3]["days_until_stockout"], out[3]["lead_time_days"], out[3]["lead_time_assumed"]) == ("low", 83.3, 7, True)
    assert out[5]["risk"] is None and "No sales" in out[5]["reason"]
    assert [r["name"] for r in inv.stockout(rows, "at_risk")] == ["Sunflower Oil", "Milk 1L", "Green Tea"]
    assert [r["name"] for r in inv.stockout(rows, "low")] == ["Bread", "Butter"]


def test_reorder_suggestions(store, db):
    _, rows, _ = rows_by_name(db)
    sug = inv.reorder(rows)
    assert [s["name"] for s in sug] == ["Milk 1L", "Sunflower Oil", "Green Tea"]
    milk = sug[0]
    # rate 2/day, lead 3, no variation -> safety 0; reorder point max(6, 5) = 6; target 2 x (3 + 14) = 34; 34 - 5 on hand
    assert (milk["suggested_quantity"], milk["reorder_point"], milk["safety_stock"], milk["coverage_after_days"], milk["completeness"],
            milk["confidence"]) == (29, 6, 0, 17.0, "complete", "high")
    for s in sug[1:]:  # no demand data to size an order from: no quantity is made up
        assert s["suggested_quantity"] is None and s["completeness"] == "incomplete" and "Decide the quantity manually" in s["reason"]
    assert "assumed 7 days" in sug[2]["assumptions"][0]


def test_safety_stock_uses_demand_variation(db):
    """4 units every other day: std. dev. 2 -> safety ceil(1.65 x 2 x sqrt(4)) = 7. Rate = 0.6 x 32/15 + 0.4 x 28/15 = 2.0267/day;
    reorder point ceil(2.0267 x 4 + 7) = 16; order up to 2.0267 x (4 + 14) + 7 = 43.48 -> 38 more than the 6 on hand."""
    p = models.Product(name="Curd", category="Dairy", price=30, reorder_level=0, lead_time_days=4, stock_quantity=6,
                       created_at=at(TODAY - timedelta(days=90)))
    db.add(p)
    db.flush()
    for d in range(0, 30, 2):
        sell(db, p, 4, d)
    db.commit()
    rows, _ = inv.analyse(db, 30, today=TODAY)
    s = inv.reorder_row(rows[0])
    assert (round(rows[0].rate, 4), s["safety_stock"], s["reorder_point"], s["suggested_quantity"]) == (2.0267, 7, 16, 38)


def test_out_of_stock_sales_dip_is_not_called_falling_demand(db):
    """Sold 2/day until it ran out 5 days ago: the dip is the stock-out, so the suggestion must not say 'order less'."""
    p = models.Product(name="Atta", category="Grocery", price=289, reorder_level=4, lead_time_days=3, stock_quantity=0,
                       created_at=at(TODAY - timedelta(days=90)))
    db.add(p)
    db.flush()
    for d in range(5, 30):
        sell(db, p, 2, d)
    db.commit()
    rows, _ = inv.analyse(db, 30, today=TODAY)
    s = inv.reorder_row(rows[0])
    assert rows[0].trend == "decreasing" and "order less" not in s["reason"] and "ran out of stock" in s["reason"]
    assert inv.slow_moving(rows, 30, TODAY)[0] == []  # and it is not called slow-moving either


def test_slow_moving_never_flags_new_products(store, db):
    _, rows, _ = rows_by_name(db)
    slow, too_new = inv.slow_moving(rows, 30, TODAY)
    assert [(s["name"], s["flags"]) for s in slow] == [("Soap", ["no_sales", "dead_stock_risk"]), ("Butter", ["excess_stock"])]
    assert too_new == 1  # Green Tea: 3 days old
    assert "no sale for 60 days" in slow[0]["reason"] and slow[0]["last_sold"] is None


def test_demand_forecast(store, db):
    _, rows, _ = rows_by_name(db)
    items, totals = inv.forecast(rows)
    assert totals == {"products_forecast": 6, "products_unavailable": 1, "units_next_7_days": 29.4, "units_next_30_days": 126.0,
                      "increasing": 2, "decreasing": 1, "stable": 1}
    milk = next(i for i in items if i["name"] == "Milk 1L")
    assert (milk["forecast_7_days"], milk["forecast_30_days"]) == (14.0, 60.0)
    tea = next(i for i in items if i["name"] == "Green Tea")
    assert tea["forecast_7_days"] is None and "3 of 7 days" in tea["note"]
    assert [i["name"] for i in inv.forecast(rows, "increasing")[0]] == ["Bread", "Rice 5kg"]


def test_empty_shop_invents_nothing(db):
    db.add(models.Product(name="Salt", category="Grocery", price=20))
    db.commit()
    rows, facts = inv.analyse(db, 30, today=TODAY)
    h = inv.health(rows, facts)
    assert (h["total_products"], h["not_recorded"], h["forecast_available"], facts["shop_history_days"]) == (1, 1, 0, 0)
    assert inv.stockout(rows) == [] and inv.reorder(rows) == [] and inv.slow_moving(rows, 30, TODAY) == ([], 1)
    assert any("No paid bills yet" in n for n in inv.data_notes(rows, facts))


# ------------------------------------------------------------------ the stock ledger

def test_stock_entries_and_validation(db, login):
    milk = models.Product(name="Milk 1L", category="Dairy", price=60, reorder_level=5)
    db.add(milk)
    db.commit()
    mgr = login("manager")
    url = f"/api/inventory/products/{milk.id}/stock"
    assert mgr.post(url, json={"kind": "received", "unit_cost": 10, "quantity": 5}).status_code == 409  # count it first
    r = mgr.post(url, json={"kind": "count", "quantity": 20})
    assert r.status_code == 200 and r.json()["stock_quantity"] == 20
    assert mgr.post(url, json={"kind": "count", "quantity": 18}).status_code == 422  # recount that differs needs a reason
    rid = str(uuid.uuid4())
    for _ in range(2):  # a double-click is saved once
        r = mgr.post(url, json={"kind": "received", "unit_cost": 10, "quantity": 12, "reference": "INV-77", "client_request_id": rid})
    assert r.json()["stock_quantity"] == 32 and r.json()["replayed"] is True
    assert mgr.post(url, json={"kind": "adjustment", "quantity": -2}).status_code == 422  # reason required
    assert mgr.post(url, json={"kind": "adjustment", "quantity": -40, "reason": "Expired"}).status_code == 409  # below zero
    assert mgr.post(url, json={"kind": "adjustment", "quantity": -2, "reason": "Expired"}).json()["stock_quantity"] == 30
    assert mgr.post(url, json={"kind": "count", "quantity": -1}).status_code == 422
    hist = mgr.get(url).json()
    assert [m["type"] for m in hist["items"]] == ["adjustment", "received", "count"]
    assert (hist["items"][1]["reference"], hist["items"][2]["reason"], hist["product"]["stock_quantity"]) == ("INV-77", "Opening stock count", 30)
    assert hist["items"][0]["by"] == "manager@test.local"
    assert db.query(models.AuditLog).filter(models.AuditLog.action.like("STOCK_%")).count() == 3
    cashier = login("cashier")
    assert cashier.post(url, json={"kind": "count", "quantity": 1}).status_code == 403
    assert cashier.get(url).status_code == 200  # Cashiers can see stock
    assert login("accountant").get(url).status_code == 403
    assert mgr.post("/api/inventory/products/999/stock", json={"kind": "count", "quantity": 1}).status_code == 404
    # The product form cannot change stock
    owner = login("owner")
    body = {"name": "Milk 1L", "category": "Dairy", "price": 60, "reorder_level": 5, "lead_time_days": 2, "stock_quantity": 999}
    assert owner.put(f"/api/products/{milk.id}", json=body).json()["stock_quantity"] == 30
    assert owner.put(f"/api/products/{milk.id}", json={**body, "lead_time_days": 400}).status_code == 422


def test_sales_and_refunded_returns_move_stock(db, login):
    milk = models.Product(name="Milk 1L", category="Dairy", price=60, reorder_level=5)
    rice = models.Product(name="Rice 5kg", category="Grocery", price=549)  # never counted
    db.add_all([milk, rice])
    db.commit()
    mgr, cashier = login("manager"), login("cashier")
    mgr.post(f"/api/inventory/products/{milk.id}/stock", json={"kind": "count", "quantity": 10})
    bill = cashier.post("/api/billing/checkout", json={
        "customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash", "amount_tendered": 2000,
        "items": [{"product_id": milk.id, "quantity": 3}, {"product_id": rice.id, "quantity": 1}]}).json()["bill"]
    db.expire_all()
    assert db.get(models.Product, milk.id).stock_quantity == 7
    assert db.get(models.Product, rice.id).stock_quantity is None  # uncounted products are left alone
    sale = db.query(models.StockMovement).filter_by(movement_type="sale").one()
    assert (sale.quantity_change, sale.quantity_after, sale.bill_id) == (-3, 7, bill["id"])

    line = next(l for l in cashier.get(f"/api/returns/bills/{bill['id']}").json()["lines"] if l["name"] == "Milk 1L")
    ok = cashier.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": line["bill_item_id"], "quantity": 1,
                                            "reason": "wrong_item", "item_condition": "resellable"}).json()["id"]
    bad = cashier.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": line["bill_item_id"], "quantity": 1,
                                             "reason": "damaged", "item_condition": "damaged"}).json()["id"]
    for rid in (ok, bad):
        mgr.post(f"/api/returns/{rid}/approve", json={})
    db.expire_all()
    assert db.get(models.Product, milk.id).stock_quantity == 7  # approved, but not back until the refund is paid
    for rid in (ok, bad):
        assert cashier.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    db.expire_all()
    assert db.get(models.Product, milk.id).stock_quantity == 8  # the resellable one only
    back = db.query(models.StockMovement).filter_by(movement_type="return").one()
    assert (back.quantity_change, back.return_request_id) == (1, ok)
    rows, _ = inv.analyse(db, 30, today=TODAY)
    assert next(r for r in rows if r.name == "Milk 1L").units == 1  # 3 sold - 2 refunded

    # Selling more than the counted stock is refused; nothing changes
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                    "amount_tendered": 2000, "items": [{"product_id": milk.id, "quantity": 10}]})
    assert r.status_code == 409 and "Milk 1L: only 8 left" in r.json()["detail"]
    db.expire_all()
    assert db.get(models.Product, milk.id).stock_quantity == 8
    # stock already below zero from before that rule is still flagged for a recount
    db.get(models.Product, milk.id).stock_quantity = -2
    db.commit()
    rows, facts = inv.analyse(db, 30, today=TODAY)
    assert any("below zero" in n for n in inv.data_notes(rows, facts))


# ------------------------------------------------------------------ API

def test_insights_api_filters_and_pagination(store, login):
    mgr = login("manager")
    o = mgr.get("/api/inventory/insights").json()
    assert (o["health"]["total_products"], o["health"]["low_stock"], o["forecast_totals"]["units_next_7_days"]) == (7, 2, 29.4)
    assert o["categories"] == ["Bakery", "Beverages", "Dairy", "Grocery", "Household"] and "risk" in o["method"]
    dairy = mgr.get("/api/inventory/insights?category=dairy").json()["health"]
    assert (dairy["total_products"], dairy["excess"], dairy["low_stock"]) == (2, 1, 1)
    s = mgr.get("/api/inventory/insights/stockout?risk=at_risk&page=1&page_size=10").json()
    assert (s["total"], s["pages"], [i["name"] for i in s["items"]]) == (3, 1, ["Sunflower Oil", "Milk 1L", "Green Tea"])
    assert mgr.get("/api/inventory/insights/stockout?page=5&page_size=10").json()["page"] == 1  # clamped
    assert [i["name"] for i in mgr.get("/api/inventory/insights/reorder").json()["items"]] == ["Milk 1L", "Sunflower Oil", "Green Tea"]
    slow = mgr.get("/api/inventory/insights/slow-moving").json()
    assert ([i["name"] for i in slow["items"]], slow["too_new_to_judge"]) == (["Soap", "Butter"], 1)
    f = mgr.get("/api/inventory/insights/forecast?trend=decreasing").json()
    assert [i["name"] for i in f["items"]] == ["Butter"] and f["totals"]["decreasing"] == 1
    assert mgr.get("/api/inventory/insights/forecast?window_days=60").json()["totals"]["products_forecast"] == 6
    assert mgr.get("/api/inventory/insights?window_days=45").status_code == 422
    assert mgr.get("/api/inventory/insights/stockout?risk=extreme").status_code == 422
    assert mgr.get("/api/inventory/insights/forecast?page=1&page_size=7").status_code == 422


def test_who_can_use_the_inventory_assistant(store, login, client):
    assert login("owner").get("/api/inventory/insights").status_code == 200
    for who in ("cashier", "accountant"):
        r = login(who).get("/api/inventory/insights/reorder")
        assert r.status_code == 403 and "except Cashiers" in r.json()["detail"]
        assert login(who, f"{who}2@test.local").post("/api/ai/inventory/ask", json={"question": "Which products should I reorder?"}).status_code == 403
    assert client.get("/api/inventory/insights").status_code == 401


def test_dashboard_low_stock_count(store, login):
    assert login("owner").get("/api/dashboard/stats").json()["low_stock"] == 3  # Milk, Green Tea, Sunflower Oil


# ------------------------------------------------------------------ the assistant

@pytest.fixture
def claude(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-TEST-ONLY-not-a-real-key-0000000000000000000000")
    rec = fc.Recorder()

    def install(reply):
        monkeypatch.setattr(ai, "_client", anthropic.AsyncAnthropic(
            api_key="sk-ant-api03-TEST-ONLY-not-a-real-key-0000000000000000000000", base_url="https://claude.test", max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=fc.transport(reply, rec))))
    return install, rec


def events(resp) -> list[tuple[str, dict]]:
    out = []
    for chunk in resp.text.strip().split("\n\n"):
        name = next(l[7:] for l in chunk.splitlines() if l.startswith("event: "))
        out.append((name, json.loads(next(l[6:] for l in chunk.splitlines() if l.startswith("data: ")))))
    return out


def test_assistant_answers_from_the_calculated_figures(store, login, claude, db):
    install, rec = claude
    seen = {}

    def reply(body, n):
        if n == 1:
            return fc.respond([fc.tool_use("get_stockout_risks", {"within_days": 7})], "tool_use", stream=True)
        res = fc.last_tool_results(body)[0]["data"]
        seen.update(res)
        milk = next(i for i in res["items"] if i["name"] == "Milk 1L")
        return fc.respond([fc.text(f"**Milk 1L** runs out in about {milk['days_until_stockout']} days ({milk['stockout_date']}).")], stream=True)

    install(reply)
    mgr = login("manager")
    evts = events(mgr.post("/api/ai/inventory/ask", json={"question": "Which products are likely to run out this week?"}))
    names = [e[0] for e in evts]
    assert names[0] == "conversation" and ("status", {"text": "Predicting stock-outs"}) in evts and names[-1] == "done"
    assert [i["name"] for i in seen["items"]] == ["Sunflower Oil", "Milk 1L"]  # Green Tea has no predicted date
    assert "".join(p["delta"] for e, p in evts if e == "text") == f"**Milk 1L** runs out in about 2.5 days ({TODAY + timedelta(days=2)})."
    first = rec.requests[0]["body"]
    assert "GROZIA Inventory AI" in json.dumps(first["system"])
    assert {t["name"] for t in first["tools"]} == {"get_stock_health", "get_stockout_risks", "get_reorder_suggestions",
                                                    "get_slow_moving", "get_demand_forecast", "explain_product"}
    # its own conversation list, apart from the dashboard assistant's
    assert len(mgr.get("/api/ai/inventory/conversations").json()) == 1 and mgr.get("/api/ai/conversations").json() == []
    conv = db.query(models.AIConversation).one()
    assert conv.topic == "inventory"
    assert mgr.get(f"/api/ai/conversations/{conv.id}").status_code == 404
    assert len(mgr.get(f"/api/ai/inventory/conversations/{conv.id}").json()["messages"]) == 2
    # advisory only: asking changed no stock
    db.expire_all()
    assert db.get(models.Product, store["milk"]).stock_quantity == 5 and db.query(models.StockMovement).count() == 0


def test_why_question_gets_the_inputs_behind_a_figure(store, db):
    from app.services import ai_inventory
    res, label, err = ai_inventory.run_tool(db, "explain_product", {"name": "milk"})
    m = res["matches"][0]
    assert not err and label == "Looking up “milk”"
    assert (m["stock_out"]["risk"], m["reorder"]["suggested_quantity"], m["forecast"]["average_daily_demand"], m["lead_time_days"]) == \
        ("critical", 29, 2.0, 3)
    bad, _, err = ai_inventory.run_tool(db, "get_reorder_suggestions", {"window_days": 45})
    assert err and bad["error"] == "Invalid input"
    assert ai_inventory.run_tool(db, "drop_table", {})[2] is True
    assert ai_inventory.run_tool(db, "explain_product", {"name": "unicorn"})[0]["matches"] == []


def test_assistant_provider_failure_and_missing_key(store, login, claude, db, monkeypatch):
    install, _ = claude
    install(lambda b, n: httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}))
    evts = events(login("manager").post("/api/ai/inventory/ask", json={"question": "Which products should I reorder today?"}))
    assert evts[-1][0] == "error" and "temporary problem" in evts[-1][1]["message"]
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    ev = events(login("owner").post("/api/ai/inventory/ask", json={"question": "Which products should I reorder today?"}))
    assert ev[-1][1]["builtin"] is True and "ANTHROPIC" not in "".join(d["delta"] for e, d in ev if e == "text")
    # the figures still work without AI
    assert login("owner", "owner2@test.local").get("/api/inventory/insights").json()["ai"]["configured"] is False
