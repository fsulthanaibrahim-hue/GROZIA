"""The two locations working as one inventory: valuation per location and in transit (never double counted), the
stock audit (one transaction, ledger before / after, once only), Accountant read-only reports, and the AI inventory
figures telling Godown from Store (move from the Godown instead of ordering from a supplier)."""
import uuid
from datetime import timedelta

import pytest

from app import models
from app.services import finance, inventory_data

TODAY = finance.today_ist()


@pytest.fixture
def owner(login):
    return login("owner")


def entry(c, pid, **kw):
    if kw.get("kind") == "received":
        kw.setdefault("unit_cost", "10")  # goods received always carry a purchase cost
    r = c.post(f"/api/inventory/products/{pid}/stock", json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def product(owner, name, cost=None, reorder=5):
    body = {"name": name, "category": "Grocery", "price": 60, "reorder_level": reorder}
    if cost is not None:
        body["cost_price"] = cost
    return owner.post("/api/products", json=body).json()["id"]


def test_valuation_per_location_and_in_transit(owner, login, db):
    oil = product(owner, "Oil", cost=40)
    entry(owner, oil, kind="count", quantity=5)                                                   # 5 x 40 (no batch: product cost)
    entry(owner, oil, kind="received", quantity=100, location="godown", batch_number="G1", unit_cost="50")   # 100 x 50
    o = owner.get("/api/inventory/overview").json()
    assert o["valuation"]["store"] == {"value": 200.0, "units_without_cost": 0}
    assert o["valuation"]["godown"] == {"value": 5000.0, "units_without_cost": 0}
    assert o["valuation"]["total"] == 5200.0
    # 30 dispatched: out of the Godown, not yet in the Store -> in transit, counted once
    manager = login("manager")
    t = manager.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "reason": "Shelf",
                                             "items": [{"product_id": oil, "quantity": 30}]}).json()
    owner.post(f"/api/transfers/{t['id']}/approve", json={})
    manager.post(f"/api/transfers/{t['id']}/dispatch", json={})
    o = owner.get("/api/inventory/overview").json()
    assert o["valuation"]["godown"]["value"] == 3500.0 and o["valuation"]["in_transit"] == 1500.0
    assert o["valuation"]["total"] == 5200.0
    assert o["in_transit"]["units"] == [{"unit": "piece", "quantity": 30, "products": 1}]
    g = owner.get("/api/inventory/locations/godown", params={"page": 1, "page_size": 10}).json()["items"][0]
    assert (g["quantity"], g["stock_value"]) == (70, 3500.0)
    manager.post(f"/api/transfers/{t['id']}/receive", json={"items": [{"product_id": oil, "received": 30}]})
    o = owner.get("/api/inventory/overview").json()
    assert (o["valuation"]["store"]["value"], o["valuation"]["in_transit"], o["valuation"]["total"]) == (1700.0, 0, 5200.0)
    # unknown costs are counted, never priced as 0
    salt = product(owner, "Salt")
    entry(owner, salt, kind="count", quantity=4)
    assert owner.get("/api/inventory/overview").json()["valuation"]["store"]["units_without_cost"] == 4


def test_expired_units_reported_as_unusable(owner, db):
    pid = product(owner, "Curd", cost=20)
    entry(owner, pid, kind="count", quantity=0)
    entry(owner, pid, kind="received", quantity=6, location="godown", batch_number="C1", expires_on=str(TODAY + timedelta(days=1)))
    db.query(models.StockBatch).filter_by(batch_number="C1").update({"expires_on": TODAY - timedelta(days=1)})
    db.commit()
    u = owner.get("/api/inventory/overview").json()["unusable"]
    assert u["expired_units"] == {"store": 0, "godown": 6}


def test_stock_audit_counts_a_location_in_one_go(owner, login, db):
    a, b = product(owner, "Atta", cost=30), product(owner, "Besan", cost=30)
    entry(owner, a, kind="count", quantity=0)
    entry(owner, a, kind="received", quantity=10, location="godown", batch_number="A1")
    entry(owner, b, kind="count", quantity=0)
    entry(owner, b, kind="received", quantity=8, location="godown", batch_number="B1")
    rid = str(uuid.uuid4())
    body = {"location": "godown", "client_request_id": rid, "note": "Monthly count",
            "lines": [{"product_id": a, "counted": 7, "reason": "3 bags torn"}, {"product_id": b, "counted": 8}]}
    assert login("cashier").post("/api/inventory/audits", json=body).status_code == 403
    r = owner.post("/api/inventory/audits", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["counted"], out["corrected"]) == (2, 1)
    assert [(x["name"], x["before"], x["counted"], x["difference"]) for x in out["lines"]] == [("Atta", 10, 7, -3), ("Besan", 8, 8, 0)]
    db.expire_all()
    assert db.get(models.LocationStock, (a, models.GODOWN_ID)).quantity == 7
    assert db.query(models.StockBatch).filter_by(batch_number="A1").one().remaining_quantity == 7   # the batch follows the count
    mv = owner.get("/api/inventory/movements", params={"type": "count", "location": "godown", "page": 1, "page_size": 10}).json()["items"]
    audit = [m for m in mv if m["reference"] == out["ref"]]
    assert [(m["quantity_before"], m["quantity_after"], m["change"]) for m in audit] == [(10, 7, -3)]
    assert "3 bags torn" in audit[0]["reason"] and audit[0]["by"] == "owner@test.local"
    assert owner.post("/api/inventory/audits", json=body).status_code == 409                       # once only
    assert owner.get("/api/inventory/audits").json()[0]["ref"] == out["ref"]


