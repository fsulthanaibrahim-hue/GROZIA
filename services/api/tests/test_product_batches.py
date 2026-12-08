"""Product form with batches: creating a product with its opening batch (through the stock ledger), editing product
details without touching stock or batches, recording the batch and expiry of stock already on the shelf, the product's
batch list, the Next expiry column and filters, and expiry questions answered from the batch records."""
from datetime import timedelta

import pytest
from sqlalchemy import func

from app.services import ai_assistant as A
from app.services import assistant_builtin as B
from app import models
from tests.conftest import TODAY

BASE = {"name": "Paneer 200g", "category": "Dairy", "price": 90, "reorder_level": 5, "gst_rate": 5, "cost_price": 70, "lead_time_days": 2,
        "barcode": "PAN-200"}


@pytest.fixture
def people(login):
    return {"owner": login("owner"), "manager": login("manager"), "cashier": login("cashier")}


def get_product(client, name):
    return next(p for p in client.get("/api/products").json() if p["name"] == name)


def test_new_product_with_opening_batch_goes_through_the_ledger(people, db):
    owner = people["owner"]
    exp = TODAY + timedelta(days=12)
    r = owner.post("/api/products", json={**BASE, "opening_stock": {"quantity": 40, "batch_number": "P-001",
                                                                       "manufactured_on": str(TODAY - timedelta(days=1)), "expires_on": str(exp)}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stock_quantity"] == 40 and body["batch"]["batch_number"] == "P-001"
    pid = body["id"]
    moves = [(m.movement_type, m.quantity_change, m.quantity_after) for m in db.query(models.StockMovement).filter_by(product_id=pid).order_by(models.StockMovement.id)]
    assert moves == [("count", 0, 0), ("received", 40, 40)]  # opening count, then the delivery: no double counting
    p = get_product(owner, "Paneer 200g")
    assert (p["stock_quantity"], p["barcode"], p["lead_time_days"], p["cost_price"]) == (40, "PAN-200", 2, 70.0)
    assert (p["expiry"]["next_expiry"], p["expiry"]["expiry_status"], p["expiry"]["batches_recorded"]) == (str(exp), "valid", 1)
    # without an opening batch the product starts uncounted, as before
    plain = owner.post("/api/products", json={**BASE, "name": "Salt", "barcode": None}).json()
    assert db.get(models.Product, plain["id"]).stock_quantity is None
    # an opening batch that has already expired is refused before anything is saved
    bad = owner.post("/api/products", json={**BASE, "name": "Old milk", "barcode": None,
                                            "opening_stock": {"quantity": 5, "expires_on": str(TODAY - timedelta(days=1))}})
    assert bad.status_code == 422 and "already passed" in bad.text
    assert db.query(models.Product).filter_by(name="Old milk").count() == 0


def test_editing_product_details_never_changes_stock_or_batches(people, db):
    owner = people["owner"]
    pid = owner.post("/api/products", json={**BASE, "opening_stock": {"quantity": 10, "batch_number": "E-1",
                                                                        "expires_on": str(TODAY + timedelta(days=40))}}).json()["id"]
    before = (db.query(models.StockBatch).filter_by(product_id=pid).count(), db.query(models.StockMovement).filter_by(product_id=pid).count())
    # the edit form sends the product fields (an opening_stock sent by mistake is ignored on edit)
    r = owner.put(f"/api/products/{pid}", json={**BASE, "price": 95, "opening_stock": {"quantity": 99}})
    assert r.status_code == 200 and r.json()["price"] == 95.0 and r.json()["stock_quantity"] == 10
    db.expire_all()
    after = (db.query(models.StockBatch).filter_by(product_id=pid).count(), db.query(models.StockMovement).filter_by(product_id=pid).count())
    assert after == before and db.get(models.Product, pid).stock_quantity == 10


def test_existing_shelf_stock_can_be_given_batches_without_changing_stock(people, db):
    owner, cashier = people["owner"], people["cashier"]
    biscuit = models.Product(name="Biscuit", category="Bakery", price=20, reorder_level=10)
    db.add(biscuit)
    db.commit()
    url = f"/api/inventory/products/{biscuit.id}/batches"
    assert owner.post(url, json={"quantity": 1}).status_code == 409  # never counted: nothing on hand is known
    assert owner.post(f"/api/inventory/products/{biscuit.id}/stock", json={"kind": "count", "quantity": 5}).status_code == 200
    listing = owner.get(url).json()
    assert (listing["batches"], listing["unbatched_units"], listing["expiry"]["batches_recorded"]) == ([], 5, 0)
    # the shelf may already hold expired stock: a past expiry date is accepted here (it is recorded, not received)
    r = owner.post(url, json={"quantity": 2, "batch_number": "OLD", "expires_on": str(TODAY - timedelta(days=2))})
    assert r.status_code == 201 and r.json()["status"] == "expired"
    r = owner.post(url, json={"quantity": 3, "batch_number": "NEW", "expires_on": str(TODAY + timedelta(days=20)),
                              "manufactured_on": str(TODAY - timedelta(days=10))})
    assert r.status_code == 201
    over = owner.post(url, json={"quantity": 1})
    assert over.status_code == 409 and "Only 0 unit(s)" in over.json()["detail"]
    db.expire_all()
    assert db.get(models.Product, biscuit.id).stock_quantity == 5  # stock unchanged: no movement was written
    assert db.query(models.StockMovement).filter_by(product_id=biscuit.id).count() == 1
    total = db.query(func.sum(models.StockBatch.remaining_quantity)).filter_by(product_id=biscuit.id).scalar()
    assert total == 5
    listing = owner.get(url).json()
    assert [(b["batch_number"], b["remaining_quantity"], b["status"]) for b in listing["batches"]] == [("OLD", 2, "expired"), ("NEW", 3, "valid")]
    assert listing["unbatched_units"] == 0
    assert cashier.get(url).status_code == 200 and cashier.post(url, json={"quantity": 1}).status_code == 403
    # dates are still checked
    bad = owner.post(url, json={"quantity": 1, "manufactured_on": str(TODAY), "expires_on": str(TODAY - timedelta(days=1))})
    assert bad.status_code == 422


def test_next_expiry_column_and_filters(people, db):
    owner = people["owner"]

    def make(name, batches_):
        p = models.Product(name=name, category="Dairy", price=10, reorder_level=1)
        db.add(p)
        db.commit()
        total = sum(q for q, _ in batches_) or 4
        owner.post(f"/api/inventory/products/{p.id}/stock", json={"kind": "count", "quantity": total})
        for i, (q, days) in enumerate(batches_):
            owner.post(f"/api/inventory/products/{p.id}/batches",
                       json={"quantity": q, "batch_number": f"{name}-{i}", **({"expires_on": str(TODAY + timedelta(days=days))} if days is not None else {})})
        return p

    make("AllExpired", [(2, -3), (1, -1)])
    make("MixedSoon", [(2, -1), (3, 4)])
    make("Today", [(1, 0)])
    make("LaterOnly", [(5, 30)])
    make("NoDate", [(2, None)])
    make("NoBatches", [])
    rows = {p["name"]: p["expiry"] for p in owner.get("/api/products").json()}
    assert (rows["AllExpired"]["expiry_status"], rows["AllExpired"]["next_expiry"]) == ("expired", str(TODAY - timedelta(days=3)))
    assert (rows["MixedSoon"]["expiry_status"], rows["MixedSoon"]["next_expiry"], rows["MixedSoon"]["units_expired"]) == \
        ("expiring_soon", str(TODAY + timedelta(days=4)), 2)
    assert rows["Today"]["expiry_status"] == "expiring_today" and rows["LaterOnly"]["expiry_status"] == "valid"
    assert (rows["NoDate"]["expiry_status"], rows["NoDate"]["batches_recorded"]) == ("no_expiry", 1)
    assert (rows["NoBatches"]["expiry_status"], rows["NoBatches"]["batches_recorded"]) == ("no_expiry", 0)
    pick = lambda f: sorted(p["name"] for p in owner.get(f"/api/products?expiry={f}").json())
    assert pick("expired") == ["AllExpired", "MixedSoon"]  # expired stock remaining
    assert pick("expiring_today") == ["Today"] and pick("expiring_soon") == ["MixedSoon"]
    assert pick("valid") == ["LaterOnly"] and pick("no_expiry") == ["NoBatches", "NoDate"]


def test_assistant_answers_expiry_questions_from_batches(people, db, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    owner = people["owner"]
    pid = owner.post("/api/products", json={**BASE, "opening_stock": {"quantity": 6, "batch_number": "SOON",
                                                                        "expires_on": str(TODAY + timedelta(days=3))}}).json()["id"]
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "unit_cost": 10, "quantity": 4, "batch_number": "LATER",
                                                             "expires_on": str(TODAY + timedelta(days=60))})
    milk = models.Product(name="Milk", category="Dairy", price=50)
    db.add(milk)
    db.commit()
    owner.post(f"/api/inventory/products/{milk.id}/stock", json={"kind": "count", "quantity": 7})
    db.expire_all()
    acc = A.access_for(db, {"sub": "owner@test.local"})
    ask = lambda q: B.answer(db, acc, q, [])[0]
    t = ask("Which products expire in the next 7 days?")
    soon = TODAY + timedelta(days=3)
    assert "1 product expiring in the next 7 days: Paneer 200g" in t and f"| Paneer 200g | SOON | {soon.day} {soon:%b %Y} | in 3 days | 6 pieces |" in t
    assert "LATER" not in t
    assert f"The next expiry date for **Paneer 200g** is **{soon.day} {soon:%b %Y}**" in ask("What is the next expiry date for Paneer?")
    nodate = ask("Which products have no expiry date recorded?")
    assert "| Milk | 7 pieces | 7 pieces |" in nodate and "Paneer" not in nodate
    assert ask("Which products have expired stock remaining?").startswith("Good news: no products have passed their expiry date.")
    month = A.run_tool(db, acc, "get_expiry_report", {"status": "this_month"})[0]
    expected = 6 if (TODAY + timedelta(days=3)).month == TODAY.month else 0
    assert month["units"] == expected + (4 if (TODAY + timedelta(days=60)).month == TODAY.month else 0)
