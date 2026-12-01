"""Mobile number fields accept exactly 10 digits starting with 6-9 - the same rule the UI enforces."""
import pytest

from app import models

BAD = ["98765 43210", "+919876543210", "09876543210", "987654321", "98765432101", "98765abcde", "98765-43210",
       "5876543210", "0000000000", ""]


@pytest.fixture
def product(db):
    p = models.Product(name="Bread", category="Bakery", price=45)
    db.add(p)
    db.commit()
    return p.id


@pytest.mark.parametrize("phone", BAD)
def test_checkout_rejects_invalid_mobile(login, product, phone):
    r = login("cashier").post("/api/billing/checkout", json={
        "customer_phone": phone, "customer_name": "A", "items": [{"product_id": product, "quantity": 1}]})
    assert r.status_code == 422
    assert "10-digit mobile number" in r.json()["detail"][0]["msg"]


@pytest.mark.parametrize("phone", BAD)
def test_lookup_rejects_invalid_mobile(login, phone):
    r = login("cashier").get("/api/billing/customers/lookup", params={"phone": phone})
    assert r.status_code == 422
    assert "10-digit mobile number" in r.json()["detail"]


@pytest.mark.parametrize("phone", [p for p in BAD if p])
def test_customer_forms_reject_invalid_mobile(login, phone):
    owner = login("owner")
    assert owner.post("/api/customers", json={"name": "A", "credit_limit": 10, "phone": phone}).status_code == 422
    cid = owner.post("/api/customers", json={"name": "B", "credit_limit": 10, "phone": "9123456780"}).json()["id"]
    assert owner.patch(f"/api/customers/{cid}", json={"phone": phone}).status_code == 422
    assert owner.put(f"/api/customers/{cid}", json={"name": "B", "credit_limit": 10, "phone": phone}).status_code == 422


@pytest.mark.parametrize("phone", ["6000000000", "7123456789", "8999999999", "9876543210"])
def test_valid_mobiles_are_accepted(login, product, phone):
    cashier = login("cashier")
    r = cashier.post("/api/billing/checkout", json={
        "customer_phone": phone, "customer_name": "A", "items": [{"product_id": product, "quantity": 1}]})
    assert r.status_code == 200 and r.json()["customer"]["phone"] == phone
    assert cashier.get("/api/billing/customers/lookup", params={"phone": phone}).json()["found"] is True


def test_new_customer_needs_a_mobile_number(login):
    owner = login("owner")
    for phone in ("", "   ", None):
        r = owner.post("/api/customers", json={"name": "A", "credit_limit": 10, "phone": phone})
        assert r.status_code == 422 and "Mobile number is required" in str(r.json()["detail"])
    assert owner.post("/api/customers", json={"name": "A", "credit_limit": 10}).status_code == 422
