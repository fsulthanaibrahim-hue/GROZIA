"""Edit/delete endpoints added so every screen's create-edit-delete works end to end."""
from datetime import datetime, timedelta, timezone

from app import models
from tests.conftest import clock_in

PRODUCT = {"name": "Milk 1L", "category": "Dairy", "price": 62.5, "gst_rate": 5}


def make_product(client, **over):
    r = client.post("/api/products", json={**PRODUCT, **over})
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ------------------------------------------------------------------ products

def test_edit_product(login, db):
    owner = login("owner")
    pid = make_product(owner)
    r = owner.put(f"/api/products/{pid}", json={"name": "Milk 500ml", "category": "Dairy", "price": 32, "gst_rate": 5,
                                                "reorder_level": 4})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["price"], r.json()["reorder_level"]) == ("Milk 500ml", 32.0, 4)
    entry = db.query(models.AuditLog).filter_by(action="UPDATE_PRODUCT").one()
    assert "price: 62.50 -> 32" in entry.details and entry.user_email == "owner@test.local"


def test_edit_product_validation(login):
    owner = login("owner")
    pid = make_product(owner)
    assert owner.put(f"/api/products/{pid}", json={**PRODUCT, "price": 0}).status_code == 422
    assert owner.put("/api/products/999", json=PRODUCT).status_code == 404


def test_deactivate_hides_product_from_listing_and_billing(login):
    owner = login("owner")
    clock_in(owner)  # D1: the Owner sells only during its own open shift
    pid = make_product(owner)
    assert owner.delete(f"/api/products/{pid}").status_code == 200
    assert owner.get("/api/products").json() == []
    assert [p["id"] for p in owner.get("/api/products", params={"include_inactive": True}).json()] == [pid]
    assert owner.get("/api/billing/products", params={"q": "milk"}).json() == []

    r = owner.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A",
                                                  "items": [{"product_id": pid, "quantity": 1}]})
    assert r.status_code == 409 and "No longer on sale" in r.json()["detail"]

    assert owner.post(f"/api/products/{pid}/restore").json()["is_active"] is True
    assert len(owner.get("/api/billing/products", params={"q": "milk"}).json()) == 1


def test_deactivated_product_keeps_bill_history(login):
    owner = login("owner")
    clock_in(owner)  # D1: the Owner sells only during its own open shift
    pid = make_product(owner)
    bill = owner.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A",
                                                     "items": [{"product_id": pid, "quantity": 1}]}).json()["bill"]
    owner.delete(f"/api/products/{pid}")
    assert owner.get(f"/api/bills/{bill['id']}").json()["items"][0]["name"] == "Milk 1L"


def test_product_search_and_limit(login):
    owner = login("owner")
    make_product(owner, name="Bread", category="Bakery")
    make_product(owner, name="Butter", category="Dairy")
    assert [p["name"] for p in owner.get("/api/products", params={"search": "bak"}).json()] == ["Bread"]
    assert len(owner.get("/api/products", params={"search": "dairy"}).json()) == 1


def test_cashier_cannot_change_products(login):
    owner = login("owner")
    pid = make_product(owner)
    cashier = login("cashier")
    assert cashier.put(f"/api/products/{pid}", json=PRODUCT).status_code == 403
    assert cashier.delete(f"/api/products/{pid}").status_code == 403
    assert cashier.post(f"/api/products/{pid}/restore").status_code == 403


# ------------------------------------------------------------------ credit customers

def test_credit_customer_edit_and_delete(login):
    owner = login("owner")
    cid = owner.post("/api/customers", json={"name": "Rahul", "credit_limit": 5000, "phone": "9123456780"}).json()["id"]
    r = owner.put(f"/api/customers/{cid}", json={"name": "Rahul K", "credit_limit": 7500, "phone": "9876543210"})
    assert r.status_code == 200
    assert r.json() == {"id": cid, "name": "Rahul K", "phone": "9876543210", "credit_limit": 7500.0}
    assert owner.delete(f"/api/customers/{cid}").status_code == 200
    assert owner.get("/api/customers").json() == []


def test_customer_phone_must_stay_unique(login):
    owner = login("owner")
    owner.post("/api/customers", json={"name": "A", "credit_limit": 10, "phone": "9876543210"})
    bid = owner.post("/api/customers", json={"name": "B", "credit_limit": 10, "phone": "9123456780"}).json()["id"]
    r = owner.put(f"/api/customers/{bid}", json={"name": "B", "credit_limit": 10, "phone": "9876543210"})
    assert r.status_code == 409


