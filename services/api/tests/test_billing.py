from concurrent.futures import ThreadPoolExecutor

import pytest

from app import models
from tests.conftest import clock_in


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

    lookup = cashier.get("/api/billing/customers/lookup", params={"phone": "9876543210"}).json()
    assert lookup == {"found": False, "phone": "9876543210"}

    r = checkout(cashier, "9876543210", "  Priya   Sharma ", [
        {"product_id": products["Milk 1L"], "quantity": 2, "discount": 5},
        {"product_id": products["Basmati Rice 5kg"], "quantity": 1, "unit_price": 1},  # client price ignored
    ], bill_discount=10, payment_method="upi")
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["new_customer"] is True
    assert first["customer"]["name"] == "Priya Sharma"
    assert (first["bill"]["subtotal"], first["bill"]["discount_total"], first["bill"]["total"]) == (674.0, 15.0, 659.0)

    lookup = cashier.get("/api/billing/customers/lookup", params={"phone": "9876543210"}).json()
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


# ------------------------------------------------------------------ discounts are never negative

@pytest.mark.parametrize("field, value, message", [
    ("item", -5, "Item discount cannot be negative"),
    ("item", "-5", "Item discount cannot be negative"),
    ("item", -0.01, "Item discount cannot be negative"),
    ("bill", -10, "Bill discount cannot be negative"),
    ("bill", "-10.50", "Bill discount cannot be negative"),
    ("item", 1.555, "Item discount can have at most 2 decimal places (paise)"),
    ("bill", "abc", "Bill discount must be an amount in rupees, like 10 or 12.50"),
    ("bill", "NaN", "Bill discount must be an amount in rupees, like 10 or 12.50"),
    ("item", True, "Item discount must be an amount in rupees"),
])
def test_invalid_discounts_are_rejected_with_a_clear_message(login, products, db, field, value, message):
    cashier = login("cashier")
    item = {"product_id": products["Milk 1L"], "quantity": 2}
    extra = {}
    if field == "item":
        item["discount"] = value
    else:
        extra["bill_discount"] = value
    r = checkout(cashier, "9876543210", "Priya", [item], **extra)
    assert r.status_code == 422
    assert r.json()["detail"][0]["msg"].removeprefix("Value error, ") == message
    assert db.query(models.Bill).count() == 0 and db.query(models.Customer).count() == 0  # nothing saved


def test_valid_discounts_still_calculate_correctly(login, products):
    """Zero, blank-equivalent and paise discounts keep subtotal - discounts = total (GST-inclusive prices)."""
    cashier = login("cashier")
    r = checkout(cashier, "9876543210", "Priya", [
        {"product_id": products["Milk 1L"], "quantity": 2, "discount": "5.50"},
        {"product_id": products["Bread"], "quantity": 1, "discount": 0},
        {"product_id": products["Basmati Rice 5kg"], "quantity": 1},
    ], bill_discount="10.25")
    assert r.status_code == 200, r.text
    b = r.json()["bill"]
    assert (b["subtotal"], b["bill_discount"], b["discount_total"], b["total"]) == (719.0, 10.25, 15.75, 703.25)
    assert [i["discount"] for i in b["items"]] == [5.5, 0.0, 0.0]
    # a discount equal to the whole amount is allowed (free item), more than it is not. A cashier needs an
    # Owner / Store Manager approval above their limit (tests/test_cashier_module.py), so the Owner bills these.
    owner = login("owner")
    clock_in(owner)                                     # D1: the Owner sells only during its own open shift
    assert checkout(owner, "9876543210", "Priya", [{"product_id": products["Bread"], "quantity": 1, "discount": 45}]).status_code == 200
    assert checkout(owner, "9876543210", "Priya", [{"product_id": products["Bread"], "quantity": 1, "discount": "45.01"}]).status_code == 422


def test_database_refuses_negative_discounts(login, products, db):
    """Even code that bypasses the API cannot store a negative discount (migration 0007 CHECKs)."""
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    cashier = login("cashier")
    bill_id = checkout(cashier, "9876543210", "Priya", [{"product_id": products["Bread"], "quantity": 2}]).json()["bill"]["id"]
    for sql in ("UPDATE bill_items SET discount = -1 WHERE bill_id = :b",
                "UPDATE bill_items SET discount = 1000 WHERE bill_id = :b",       # more than the line
                "UPDATE bills SET bill_discount = -1 WHERE id = :b",
                "UPDATE bills SET discount_total = -1 WHERE id = :b",
                "UPDATE bills SET discount_total = subtotal + 1 WHERE id = :b",
                "UPDATE bills SET total = -1 WHERE id = :b"):
        with pytest.raises(IntegrityError):
            db.execute(text(sql), {"b": bill_id})
            db.flush()
        db.rollback()
