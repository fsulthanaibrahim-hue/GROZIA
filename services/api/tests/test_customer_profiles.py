"""Customer profiles: full contact details, partial edits, validation, permissions, and editing the customer from
inside the returns workflow without creating a second customer or touching the bill / return."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import models

FULL = {
    "name": "  Priya   Menon ", "phone": "9876543210", "email": " Priya.Menon@Example.COM ",
    "address": "Rose Villa, MG Road", "city": "Kochi", "state": "kerala", "country": "india",
    "postal_code": "682016", "date_of_birth": "1990-05-17", "notes": "Prefers UPI",
}


@pytest.fixture
def product(db):
    p = models.Product(name="Milk 1L", category="Dairy", price=60, gst_rate=5, cost_price=50)
    db.add(p)
    db.commit()
    return p.id


def checkout(client, product, phone="9876543210", name="Priya"):
    r = client.post("/api/billing/checkout", json={"customer_phone": phone, "customer_name": name, "payment_method": "cash",
                                                   "amount_tendered": 500, "items": [{"product_id": product, "quantity": 2}]})
    assert r.status_code == 200, r.text
    return r.json()["bill"]


# ------------------------------------------------------------------ 1-2. create

def test_create_with_all_details_is_cleaned_and_saved(login, db):
    owner = login("owner")
    r = owner.post("/api/customers", json=FULL)
    assert r.status_code == 200, r.text
    c = r.json()["customer"]
    assert c["name"] == "Priya Menon" and c["email"] == "priya.menon@example.com"
    assert (c["state"], c["country"], c["postal_code"]) == ("Kerala", "India", "682016")
    assert c["date_of_birth"] == "1990-05-17" and c["notes"] == "Prefers UPI" and c["created_at"]
    row = db.get(models.Customer, c["id"])
    assert (row.city, row.address, row.credit_limit) == ("Kochi", "Rose Villa, MG Road", 0)
    # 11. a fresh read (as after a page refresh) returns the same details
    again = owner.get(f"/api/customers/{c['id']}").json()["customer"]
    assert {k: again[k] for k in c if k != "updated_at"} == {k: c[k] for k in c if k != "updated_at"}
    # a customer without a credit limit is listed in the directory, not among credit accounts
    assert [x["id"] for x in owner.get("/api/customers/directory").json()] == [c["id"]]
    assert owner.get("/api/customers").json() == []


def test_create_with_only_required_details(login):
    owner = login("owner")
    r = owner.post("/api/customers", json={"name": "Anu", "phone": "9123456780", "email": "  ", "city": "", "date_of_birth": ""})
    assert r.status_code == 200, r.text
    c = r.json()["customer"]
    assert all(c[k] is None for k in ("email", "address", "city", "state", "country", "postal_code", "date_of_birth", "notes"))


@pytest.mark.parametrize("body, message", [
    ({"name": "   "}, "Full name is required"),
    ({"phone": "12345"}, "10-digit mobile"),
    ({"phone": ""}, "Mobile number is required"),
    ({"email": "priya@"}, "valid email"),
    ({"email": "pri ya@x.com"}, "valid email"),
    ({"country": "India", "postal_code": "68201"}, "6 digits"),
    ({"country": "India", "postal_code": "082016"}, "6 digits"),
    ({"country": "India", "state": "Kerela"}, "state or union territory"),
    ({"postal_code": "@@@"}, "postal code"),
    ({"date_of_birth": "2999-01-01"}, "future"),
    ({"date_of_birth": "1850-01-01"}, "after 1900"),
    ({"notes": "x" * 1001}, "at most 1000"),
    ({"credit_limit": -1}, "greater than or equal"),
    ({"gender": "x"}, "Extra inputs"),
])
def test_create_validation(login, body, message):
    r = login("owner").post("/api/customers", json={"name": "Anu", "phone": "9123456780", **body})
    assert r.status_code == 422
    assert message in str(r.json()["detail"])


def test_foreign_postal_code_and_free_text_state(login):
    r = login("owner").post("/api/customers", json={"name": "Sam", "phone": "9123456780", "country": "United Kingdom",
                                                   "state": "Greater London", "postal_code": "sw1a 1aa"})
    assert r.status_code == 200, r.text
    assert (r.json()["customer"]["state"], r.json()["customer"]["postal_code"]) == ("Greater London", "SW1A 1AA")


def test_database_constraints_back_up_the_api(db):
    for bad in ({"email": "Not-An-Email"}, {"country": "India", "postal_code": "12"}, {"city": "  "}, {"phone": "12345"}, {"name": " "}):
        db.add(models.Customer(**{"name": "X", "phone": "9000000001", **bad}))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


# ------------------------------------------------------------------ 3-4. edit (partial)

def test_edit_email_only_keeps_everything_else(login, db):
    owner = login("owner")
    cid = owner.post("/api/customers", json=FULL).json()["id"]
    r = owner.patch(f"/api/customers/{cid}", json={"email": "new@example.com"})
    assert r.status_code == 200, r.text
    c = r.json()["customer"]
    assert r.json()["changed"] == ["email"]
    assert c["email"] == "new@example.com" and c["city"] == "Kochi" and c["postal_code"] == "682016" and c["updated_at"]
    log = db.query(models.AuditLog).filter(models.AuditLog.action == "UPDATE_CUSTOMER").one()
    assert "Email address" in log.details


def test_edit_address_and_location(login):
    owner = login("owner")
    cid = owner.post("/api/customers", json=FULL).json()["id"]
    r = owner.patch(f"/api/customers/{cid}", json={"address": "12 Lake View", "city": "Chennai", "state": "Tamil Nadu",
                                                   "postal_code": "600001"})
    assert r.status_code == 200, r.text
    c = owner.get(f"/api/customers/{cid}").json()["customer"]
    assert (c["address"], c["city"], c["state"], c["postal_code"], c["email"]) == (
        "12 Lake View", "Chennai", "Tamil Nadu", "600001", "priya.menon@example.com")


def test_edit_checks_the_whole_record(login):
    owner = login("owner")
    cid = owner.post("/api/customers", json=FULL).json()["id"]  # country India
    assert owner.patch(f"/api/customers/{cid}", json={"postal_code": "AB12"}).status_code == 422  # not an Indian PIN
    assert owner.patch(f"/api/customers/{cid}", json={"name": ""}).status_code == 422
    assert owner.patch(f"/api/customers/{cid}", json={"phone": None}).status_code == 422  # cannot remove the mobile
    r = owner.patch(f"/api/customers/{cid}", json={"email": "", "notes": None})  # optional details can be removed
    assert r.status_code == 200 and r.json()["customer"]["email"] is None and r.json()["customer"]["notes"] is None


def test_edit_cannot_take_another_customers_mobile(login):
    owner = login("owner")
    owner.post("/api/customers", json={"name": "A", "phone": "9123456780"})
    bid = owner.post("/api/customers", json={"name": "B", "phone": "9123456781"}).json()["id"]
    assert owner.patch(f"/api/customers/{bid}", json={"phone": "9123456780"}).status_code == 409
    assert owner.post("/api/customers", json={"name": "C", "phone": "9123456780"}).status_code == 409


def test_profile_has_purchase_payment_balance_and_returns(login, product):
    cashier, owner = login("cashier"), login("owner")
    bill = checkout(cashier, product)
    line = cashier.get(f"/api/returns/bills/{bill['id']}").json()["lines"][0]
    assert cashier.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": line["bill_item_id"],
                                              "quantity": 1, "reason": "damaged"}).status_code == 201
    p = owner.get(f"/api/customers/{bill['customer']['id']}").json()
    assert p["summary"]["visits"] == 1 and p["summary"]["total_paid"] == 120 and p["summary"]["outstanding"] == 0
    assert [r["product_name"] for r in p["returns"]] == ["Milk 1L"] and p["returns"][0]["bill_number"] == bill["bill_number"]
    assert p["can"] == {"edit": True, "edit_credit_limit": True}
    assert owner.get("/api/customers/999999").status_code == 404


# ------------------------------------------------------------------ 5-10. returns workflow

def test_return_shows_customer_with_email(login, product):
    owner, cashier = login("owner"), login("cashier")
    owner.post("/api/customers", json=FULL)
    bill = checkout(cashier, product, name="Priya Menon")  # same mobile: the existing customer is used
    d = cashier.get(f"/api/returns/bills/{bill['id']}").json()
    assert d["bill"]["customer"]["email"] == "priya.menon@example.com" and d["bill"]["customer"]["city"] == "Kochi"
    assert d["can_edit_customer"] is True


def test_add_missing_email_during_return_keeps_return_and_creates_no_customer(login, product, db):
    cashier, manager = login("cashier"), login("manager")
    bill = checkout(cashier, product)
    d = cashier.get(f"/api/returns/bills/{bill['id']}").json()
    assert d["bill"]["customer"]["email"] is None
    line = d["lines"][0]
    rid = cashier.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": line["bill_item_id"], "quantity": 1,
                                             "reason": "damaged", "description": "Leaking"}).json()["id"]
    before = cashier.get(f"/api/returns/{rid}").json()

    r = cashier.patch(f"/api/returns/bills/{bill['id']}/customer", json={"email": "priya@example.com"})
    assert r.status_code == 200, r.text
    assert r.json()["customer"]["email"] == "priya@example.com" and r.json()["customer"]["name"] == "Priya"
    assert db.query(models.Customer).count() == 1  # 10. the existing record was edited, no duplicate

    after = cashier.get(f"/api/returns/{rid}").json()
    assert after["customer"]["email"] == "priya@example.com"
    for k in ("status", "refund_amount", "reason", "description", "product", "bill"):  # 9. nothing about the return changed
        assert after[k] == before[k]
    # the bill still belongs to the same customer and its amounts are untouched
    assert manager.get(f"/api/bills/{bill['id']}").json()["total"] == bill["total"]
    assert manager.get(f"/api/bills/{bill['id']}").json()["customer"]["email"] == "priya@example.com"


def test_edit_customer_details_during_return(login, product, db):
    cashier = login("cashier")
    bill = checkout(cashier, product)
    r = cashier.patch(f"/api/returns/bills/{bill['id']}/customer",
                      json={"name": "Priya Nair", "address": "Green House", "city": "Thrissur", "state": "Kerala",
                            "country": "India", "postal_code": "680001"})
    assert r.status_code == 200, r.text
    c = db.get(models.Customer, bill["customer"]["id"])
    db.refresh(c)
    assert (c.name, c.city, c.postal_code, c.phone) == ("Priya Nair", "Thrissur", "680001", "9876543210")
    # the credit limit cannot be changed from the returns workflow
    assert cashier.patch(f"/api/returns/bills/{bill['id']}/customer", json={"credit_limit": 9999}).status_code == 422
    assert cashier.patch(f"/api/returns/bills/{bill['id']}/customer", json={"email": "bad"}).status_code == 422
    assert cashier.patch("/api/returns/bills/999999/customer", json={"email": "a@b.co"}).status_code == 404


def test_checkout_after_editing_reuses_the_customer(login, product, db):
    cashier = login("cashier")
    bill = checkout(cashier, product)
    cashier.patch(f"/api/returns/bills/{bill['id']}/customer", json={"email": "priya@example.com"})
    checkout(cashier, product)
    assert db.query(models.Customer).count() == 1
    assert db.query(models.Customer).one().email == "priya@example.com"  # contact details survive later bills


# ------------------------------------------------------------------ 12. permissions

def test_permissions_by_role(login, product, make_user):
    owner, manager, acc, cashier = login("owner"), login("manager"), login("accountant"), login("cashier")
    cid = owner.post("/api/customers", json={"name": "A", "phone": "9123456780"}).json()["id"]
    assert manager.patch(f"/api/customers/{cid}", json={"city": "Kochi"}).status_code == 200
    assert acc.patch(f"/api/customers/{cid}", json={"city": "Kollam"}).status_code == 200
    assert acc.post("/api/customers", json={"name": "B", "phone": "9123456781"}).status_code == 200
    # Cashier: adds and edits contact details on the Customers page; never the credit limit (checked by the API)
    assert cashier.post("/api/customers", json={"name": "C", "phone": "9123456782"}).status_code == 200
    assert cashier.post("/api/customers", json={"name": "D", "phone": "9123456783", "credit_limit": 100}).status_code == 403
    assert cashier.patch(f"/api/customers/{cid}", json={"email": "a@b.co"}).status_code == 200
    assert cashier.patch(f"/api/customers/{cid}", json={"credit_limit": 999}).status_code == 403
    assert cashier.get(f"/api/customers/{cid}").json()["can"] == {"edit": True, "edit_credit_limit": False}
    assert cashier.get(f"/api/customers/{cid}").status_code == 200

    bill = checkout(cashier, product)
    url = f"/api/returns/bills/{bill['id']}/customer"
    assert cashier.patch(url, json={"email": "p@x.co"}).status_code == 200   # handles returns
    assert manager.patch(url, json={"email": "q@x.co"}).status_code == 200   # reviews returns (Manager)
    assert owner.patch(url, json={"email": "r@x.co"}).status_code == 200     # reviews returns (Owner)
    assert acc.patch(url, json={"email": "s@x.co"}).status_code == 403       # Accountant has no returns access
    make_user("nobody@test.local", "Store Manager", ["products"])            # Manager without the alerts page
    from fastapi.testclient import TestClient
    from tests.conftest import PASSWORD
    from app.main import app
    with TestClient(app) as other:
        other.post("/api/login", json={"email": "nobody@test.local", "password": PASSWORD})
        assert other.patch(url, json={"email": "t@x.co"}).status_code == 403
        assert other.patch(f"/api/customers/{cid}", json={"email": "t@x.co"}).status_code == 403
    with TestClient(app) as anon:
        assert anon.patch(url, json={"email": "t@x.co"}).status_code == 401
        assert anon.patch(f"/api/customers/{cid}", json={"email": "t@x.co"}).status_code == 401


def test_migration_kept_existing_customers(db):
    cols = {r[0] for r in db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'customers'"))}
    assert {"name", "phone", "credit_limit", "email", "address", "city", "state", "country", "postal_code",
            "date_of_birth", "notes", "created_at", "updated_at"} <= cols
    assert "gender" not in cols and "full_name" not in cols  # existing columns reused, nothing duplicated