def test_accountant_reads_valuation_and_movements_only(owner, login):
    pid = product(owner, "Tea", cost=100)
    entry(owner, pid, kind="count", quantity=2)
    acc = login("accountant")
    assert acc.get("/api/inventory/overview").status_code == 200
    assert acc.get("/api/inventory/movements").status_code == 200
    assert acc.get("/api/inventory/locations/godown").status_code == 200
    store = acc.get("/api/inventory/locations/store", params={"page": 1, "page_size": 10}).json()["items"][0]
    assert store["stock_value"] == 200.0
    assert acc.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 9}).status_code == 403
    assert acc.post("/api/inventory/audits", json={"location": "store", "client_request_id": str(uuid.uuid4()),
                                                   "lines": [{"product_id": pid, "counted": 1}]}).status_code == 403
    assert acc.post("/api/inventory/consolidation", json={"confirm": True, "expected_units": 2}).status_code == 403


def test_ai_figures_tell_godown_from_store(owner, db):
    pid = product(owner, "Apple", reorder=5)
    entry(owner, pid, kind="count", quantity=0)
    entry(owner, pid, kind="received", quantity=29, location="godown", batch_number="AP")
    rows, _ = inventory_data.analyse(db, 30)
    s = next(x for x in inventory_data.reorder(rows) if x["name"] == "Apple")
    assert s["action"] == "transfer_from_godown" and s["godown_stock"] == 29 and s["store_stock"] == 0
    assert 1 <= s["suggested_quantity"] <= 29 and "no supplier order" in s["reason"]
    ins = owner.get("/api/inventory/insights/summary")   # the insights page: "move from the Godown", not "reorder immediately"
    assert ins.status_code == 200, ins.text
    row = next(r for r in ins.json()["attention"] if r["product"] == "Apple")
    assert any("move from the Godown" in a for a in row["actions"]) and row["godown_stock"] == 29


def test_godown_value_batch_by_batch_with_totals(owner, login, db):
    """Two Godown batches at different costs are valued separately (no average); a product with no cost is reported,
    not priced at 0; the page total covers the whole Godown; a transfer moves value out of it."""
    dal = product(owner, "Dal 1kg", cost=None)
    entry(owner, dal, kind="count", quantity=0)
    entry(owner, dal, kind="received", quantity=10, location="godown", batch_number="D1", unit_cost="100")
    entry(owner, dal, kind="received", quantity=20, location="godown", batch_number="D2", unit_cost="110")
    salt = product(owner, "Salt 1kg", cost=None)
    entry(owner, salt, kind="count", quantity=0)
    entry(owner, salt, kind="received", quantity=5, location="godown", batch_number="S1", unit_cost="20")
    # a batch received before purchase costs were required (such records exist): its cost is not known
    db.query(models.StockBatch).filter_by(batch_number="S1").update({"unit_cost": None})
    db.commit()
    g = owner.get("/api/inventory/locations/godown", params={"page": 1, "page_size": 10}).json()
    rows = {i["name"]: i for i in g["items"]}
    d = rows["Dal 1kg"]
    assert (d["quantity"], d["stock_value"], d["cost_range"]) == (30, 3200.0, {"min": 100.0, "max": 110.0})   # 10x100 + 20x110
    assert sorted((b["batch_number"], b["unit_cost"], b["stock_value"]) for b in d["batches"]) == [("D1", 100.0, 1000.0), ("D2", 110.0, 2200.0)]
    s = rows["Salt 1kg"]
    assert (s["stock_value"], s["units_without_cost"], s["cost_range"]) == (0, 5, None)
    assert g["totals"] == {"stock_value": 3200.0, "units_without_cost": 5, "products_without_cost": 1, "products_valued": 2}
    # move all of D1 to the Store: the Godown value drops by exactly that batch, the Store gains it
    d1 = db.query(models.StockBatch.id).filter_by(batch_number="D1", location_id=models.GODOWN_ID).scalar()
    r = owner.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "reason": "Shelf", "move_now": True,
                                           "items": [{"product_id": dal, "quantity": 10, "batch_id": d1}]})
    assert r.status_code == 201, r.text
    g = owner.get("/api/inventory/locations/godown", params={"page": 1, "page_size": 10}).json()
    assert g["totals"]["stock_value"] == 2200.0
    st = owner.get("/api/inventory/locations/store", params={"page": 1, "page_size": 10}).json()
    assert st["totals"]["stock_value"] == 1000.0
    # the Cashier never sees costs or totals
    cashier = login("cashier")
    cs = cashier.get("/api/inventory/locations/store", params={"page": 1, "page_size": 10}).json()
    assert "totals" not in cs and all("stock_value" not in i and "cost_range" not in i for i in cs["items"])