def test_customer_with_bills_cannot_be_deleted(login, db):
    owner = login("owner")
    clock_in(owner)  # D1: the Owner sells only during its own open shift
    pid = make_product(owner)
    bill = owner.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya",
                                                     "items": [{"product_id": pid, "quantity": 1}]}).json()
    cust = db.get(models.Customer, bill["customer"]["id"])
    cust.credit_limit = 1000  # make it a credit account
    db.commit()
    r = owner.delete(f"/api/customers/{cust.id}")
    assert r.status_code == 409 and "1 bill" in r.json()["detail"]
    r = owner.put(f"/api/customers/{cust.id}", json={"name": "Priya", "credit_limit": 1000, "phone": ""})
    assert r.status_code == 409  # cannot drop the phone of a customer with bills


def test_cashier_cannot_edit_customers(login):
    owner = login("owner")
    cid = owner.post("/api/customers", json={"name": "Rahul", "credit_limit": 5000, "phone": "9123456780"}).json()["id"]
    cashier = login("cashier")
    assert cashier.put(f"/api/customers/{cid}", json={"name": "X", "credit_limit": 1}).status_code == 403
    assert cashier.delete(f"/api/customers/{cid}").status_code == 403


# ------------------------------------------------------------------ complaints

def test_complaint_lifecycle(login, db):
    manager = login("manager")
    cid = manager.post("/api/complaints", json={"customer_name": "Anu", "description": "Stale bread",
                                                "category": "quality"}).json()["id"]
    listed = manager.get("/api/complaints").json()
    assert listed[0]["status"] == "open" and listed[0]["created_at"].endswith("+00:00")

    assert manager.patch(f"/api/complaints/{cid}", json={"status": "replied"}).json()["status"] == "replied"
    assert manager.patch(f"/api/complaints/{cid}", json={"status": "resolved"}).json()["status"] == "resolved"
    assert manager.patch(f"/api/complaints/{cid}", json={"status": "closed"}).status_code == 422
    assert db.query(models.AuditLog).filter_by(action="UPDATE_COMPLAINT").count() == 2

    assert manager.delete(f"/api/complaints/{cid}").status_code == 403  # Owner only
    owner = login("owner")
    assert owner.delete(f"/api/complaints/{cid}").status_code == 200
    assert owner.get("/api/complaints").json() == []


def test_complaint_validation(login):
    manager = login("manager")
    assert manager.post("/api/complaints", json={"customer_name": "A", "description": "x",
                                                 "category": "nonsense"}).status_code == 422
    assert manager.post("/api/complaints", json={"customer_name": " ", "description": "x",
                                                 "category": "other"}).status_code == 422
    assert manager.patch("/api/complaints/999", json={"status": "resolved"}).status_code == 404


# ------------------------------------------------------------------ settings: page access

def test_owner_manages_page_access(login, db):
    owner = login("owner")
    assert "billing" in owner.get("/api/pages").json()
    users = owner.get("/api/users").json()
    cashier_id = login("cashier") and next(u["id"] for u in owner.get("/api/users").json() if u["role"] == "Cashier")
    r = owner.put(f"/api/users/{cashier_id}/pages", json={"pages": ["billing", "complaints"]})
    assert r.json()["pages"] == ["billing", "complaints"]
    assert owner.put(f"/api/users/{cashier_id}/pages", json={"pages": ["nope"]}).status_code == 400
    assert users  # list endpoint works


def test_owner_cannot_lock_themselves_out(login):
    owner = login("owner")
    me = owner.get("/api/me").json()
    r = owner.put(f"/api/users/{me['id']}/pages", json={"pages": ["products"]})
    assert r.status_code == 400
    assert "settings" in owner.get("/api/me").json()["pages"]


def test_only_owner_manages_access(login):
    manager = login("manager")
    assert manager.get("/api/users").status_code == 403
    assert manager.get("/api/pages").status_code == 403


# ------------------------------------------------------------------ dashboard sales (real data, IST windows)

def test_dashboard_sales_windows(login, db):
    owner = login("owner")
    clock_in(owner)  # D1: the Owner sells only during its own open shift
    pid = make_product(owner, price=100)
    for _ in range(2):
        owner.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A",
                                                  "items": [{"product_id": pid, "quantity": 1}]})
    old = db.query(models.Bill).first()
    old.created_at = datetime.now(timezone.utc) - timedelta(days=9)
    db.commit()
    stats = owner.get("/api/dashboard/stats").json()
    assert (stats["sales_today"], stats["bills_today"]) == (100.0, 1)
    assert (stats["sales_last_7_days"], stats["sales_previous_7_days"]) == (100.0, 100.0)
    assert stats["low_stock"] == 0  # no product has a counted stock at or below its reorder level
    assert login("cashier").get("/api/dashboard/stats").status_code == 403
