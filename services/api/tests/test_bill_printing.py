import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app import models
from app.services.billing import allocate_bill_discount


@pytest.fixture
def products(db):
    items = [
        models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5),
        models.Product(name="Basmati Rice 5kg", category="Grocery", price=549, gst_rate=18),
        models.Product(name="Bread", category="Bakery", price=45),  # GST rate not configured
    ]
    db.add_all(items)
    db.commit()
    return {p.name: p.id for p in items}


def pay(client, products, **extra):
    body = {
        "customer_phone": "9876543210",
        "customer_name": "Priya Sharma",
        "items": [
            {"product_id": products["Milk 1L"], "quantity": 2, "discount": 5},
            {"product_id": products["Basmati Rice 5kg"], "quantity": 1},
        ],
        "bill_discount": 10,
        "payment_method": "cash",
        **extra,
    }
    return client.post("/api/billing/checkout", json=body)


def counts(db):
    db.expire_all()
    return (db.query(models.Bill).count(), db.query(models.BillItem).count(), db.query(models.Customer).count())


def test_totals_are_unchanged_and_gst_is_the_included_part(login, products):
    bill = pay(login("cashier"), products, amount_tendered=700).json()["bill"]

    # Same figures as before GST existed: prices are GST-inclusive.
    assert (bill["subtotal"], bill["discount_total"], bill["total"]) == (674.0, 15.0, 659.0)

    # Bill discount of 10 split 120 : 549 -> 1.79 + 8.21
    assert [i["gst_rate"] for i in bill["items"]] == [5.0, 18.0]
    assert [i["tax_amount"] for i in bill["items"]] == [5.63, 82.49]  # 118.21*5/105, 540.79*18/118
    tax = bill["tax"]
    assert tax["inclusive"] is True
    assert tax["rows"] == [
        {"rate": 5.0, "taxable_value": 112.58, "cgst": 2.82, "sgst": 2.81, "tax": 5.63},
        {"rate": 18.0, "taxable_value": 458.30, "cgst": 41.25, "sgst": 41.24, "tax": 82.49},
    ]
    assert tax["total_tax"] == 88.12
    # taxable value + GST adds back up to the amount paid
    assert round(sum(r["taxable_value"] + r["tax"] for r in tax["rows"]), 2) == bill["total"]


def test_items_without_a_gst_rate_are_reported_not_guessed(login, products):
    cashier = login("cashier")
    bill = cashier.post("/api/billing/checkout", json={
        "customer_phone": "9876543210", "customer_name": "P",
        "items": [{"product_id": products["Bread"], "quantity": 2}]}).json()["bill"]
    assert bill["items"][0]["gst_rate"] is None and bill["items"][0]["tax_amount"] is None
    assert bill["tax"]["rows"] == [] and bill["tax"]["items_without_rate"] == 1


def test_discount_allocation_always_adds_up():
    lines = [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]
    shares = allocate_bill_discount(lines, Decimal("10.00"))
    assert sum(shares) == Decimal("10.00")
    assert allocate_bill_discount(lines, Decimal("0")) == [Decimal("0.00")] * 3


def test_payment_details_and_status(login, products):
    cashier = login("cashier")
    cash = pay(cashier, products, amount_tendered=700).json()["bill"]
    assert cash["payment_status"] == "paid"
    assert (cash["amount_tendered"], cash["change_due"]) == (700.0, 41.0)

    upi = pay(cashier, products, payment_method="upi", payment_reference=" UPI-123 ", amount_tendered=999).json()["bill"]
    assert upi["payment_reference"] == "UPI-123"
    assert upi["amount_tendered"] is None and upi["change_due"] is None


def test_cash_short_of_total_creates_no_bill(login, products, db):
    cashier = login("cashier")
    r = pay(cashier, products, amount_tendered=500)
    assert r.status_code == 422
    assert "less than the bill total" in r.json()["detail"]
    assert counts(db) == (0, 0, 0)


