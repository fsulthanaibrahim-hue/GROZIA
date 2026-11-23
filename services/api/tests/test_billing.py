from concurrent.futures import ThreadPoolExecutor

import pytest

import models


@pytest.fixture
def products(db):
    items = [
        models.Product(name="Milk 1L", category="Dairy", price=62.50),
        models.Product(name="Basmati Rice 5kg", category="Grocery", price=549),
        models.Product(name="Bread", category="Bakery", price=45),
    ]
    db.add_all(items)
    db.commit()
    return {p.name: p.id for p in items}


def checkout(client, phone, name, items, **extra):
    return client.post("/api/billing/checkout", json={
        "customer_phone": phone, "customer_name": name, "items": items, **extra})


def test_first_and_second_visit(login, products, db):
    cashier = login("cashier")

    lookup = cashier.get("/api/billing/customers/lookup", params={"phone": "98765 43210"}).json()
    assert lookup == {"found": False, "phone": "9876543210"}

    r = checkout(cashier, "+91 98765-43210", "  Priya   Sharma ", [
        {"product_id": products["Milk 1L"], "quantity": 2, "discount": 5},
        {"product_id": products["Basmati Rice 5kg"], "quantity": 1, "unit_price": 1},  # client price ignored
    ], bill_discount=10, payment_method="upi")
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["new_customer"] is True
    assert first["customer"]["name"] == "Priya Sharma"
    assert (first["bill"]["subtotal"], first["bill"]["discount_total"], first["bill"]["total"]) == (674.0, 15.0, 659.0)

    lookup = cashier.get("/api/billing/customers/lookup", params={"phone": "09876543210"}).json()
    assert lookup["found"] and lookup["customer"]["visits"] == 1
    assert lookup["recent_bills"][0]["items"][0]["name"] == "Milk 1L"

    second = checkout(cashier, "9876543210", "Priya Sharma", [{"product_id": products["Bread"], "quantity": 3}]).json()
    assert second["new_customer"] is False
    assert second["customer"]["id"] == first["customer"]["id"]
    assert (second["customer"]["visits"], second["customer"]["total_spent"]) == (2, 794.0)
    assert db.query(models.Customer).filter_by(phone="9876543210").count() == 1


def test_concurrent_first_visits_create_one_customer(app, login, products, db):
    from fastapi.testclient import TestClient

    login("cashier")  # creates the user

    def go(_):
        with TestClient(app) as c:
            c.post("/api/login", json={"email": "cashier@test.local", "password": "password123"})
            return checkout(c, "9000000001", "Race", [{"product_id": products["Bread"], "quantity": 1}]).status_code

    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(go, range(6)))
    assert codes == [200] * 6
    assert db.query(models.Customer).filter_by(phone="9000000001").count() == 1


@pytest.mark.parametrize("payload, status", [
    ({"items": [{"product_id": 0, "quantity": 1, "discount": 100}]}, 422),  # discount > price (product filled in below)
    ({"items": []}, 422),
    ({"items": [{"product_id": 999, "quantity": 1}]}, 400),
    ({"customer_phone": "12345"}, 422),
])
def test_checkout_validation(login, products, payload, status):
    cashier = login("cashier")
    body = {"customer_phone": "9876543210", "customer_name": "P",
            "items": [{"product_id": products["Bread"], "quantity": 1}], **payload}
    if body["items"] and body["items"][0]["product_id"] == 0:
        body["items"][0]["product_id"] = products["Bread"]
    assert cashier.post("/api/billing/checkout", json=body).status_code == status


def test_history_and_directory(login, products):
    cashier = login("cashier")
    checkout(cashier, "9876543210", "Priya", [{"product_id": products["Milk 1L"], "quantity": 1}])
    checkout(cashier, "9876543210", "Priya", [{"product_id": products["Bread"], "quantity": 1}])

    accountant = login("accountant")
    rows = accountant.get("/api/customers/directory", params={"search": "+91 98765 43210"}).json()
    assert len(rows) == 1 and rows[0]["visits"] == 2
    assert len(accountant.get("/api/customers/directory", params={"search": "priya"}).json()) == 1

    history = accountant.get(f"/api/customers/{rows[0]['id']}/history").json()
    assert [b["items"][0]["name"] for b in history["bills"]] == ["Bread", "Milk 1L"]  # newest first


def test_billing_permissions(login):
    accountant = login("accountant")
    assert accountant.post("/api/billing/checkout", json={}).status_code == 403
    assert accountant.get("/api/billing/customers/lookup", params={"phone": "9876543210"}).status_code == 403


def test_credit_customer_list_excludes_walk_in_shoppers(login, products, db):
    db.add(models.Customer(name="Old Credit Co", credit_limit=5000))
    db.commit()
    cashier = login("cashier")
    checkout(cashier, "9876543210", "Walk-in", [{"product_id": products["Bread"], "quantity": 1}])
    assert [c["name"] for c in cashier.get("/api/customers").json()] == ["Old Credit Co"]
