"""Customers > Purchase history and Credit accounts: paid amount, balance and status per bill, and credit accounts listing
only customers who owe money. Bills are made at the till (always paid); a bill without a confirmed payment is
simulated by setting payment_status, since GROZIA's till cannot create one."""
import pytest

from app import models
from tests.test_billing import checkout


@pytest.fixture
def shop(db, login):
    milk = models.Product(name="Milk", category="Dairy", price=100)
    db.add(milk)
    db.commit()
    return {"cashier": login("cashier"), "owner": login("owner"), "milk": milk.id}


def sell(shop, phone, name, qty=1):
    r = checkout(shop["cashier"], phone, name, [{"product_id": shop["milk"], "quantity": qty}])
    assert r.status_code == 200, r.text
    return r.json()["bill"]["id"]


def unpaid(db, bill_id):
    db.query(models.Bill).filter_by(id=bill_id).update({"payment_status": "pending"})
    db.commit()


def credit(owner, **params):
    return owner.get("/api/customers/credit", params={"page": 1, "page_size": 10, **params}).json()


def test_only_customers_who_owe_money_are_credit_accounts(shop, db):
    # three customers: two paid in full, one bill with no payment
    a = sell(shop, "9000000001", "Asha", 5)
    sell(shop, "9000000002", "Bala", 3)
    c = sell(shop, "9000000003", "Chitra", 4)
    unpaid(db, c)
    # a credit LIMIT alone does not make anyone a credit account (the original bug)
    a_cust = db.get(models.Bill, a).customer
    a_cust.credit_limit = 5000
    db.commit()
    got = credit(shop["owner"])
    assert got["total"] == 1
    row = got["items"][0]
    assert (row["name"], row["total_purchases"], row["total_paid"], row["outstanding"], row["outstanding_bills"]) == ("Chitra", 400.0, 0.0, 400.0, 1)

    hist = shop["owner"].get("/api/customers/purchases", params={"page": 1, "page_size": 10}).json()
    by_name = {r["customer"]["name"]: r for r in hist["items"]}
    assert hist["total"] == 3
    assert (by_name["Asha"]["paid"], by_name["Asha"]["balance"], by_name["Asha"]["status"]) == (500.0, 0.0, "paid")
    assert (by_name["Chitra"]["paid"], by_name["Chitra"]["balance"], by_name["Chitra"]["status"]) == (0.0, 400.0, "unpaid")
    assert [r["customer"]["name"] for r in shop["owner"].get("/api/customers/purchases", params={"status": "unpaid"}).json()] == ["Chitra"]
    assert shop["owner"].get("/api/customers/purchases", params={"status": "partial"}).json() == []


def test_multiple_and_mixed_bills_add_up(shop, db):
    b1, b2 = sell(shop, "9000000004", "Dev", 2), sell(shop, "9000000004", "Dev", 3)
    sell(shop, "9000000004", "Dev", 1)  # paid
    unpaid(db, b1)
    unpaid(db, b2)
    row = credit(shop["owner"])["items"][0]
    assert (row["total_purchases"], row["total_paid"], row["outstanding"], row["outstanding_bills"]) == (600.0, 100.0, 500.0, 2)
    # paying the rest (the bill's payment is confirmed) removes the customer from credit accounts
    db.query(models.Bill).filter(models.Bill.id.in_([b1, b2])).update({"payment_status": "paid"}, synchronize_session=False)
    db.commit()
    assert credit(shop["owner"])["total"] == 0


def test_refunds_never_create_or_hide_a_balance(shop, db):
    b = sell(shop, "9000000005", "Esha", 2)
    bill = db.get(models.Bill, b)
    item = bill.items[0]
    db.add(models.ReturnRequest(bill_id=b, bill_item_id=item.id, product_id=item.product_id, product_name=item.product_name,
                                unit_price=item.unit_price, purchased_quantity=2, quantity=2, refund_amount=200, refund_tax=0,
                                reason="damaged", item_condition="damaged", status="completed", requested_by=bill.customer_id,
                                created_at=bill.created_at))
    db.commit()
    assert credit(shop["owner"])["total"] == 0
    row = shop["owner"].get("/api/customers/purchases").json()[0]
    assert (row["status"], row["balance"], row["refunded"]) == ("paid", 0.0, 200.0)


def test_search_paging_and_access(shop, db, client):
    for i in range(12):
        unpaid(db, sell(shop, f"91000000{i:02d}", f"Owes {i:02d}", 1 + i))
    first = credit(shop["owner"])
    assert (first["total"], first["pages"], len(first["items"])) == (12, 2, 10)
    assert first["items"][0]["outstanding"] == 1200.0  # largest balance first
    ids = [r["id"] for p in (1, 2) for r in credit(shop["owner"], page=p)["items"]]
    assert len(set(ids)) == 12
    assert credit(shop["owner"], search="Owes 03")["total"] == 1
    assert credit(shop["owner"], search="9100000004")["items"][0]["name"] == "Owes 04"
    assert client.get("/api/customers/credit").status_code == 401  # signed out