def test_same_transaction_id_returns_the_original_bill(login, products, db):
    cashier = login("cashier")
    txn = str(uuid.uuid4())
    first = pay(cashier, products, client_txn_id=txn).json()
    after_first = counts(db)
    again = pay(cashier, products, client_txn_id=txn).json()
    assert again["replayed"] is True and first["replayed"] is False
    assert again["bill"]["id"] == first["bill"]["id"]
    assert counts(db) == after_first == (1, 2, 1)


def test_simultaneous_submissions_with_one_transaction_id_create_one_bill(app, login, products, db):
    login("cashier")
    txn = str(uuid.uuid4())

    def go(_):
        with TestClient(app) as c:
            c.post("/api/login", json={"email": "cashier@test.local", "password": "password123"})
            r = pay(c, products, client_txn_id=txn)
            return r.status_code, r.json()["bill"]["id"]

    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(go, range(5)))
    assert {code for code, _ in results} == {200}
    assert len({bill_id for _, bill_id in results}) == 1
    assert counts(db)[0] == 1


@pytest.mark.parametrize("paper", ["80mm", "58mm", "a4"])
def test_pdf_download_for_each_paper_size(login, products, paper):
    cashier = login("cashier")
    bill_id = pay(cashier, products).json()["bill"]["id"]
    r = cashier.get(f"/api/bills/{bill_id}/pdf", params={"paper": paper})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert f'filename="GZ-{bill_id:06d}-{paper}.pdf"' in r.headers["content-disposition"]


def test_pdf_and_reprint_never_change_the_database(login, products, db):
    cashier = login("cashier")
    bill_id = pay(cashier, products).json()["bill"]["id"]
    db.expire_all()
    before = counts(db) + (db.query(models.AuditLog).count(),)
    for _ in range(3):
        assert cashier.get(f"/api/bills/{bill_id}").status_code == 200
        assert cashier.get(f"/api/bills/{bill_id}/pdf", params={"copy": "duplicate"}).status_code == 200
        assert cashier.get("/api/bills").status_code == 200
    db.expire_all()
    assert counts(db) + (db.query(models.AuditLog).count(),) == before


def test_pdf_validation(login, products):
    cashier = login("cashier")
    bill_id = pay(cashier, products).json()["bill"]["id"]
    assert cashier.get(f"/api/bills/{bill_id}/pdf", params={"paper": "letter"}).status_code == 422
    assert cashier.get("/api/bills/999/pdf").status_code == 404


def test_billing_history_search(login, products):
    cashier = login("cashier")
    first = pay(cashier, products).json()["bill"]
    pay(cashier, products, customer_phone="9123456780", customer_name="Arjun Rao")

    assert [b["bill_number"] for b in cashier.get("/api/bills").json()] == ["GZ-000002", "GZ-000001"]
    assert [b["id"] for b in cashier.get("/api/bills", params={"search": first["bill_number"]}).json()] == [first["id"]]
    assert [b["customer"]["name"] for b in cashier.get("/api/bills", params={"search": "91234"}).json()] == ["Arjun Rao"]
    assert [b["customer"]["name"] for b in cashier.get("/api/bills", params={"search": "priya"}).json()] == ["Priya Sharma"]
    assert len(cashier.get("/api/bills", params={"before_id": 2}).json()) == 1


def test_history_permissions(client, login, make_user):
    assert client.get("/api/bills").status_code == 401
    assert login("accountant").get("/api/bills").status_code == 200  # customers page
    make_user("complaints@test.local", "Store Manager", ["complaints"])
    other = TestClient(client.app)
    other.post("/api/login", json={"email": "complaints@test.local", "password": "password123"})
    assert other.get("/api/bills").status_code == 403
    assert other.get("/api/shop-profile").status_code == 403


