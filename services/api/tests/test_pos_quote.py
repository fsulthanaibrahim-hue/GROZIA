"""The till's live quote (POST /api/billing/quote) prices the cart exactly as checkout does, reports problems, and
changes nothing. Search finds products by the product code shown in Inventory."""
import uuid

import pytest

from app import models


@pytest.fixture
def shop(db, login):
    owner, cashier = login("owner"), login("cashier")
    milk = models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5)
    rice = models.Product(name="Rice 5kg", category="Grocery", price=549, gst_rate=18)
    bread = models.Product(name="Bread", category="Bakery", price=45)            # no GST rate configured
    db.add_all([milk, rice, bread])
    db.commit()
    for p, n in ((milk, 10), (rice, 3), (bread, 5)):
        r = owner.post(f"/api/inventory/products/{p.id}/stock", json={"kind": "count", "quantity": n})
        assert r.status_code == 200, r.text
    return {"owner": owner, "cashier": cashier, "milk": milk.id, "rice": rice.id, "bread": bread.id}


def cart(s, **disc):
    return [{"product_id": s["milk"], "quantity": 2, "discount": disc.get("milk", 0)},
            {"product_id": s["rice"], "quantity": 1}, {"product_id": s["bread"], "quantity": 1}]


def test_quote_matches_the_saved_bill_to_the_paisa(shop, db):
    c = shop["cashier"]
    q = c.post("/api/billing/quote", json={"items": cart(shop, milk=5), "bill_discount": "10"}).json()
    t = q["totals"]
    # 2 x 62.50 + 549 + 45 = 719 ; less 5 (milk) and 10 (bill) = 704
    assert (t["subtotal"], t["line_discounts"], t["bill_discount"], t["discount_total"], t["grand_total"], t["items"]) == \
        (719.0, 5.0, 10.0, 15.0, 704.0, 4)
    assert q["gst_missing"] == ["Bread"] and q["ok"] is True
    by = {ln["name"]: ln for ln in q["lines"]}
    assert by["Bread"]["gst_amount"] is None and by["Milk 1L"]["gst_rate"] == 5.0
    db.expire_all()
    before = db.query(models.Product).get(shop["milk"]).stock_quantity
    r = c.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "items": cart(shop, milk=5),
                                              "bill_discount": "10", "payment_method": "cash", "amount_tendered": "1000",
                                              "client_txn_id": str(uuid.uuid4())})
    assert r.status_code == 200, r.text
    bill = r.json()["bill"]
    assert (bill["subtotal"], bill["discount_total"], bill["total"]) == (t["subtotal"], t["discount_total"], t["grand_total"])
    db.expire_all()
    saved_tax = sum(float(i.tax_amount or 0) for i in db.query(models.BillItem).filter_by(bill_id=bill["id"]))
    assert round(saved_tax, 2) == t["total_tax"]                                   # the GST on screen is the GST saved
    assert round(t["taxable_value"] + t["total_tax"], 2) == t["grand_total"]
    assert db.query(models.Product).get(shop["milk"]).stock_quantity == before - 2   # Store stock deducted by the sale only


def test_quote_reports_problems_and_changes_nothing(shop, db):
    c = shop["cashier"]
    q = c.post("/api/billing/quote", json={"items": [{"product_id": shop["rice"], "quantity": 5}]}).json()
    assert q["ok"] is False and any("Rice 5kg" in p for p in q["problems"])         # only 3 in the Store
    assert q["totals"]["grand_total"] == 2745.0                                    # still priced, so the cashier sees it
    q = c.post("/api/billing/quote", json={"items": [{"product_id": shop["milk"], "quantity": 1, "discount": "70"}]}).json()
    assert q["ok"] is False and q["totals"] is None and "more than its price" in q["problems"][-1]
    q = c.post("/api/billing/quote", json={"items": [{"product_id": shop["milk"], "quantity": 1}], "bill_discount": "-1"})
    assert q.status_code == 422                                                    # negative discounts refused
    db.expire_all()
    assert db.query(models.Product).get(shop["rice"]).stock_quantity == 3 and db.query(models.Bill).count() == 0
    # the quote takes no lock that would block a real checkout right after it
    r = c.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "upi",
                                              "items": [{"product_id": shop["rice"], "quantity": 3}], "client_txn_id": str(uuid.uuid4())})
    assert r.status_code == 200, r.text


def test_quote_flags_discounts_above_the_cashier_limit(shop):
    q = shop["cashier"].post("/api/billing/quote", json={"items": [{"product_id": shop["rice"], "quantity": 1}], "bill_discount": "300"}).json()
    assert q["discount_approval_needed"] is True and q["discount_allowed"] is not None
    q = shop["owner"].post("/api/billing/quote", json={"items": [{"product_id": shop["rice"], "quantity": 1}], "bill_discount": "300"}).json()
    assert q["discount_approval_needed"] is False


def test_search_by_product_code_and_no_duplicates(shop):
    c = shop["cashier"]
    ref = f"GRZ-PROD-{shop['rice']:05d}"
    items = c.get("/api/billing/products", params={"q": ref, "page": 1, "page_size": 20}).json()["items"]
    assert [i["name"] for i in items] == ["Rice 5kg"] and items[0]["product_ref"] == ref
    items = c.get("/api/billing/products", params={"q": "r", "page": 1, "page_size": 20}).json()["items"]
    assert len({i["id"] for i in items}) == len(items)


def test_quote_needs_the_billing_page(shop, login):
    assert login("accountant").post("/api/billing/quote", json={"items": [{"product_id": shop["milk"], "quantity": 1}]}).status_code == 403
