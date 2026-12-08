"""Units of measurement: each product has one unit (Pack, Kg, Litre, Bottle, Piece ...) and every quantity of it - stock,
reorder level, deliveries, batches, sales - is a whole number of that unit. Real API calls, real calculations."""
import pytest

from app import models
from tests.test_finance_insights import events

PRODUCTS = {  # name: (category, unit, price)
    "Biscuit": ("Bakery", "pack", 20), "Rice": ("Grocery", "kg", 60), "Milk": ("Dairy", "litre", 50),
    "Cola": ("Beverages", "bottle", 40), "Apple": ("Produce", "piece", 15),
}


@pytest.fixture
def shop(login):
    owner = login("owner")
    ids = {}
    for name, (cat, unit, price) in PRODUCTS.items():
        r = owner.post("/api/products", json={"name": name, "category": cat, "price": price, "reorder_level": 10, "unit": unit})
        assert r.status_code == 200, r.text
        ids[name] = r.json()["id"]
    return {"owner": owner, "ids": ids}


def product(owner, name):
    return next(p for p in owner.get("/api/products").json() if p["name"] == name)


def test_add_and_edit_units(shop, db):
    o, ids = shop["owner"], shop["ids"]
    assert {n: product(o, n)["unit"] for n in PRODUCTS} == {n: u for n, (_, u, _) in PRODUCTS.items()}
    assert o.post("/api/products", json={"name": "Salt", "category": "Grocery", "price": 20}).status_code == 200
    assert product(o, "Salt")["unit"] == "piece"                                             # default
    # edit the unit; an edit that leaves it out keeps it
    assert o.put(f"/api/products/{ids['Cola']}", json={"name": "Cola", "category": "Beverages", "price": 40, "unit": "litre"}).json()["unit"] == "litre"
    assert o.put(f"/api/products/{ids['Cola']}", json={"name": "Cola", "category": "Beverages", "price": 45}).json()["unit"] == "litre"
    for bad in ("kilogram", "tonne", "", "PACK"):
        assert o.post("/api/products", json={"name": "X", "category": "Grocery", "price": 1, "unit": bad}).status_code == 422, bad
    with pytest.raises(Exception):  # the database itself refuses an unknown unit
        db.add(models.Product(name="Y", category="Grocery", price=1, unit="tonne"))
        db.commit()
    db.rollback()


def test_stock_calculations_stay_in_each_products_unit(shop, login, db):
    o, ids = shop["owner"], shop["ids"]
    rice = ids["Rice"]
    # count 8 kg, then a delivery of 50 kg as a batch: 58 kg
    assert o.post(f"/api/inventory/products/{rice}/stock", json={"kind": "count", "quantity": 8}).json()["stock_quantity"] == 8
    r = o.post(f"/api/inventory/products/{rice}/stock", json={"kind": "received", "unit_cost": 10, "quantity": 50, "batch_number": "R-1", "expires_on": "2027-06-30"})
    assert r.status_code == 200 and r.json()["stock_quantity"] == 58
    # putting 5 of the 8 unbatched kg into a batch does NOT add stock
    assert o.post(f"/api/inventory/products/{rice}/batches", json={"quantity": 5, "batch_number": "OLD"}).status_code == 201
    assert product(o, "Rice")["stock_quantity"] == 58
    batches = o.get(f"/api/inventory/products/{rice}/batches").json()
    assert {b["batch_number"]: (b["received_quantity"], b["remaining_quantity"], b["product"]["unit"]) for b in batches["batches"]} == {
        "R-1": (50, 50, "kg"), "OLD": (5, 5, "kg")}
    assert batches["product"]["unit"] == "kg" and batches["unbatched_units"] == 3
    # selling 3 kg on a bill takes 3 kg off (first-to-expire batch first: the undated OLD batch counts as oldest)
    cashier = login("cashier")
    bill = cashier.post("/api/billing/checkout", json={"customer_phone": "9876500001", "customer_name": "Asha", "payment_method": "cash",
                                                        "items": [{"product_id": rice, "quantity": 3}]})
    assert bill.status_code == 200, bill.text
    assert product(o, "Rice")["stock_quantity"] == 55
    db.expire_all()
    assert db.get(models.Product, rice).stock_quantity == 55
    # other products, other units: untouched
    assert product(o, "Milk")["stock_quantity"] is None and product(o, "Milk")["unit"] == "litre"


def test_low_stock_and_ai_answers_use_the_unit(shop, monkeypatch, login):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    o, ids = shop["owner"], shop["ids"]
    o.post(f"/api/inventory/products/{ids['Biscuit']}/stock", json={"kind": "count", "quantity": 8})   # 8 packs, reorder 10
    o.post(f"/api/inventory/products/{ids['Milk']}/stock", json={"kind": "count", "quantity": 30})     # 30 litres: fine
    o.post(f"/api/inventory/products/{ids['Biscuit']}/batches", json={"quantity": 8, "batch_number": "B-9", "expires_on": "2027-01-31"})
    ask = lambda q: "".join(d["delta"] for e, d in events(o.post("/api/ai/assistant/ask", json={"question": q, "page": "inventory"})) if e == "text")
    low = ask("Which products have low stock?")
    assert "| Biscuit | 8 packs | 10 packs |" in low and "only 8 packs left against a reorder level of 10 packs" in low
    assert "Milk" not in low
    assert "| Biscuit | 8 packs | Low |" in ask("View current stock") or "8 packs" in ask("View current stock")
    assert "**Biscuit** has 1 batch in stock (8 packs)" in ask("Show me the batches of Biscuit")
    page = o.get("/api/inventory/insights/summary").json()
    row = next(r for r in page["attention"] if r["product"] == "Biscuit")
    assert (row["stock"], row["reorder_level"], row["unit"]) == (8, 10, "pack")
    assert next(p for p in login("cashier").get("/api/billing/products?q=biscuit").json())["unit"] == "pack"
