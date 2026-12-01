"""The AI Inventory Assistant page summary: overview cards, products that need attention, reorder suggestions only
where sales history allows, and expiry lists from batch records. Read-only, same records as the chat; Owner and
Store Manager only. Plus: staff never see AI setup details."""
from datetime import timedelta

import pytest

from app import models
from tests.conftest import TODAY

URL = "/api/inventory/insights/summary"


@pytest.fixture
def shop(db, login):
    owner = login("owner")
    ids = {}
    for name, reorder, stock in (("Biscuit", 10, 5), ("Cake", 10, 8), ("Chips", 15, 40), ("Milk", 5, 0), ("Rice", 5, None)):
        p = models.Product(name=name, category="Grocery", price=20, reorder_level=reorder)
        db.add(p)
        db.commit()
        ids[name] = p.id
        if stock is not None:
            owner.post(f"/api/inventory/products/{p.id}/stock", json={"kind": "count", "quantity": stock})
    shelf = lambda name, q, no, days: owner.post(f"/api/inventory/products/{ids[name]}/batches",
                                                 json={"quantity": q, "batch_number": no, "expires_on": str(TODAY + timedelta(days=days))})
    assert shelf("Cake", 3, "C-OLD", -2).status_code == 201    # expired
    assert shelf("Chips", 6, "CH-TODAY", 0).status_code == 201  # expires today
    assert shelf("Chips", 4, "CH-SOON", 5).status_code == 201   # within 7 days
    assert shelf("Chips", 20, "CH-LATER", 60).status_code == 201
    return {"owner": owner, "ids": ids}


def test_summary_figures_come_from_the_records(shop, db):
    d = shop["owner"].get(URL).json()
    # Rice was never counted: not low and not out of stock; Biscuit's unbatched units are never "expired"
    assert d["overview"] == {"total_products": 5, "low_stock": 2, "out_of_stock": 1, "expired": 1, "expiring_soon": 1}
    rows = {r["product"]: r for r in d["attention"]}
    assert list(rows) == ["Milk", "Cake", "Chips", "Biscuit"]  # out of stock, expired, expiring, low
    assert rows["Milk"]["actions"] == ["Out of stock – reorder immediately"]
    assert rows["Cake"]["actions"] == ["Expired – remove from sale", "Restock soon"]
    assert rows["Cake"]["expiry"] == {"status": "expired", "date": str(TODAY - timedelta(days=2))}
    assert rows["Chips"]["actions"] == ["Expiring soon – sell first or review stock"] and rows["Chips"]["stock"] == 40
    assert rows["Biscuit"]["expiry"]["status"] == "no_expiry" and rows["Biscuit"]["actions"] == ["Restock soon"]
    e = d["expiry"]
    assert [(b["product"], b["batch_number"], b["units"], b["days"]) for b in e["expired"]] == [("Cake", "C-OLD", 3, -2)]
    assert [b["batch_number"] for b in e["today"]] == ["CH-TODAY"] and [b["batch_number"] for b in e["next_7_days"]] == ["CH-SOON"]
    # no sales history: no invented order quantities, just the plain message
    assert d["reorder"]["items"] == [] and d["reorder"]["message"] == "Not enough sales history to calculate a reliable order quantity yet."
    assert set(d["reorder"]["not_enough_history"]) == {"Biscuit", "Cake", "Milk"}
    # read-only: nothing changed
    db.expire_all()
    assert db.get(models.Product, shop["ids"]["Chips"]).stock_quantity == 40


def test_reorder_quantity_when_sales_history_exists(db, login, monkeypatch):
    from app.services import inventory_data as inv
    owner = login("owner")
    p = models.Product(name="Bread", category="Bakery", price=40, reorder_level=10, lead_time_days=3)
    db.add(p)
    db.commit()
    owner.post(f"/api/inventory/products/{p.id}/stock", json={"kind": "count", "quantity": 6})
    real = inv.analyse

    def with_history(db_, window_days=30, today=None, category=None):  # 30 days of 5 sales a day for Bread
        rows, facts = real(db_, window_days, today=today, category=category)
        for r in rows:
            r.observed_days, r.daily, r.units, r.selling_days = 30, [5] * 30, 150, 30
            r.rate, r.confidence, r.trend = 5.0, "high", "stable"
            inv._stock(r, today or TODAY)
        return rows, facts
    monkeypatch.setattr(inv, "analyse", with_history)
    r = owner.get(URL).json()["reorder"]
    assert r["message"] is None and len(r["items"]) == 1
    item = r["items"][0]
    assert item["product"] == "Bread" and item["stock"] == 6 and item["suggested_quantity"] > 0
    assert item["reason"] == "About 1 day of stock left; sells about 5 pieces a day"


def test_page_follows_permissions(shop, login):
    assert login("manager").get(URL).status_code == 200
    assert login("cashier").get(URL).status_code == 403
    assert login("accountant").get(URL).status_code == 403


def test_staff_never_see_ai_setup_details(login, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    staff = login("manager").get("/api/ai/status").json()
    assert staff["status"] == "NOT_CONFIGURED" and staff["enabled"] is False  # honest: never shown as connected
    assert staff["message"] == "AI chat is temporarily unavailable." and staff["admin_help"] is None
    assert "ANTHROPIC" not in str(staff) and ".env" not in str(staff)
    owner = login("owner").get("/api/ai/status").json()  # the Owner keeps the setup details for Settings
    assert "ANTHROPIC_API_KEY" in owner["message"] and owner["admin_help"]