def test_shop_profile_comes_from_environment(login, monkeypatch):
    monkeypatch.setenv("SHOP_ADDRESS", "12 Market Road, Kochi")
    monkeypatch.setenv("SHOP_GSTIN", "32ABCDE1234F1Z5")
    monkeypatch.delenv("SHOP_PHONE", raising=False)
    profile = login("cashier").get("/api/shop-profile").json()
    assert profile["name"] == "GROZIA"
    assert profile["address"] == "12 Market Road, Kochi"
    assert profile["gstin"] == "32ABCDE1234F1Z5"
    assert profile["phone"] == ""


def test_product_gst_rate(login):
    owner = login("owner")
    assert owner.post("/api/products", json={"name": "Soap", "category": "Grocery", "price": 40, "gst_rate": 18}).status_code == 200
    assert owner.get("/api/products").json()[0]["gst_rate"] == 18.0
    assert owner.post("/api/products", json={"name": "X", "category": "Y", "price": 1, "gst_rate": 101}).status_code == 422


# ------------------------------------------------------------------ only cashiers print

@pytest.mark.parametrize("role", ["owner", "manager", "accountant"])
def test_other_roles_view_bills_but_cannot_print(login, products, db, role):
    bill = pay(login("cashier"), products, amount_tendered=700).json()["bill"]
    viewer = login(role)
    # viewing is unchanged: the bill with items, payment, discounts and taxes, in history and search
    b = viewer.get(f"/api/bills/{bill['id']}").json()
    assert (b["total"], b["discount_total"], b["payment_method"], len(b["items"])) == (bill["total"], bill["discount_total"], "cash", 2)
    assert b["tax"] == bill["tax"] and b["subtotal"] == bill["subtotal"]
    assert viewer.get("/api/bills", params={"search": bill["bill_number"]}).json()[0]["id"] == bill["id"]
    # printing is refused server-side, whatever the UI shows
    r = viewer.post(f"/api/bills/{bill['id']}/print", json={"copy": "duplicate", "paper": "80mm"})
    assert r.status_code == 403 and "Only cashiers" in r.json()["detail"]
    assert viewer.get(f"/api/bills/{bill['id']}/pdf").status_code == 403
    assert viewer.get(f"/api/bills/{bill['id']}/pdf", params={"copy": "duplicate", "paper": "a4"}).status_code == 403
    assert db.query(models.AuditLog).filter_by(action="PRINT_BILL").count() == 0


def test_cashier_prints_and_each_print_is_recorded(login, products, db):
    cashier = login("cashier")
    bill = pay(cashier, products, amount_tendered=700).json()["bill"]
    r = cashier.post(f"/api/bills/{bill['id']}/print", json={"copy": "original", "paper": "58mm"})
    assert r.status_code == 200 and r.json() == {"bill_id": bill["id"], "bill_number": bill["bill_number"], "copy": "original", "paper": "58mm"}
    assert cashier.post(f"/api/bills/{bill['id']}/print", json={"copy": "duplicate"}).status_code == 200
    logs = [l.details for l in db.query(models.AuditLog).filter_by(action="PRINT_BILL").order_by(models.AuditLog.id)]
    assert logs == [f"{bill['bill_number']} original on 58mm", f"{bill['bill_number']} duplicate on 80mm"]
    assert cashier.post("/api/bills/999/print", json={}).status_code == 404
    assert cashier.post(f"/api/bills/{bill['id']}/print", json={"paper": "letter"}).status_code == 422
    assert cashier.get(f"/api/bills/{bill['id']}/pdf").content.startswith(b"%PDF")
    # printing never changes the bill
    assert cashier.get(f"/api/bills/{bill['id']}").json()["total"] == bill["total"]


def test_print_needs_a_billing_page_too(client, login, products, make_user):
    bill = pay(login("cashier"), products, amount_tendered=700).json()["bill"]
    make_user("cashier2@test.local", "Cashier", ["complaints"])  # a cashier without billing/customers/accounts
    other = TestClient(client.app)
    other.post("/api/login", json={"email": "cashier2@test.local", "password": "password123"})
    assert other.post(f"/api/bills/{bill['id']}/print", json={}).status_code == 403
    assert client.post(f"/api/bills/{bill['id']}/print", json={}).status_code == 401
