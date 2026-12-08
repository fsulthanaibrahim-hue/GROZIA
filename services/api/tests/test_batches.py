"""Batches and expiry dates: deliveries become batches, sales use the first-to-expire batch first (unbatched opening
stock before that), refunds go back to their batch, counts and write-offs reduce batches, expiry status by IST date,
the product expiry filter, barcodes, validation and permissions. Batch totals never exceed stock on hand."""
from datetime import timedelta

import pytest
from sqlalchemy import func

from app.services import batches as BT
from app import models
from tests.conftest import TODAY


def remaining(db, product_id) -> dict[str, int]:
    db.expire_all()
    return {b.batch_number: b.remaining_quantity for b in db.query(models.StockBatch).filter_by(product_id=product_id).order_by(models.StockBatch.id)}


def check_invariant(db):
    db.expire_all()
    for p in db.query(models.Product).filter(models.Product.stock_quantity.isnot(None)):
        total = db.query(func.coalesce(func.sum(models.StockBatch.remaining_quantity), 0)).filter_by(product_id=p.id).scalar()
        assert total <= max(p.stock_quantity, 0), (p.name, total, p.stock_quantity)


@pytest.fixture
def shop(db, login):
    milk = models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5, cost_price=50, reorder_level=5)
    db.add(milk)
    db.commit()
    owner, manager, cashier = login("owner"), login("manager"), login("cashier")
    url = f"/api/inventory/products/{milk.id}/stock"
    assert manager.post(url, json={"kind": "count", "quantity": 3}).status_code == 200  # opening stock, no batch
    later, sooner = TODAY + timedelta(days=30), TODAY + timedelta(days=5)
    r = manager.post(url, json={"kind": "received", "unit_cost": 10, "quantity": 10, "batch_number": "B-LATE", "expires_on": str(later),
                                "manufactured_on": str(TODAY - timedelta(days=2)), "reference": "INV-1"})
    assert r.status_code == 200 and r.json()["batch"]["batch_number"] == "B-LATE", r.text
    assert manager.post(url, json={"kind": "received", "unit_cost": 10, "quantity": 4, "batch_number": "B-SOON", "expires_on": str(sooner)}).status_code == 200
    return {"milk": milk, "url": url, "owner": owner, "manager": manager, "cashier": cashier}


def sell(cashier, product_id, qty):
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                   "amount_tendered": 5000, "items": [{"product_id": product_id, "quantity": qty}]})
    assert r.status_code == 200, r.text
    return r.json()["bill"]


def test_sales_use_unbatched_stock_then_the_first_batch_to_expire(shop, db):
    milk = shop["milk"]
    assert remaining(db, milk.id) == {"B-LATE": 10, "B-SOON": 4}
    sell(shop["cashier"], milk.id, 5)  # 3 unbatched first, then 2 from B-SOON (expires first)
    assert remaining(db, milk.id) == {"B-LATE": 10, "B-SOON": 2}
    sell(shop["cashier"], milk.id, 4)  # 2 more from B-SOON, then 2 from B-LATE
    assert remaining(db, milk.id) == {"B-LATE": 8, "B-SOON": 0}
    db.expire_all()
    assert db.get(models.Product, milk.id).stock_quantity == 8
    check_invariant(db)


def test_refund_goes_back_to_the_batch_it_was_sold_from(shop, db):
    milk, cashier, manager = shop["milk"], shop["cashier"], shop["manager"]
    bill = sell(cashier, milk.id, 5)  # 3 unbatched + 2 from B-SOON
    line = cashier.get(f"/api/returns/bills/{bill['id']}").json()["lines"][0]
    rid = cashier.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": line["bill_item_id"], "quantity": 2,
                                             "reason": "not_needed", "item_condition": "resellable"}).json()["id"]
    assert manager.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert cashier.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    assert remaining(db, milk.id) == {"B-LATE": 10, "B-SOON": 4}
    check_invariant(db)


def test_counts_and_write_offs_reduce_batches(shop, db):
    milk, manager, url = shop["milk"], shop["manager"], shop["url"]
    # a count that finds fewer units: unbatched units cannot be told apart, so the earliest-expiring batches shrink
    assert manager.post(url, json={"kind": "count", "quantity": 12, "reason": "shelf count"}).status_code == 200
    assert remaining(db, milk.id) == {"B-LATE": 10, "B-SOON": 2}
    # write off one batch by name (e.g. expired): only that batch changes
    soon = db.query(models.StockBatch).filter_by(batch_number="B-SOON").one()
    r = manager.post(url, json={"kind": "adjustment", "quantity": -2, "reason": "expired, thrown away", "batch_id": soon.id})
    assert r.status_code == 200 and remaining(db, milk.id) == {"B-LATE": 10, "B-SOON": 0}
    too_many = manager.post(url, json={"kind": "adjustment", "quantity": -1, "reason": "expired", "batch_id": soon.id})
    assert too_many.status_code == 409 and "only 0 unit" in too_many.json()["detail"]
    over = manager.post(url, json={"kind": "adjustment", "quantity": 5, "reason": "found", "batch_id": soon.id})
    assert over.status_code == 409 and "received 4" in over.json()["detail"]
    check_invariant(db)


def test_expiry_status_boundaries_and_summary(shop, db):
    t = TODAY
    assert [BT.expiry_status(d, 1, t) for d in (t - timedelta(days=1), t, t + timedelta(days=7), t + timedelta(days=8), None)] == \
        ["expired", "expiring_today", "expiring_soon", "valid", "no_expiry"]
    assert BT.expiry_status(t - timedelta(days=9), 0, t) == "depleted"  # used up: not an expiry risk
    manager = shop["manager"]
    soon = db.query(models.StockBatch).filter_by(batch_number="B-SOON").one()
    r = manager.patch(f"/api/inventory/batches/{soon.id}", json={"batch_number": "B-SOON", "expires_on": str(t - timedelta(days=1))})
    assert r.status_code == 200 and r.json()["status"] == "expired" and r.json()["days_to_expiry"] == -1
    listed = manager.get("/api/inventory/batches?status=expired").json()
    assert [b["batch_number"] for b in listed["items"]] == ["B-SOON"]
    s = listed["summary"]
    assert (s["expired"], s["valid"], s["unbatched_units"]) == ({"batches": 1, "units": 4}, {"batches": 1, "units": 10}, 3)
    # the product list carries the summary and can be filtered by expiry
    prods = manager.get("/api/products?expiry=expired").json()
    assert [p["name"] for p in prods] == ["Milk 1L"] and prods[0]["expiry"]["units_expired"] == 4
    # Next expiry is the nearest date that has NOT passed (B-LATE); the expired units are reported separately
    assert (prods[0]["expiry"]["next_expiry"], prods[0]["expiry"]["expiry_status"]) == (str(t + timedelta(days=30)), "valid")
    assert prods[0]["expiry"]["has_expired_stock"] is True
    assert manager.get("/api/products?expiry=valid").json() == []
    db.add(models.Product(name="Rice 5kg", category="Grocery", price=549))
    db.commit()
    assert [p["name"] for p in manager.get("/api/products?expiry=no_expiry").json()] == ["Rice 5kg"]


def test_validation_permissions_and_barcodes(shop, db):
    manager, cashier, owner, url = shop["manager"], shop["cashier"], shop["owner"], shop["url"]
    bad = [({"kind": "received", "unit_cost": 10, "quantity": 1, "expires_on": str(TODAY - timedelta(days=1))}, "already passed"),
           ({"kind": "received", "unit_cost": 10, "quantity": 1, "manufactured_on": str(TODAY + timedelta(days=1))}, "future"),
           ({"kind": "received", "unit_cost": 10, "quantity": 1, "manufactured_on": str(TODAY), "expires_on": str(TODAY - timedelta(days=3))}, "later than manufacturing"),
           ({"kind": "count", "quantity": 5, "expires_on": str(TODAY + timedelta(days=9)), "reason": "x"}, "goods received"),
           ({"kind": "received", "unit_cost": 10, "quantity": 1, "expires_on": "31-12-2026"}, "date")]
    for body, msg in bad:
        r = manager.post(url, json=body)
        assert r.status_code == 422 and msg in r.text, (body, r.text)
    dup = manager.post(url, json={"kind": "received", "unit_cost": 10, "quantity": 1, "batch_number": "b-late"})
    assert dup.status_code == 409 and "already has a batch" in dup.json()["detail"]
    auto = manager.post(url, json={"kind": "received", "unit_cost": 10, "quantity": 2}).json()["batch"]["batch_number"]
    assert auto == f"{TODAY:%Y%m%d}-3"  # every delivery is a batch; the number is generated when left out
    # cashiers can see batches but not change them
    assert cashier.get("/api/inventory/batches").status_code == 200
    b = db.query(models.StockBatch).first()
    assert cashier.patch(f"/api/inventory/batches/{b.id}", json={"batch_number": "X"}).status_code == 403
    assert login_less(owner, b.id).status_code == 422  # editing keeps the date rule
    # barcodes: saved, searchable, unique
    milk = shop["milk"]
    body = {"name": "Milk 1L", "category": "Dairy", "price": 62.5, "reorder_level": 5, "barcode": "8901030865275"}
    assert owner.put(f"/api/products/{milk.id}", json=body).json()["barcode"] == "8901030865275"
    assert [p["name"] for p in owner.get("/api/products?search=890103").json()] == ["Milk 1L"]
    clash = owner.post("/api/products", json={**body, "name": "Other milk"})
    assert clash.status_code == 409 and "already registered to Milk 1L" in clash.json()["detail"]
    assert owner.post("/api/products", json={**body, "name": "Bad code", "barcode": "89 01"}).status_code == 422


def login_less(owner, batch_id):
    return owner.patch(f"/api/inventory/batches/{batch_id}", json={"batch_number": "B", "manufactured_on": str(TODAY),
                                                                   "expires_on": str(TODAY - timedelta(days=1))})


def test_assistant_reports_expiry_risks_from_batches(shop, db, monkeypatch):
    from app.services import ai_assistant as A
    from app.services import assistant_builtin as B
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    soon = db.query(models.StockBatch).filter_by(batch_number="B-SOON").one()
    shop["manager"].patch(f"/api/inventory/batches/{soon.id}", json={"batch_number": "B-SOON", "expires_on": str(TODAY)})
    db.expire_all()
    acc = A.access_for(db, {"sub": "manager@test.local"})
    res, _label, err = A.run_tool(db, acc, "get_expiry_report", {})
    assert not err and [(i["batch_number"], i["status"], i["remaining_quantity"]) for i in res["items"]] == [("B-SOON", "expiring_today", 4)]
    assert res["units_without_batch"] == 3 and res["summary_all_products"]["valid"]["units"] == 10
    text, used = B.answer(db, acc, "Which products are expiring soon?", [])
    assert used[0]["tool"] == "get_expiry_report" and f"| Milk 1L | B-SOON | {TODAY.day} {TODAY:%b %Y} | today | 4 pieces |" in text
    assert "some stock has no expiry date recorded" in text  # opening stock without a batch is reported, not guessed
    # the accountant has no Inventory/Products page: no expiry lookup
    other = A.access_for(db, {"sub": "accountant@test.local"}) if db.query(models.User).filter_by(email="accountant@test.local").first() else None
    if other:
        assert A.run_tool(db, other, "get_expiry_report", {})[0]["error"] == "permission_denied"
