"""The Cashier module: shifts (clock in/out, expected cash), split payments, discount limits with manager approval,
held bills, bill cancellation, barcode/QR scanning, multi-product returns with item conditions, read-only inventory,
customer editing rules, manager messages, low-stock notifications, the Cashier dashboard and the AI shift lookup.

Every figure is checked against the database rows the API wrote."""
import uuid
from decimal import Decimal

import pytest

from app import models
from app.services import finance
from tests.conftest import PASSWORD, clock_in

PHONE = "9876500001"


@pytest.fixture
def shop(db, login):
    """Milk Rs.60 (5% GST, 20 counted, reorder 5), Rice Rs.500 (18% GST, 3 counted, reorder 2, barcode 0890123456789),
    Bread Rs.40 (never counted). Owner counts the stock."""
    owner = login("owner")
    milk = models.Product(name="Milk 1L", category="Dairy", price=60, gst_rate=5, cost_price=50, reorder_level=5, barcode="MILK-001")
    rice = models.Product(name="Rice 5kg", category="Grocery", price=500, gst_rate=18, cost_price=440, reorder_level=2,
                          barcode="0890123456789")
    bread = models.Product(name="Bread", category="Bakery", price=40)
    db.add_all([milk, rice, bread])
    db.commit()
    for p, n in ((milk, 20), (rice, 3)):
        r = owner.post(f"/api/inventory/products/{p.id}/stock", json={"kind": "count", "quantity": n})
        assert r.status_code == 200, r.text
    return {"owner": owner, "milk": milk.id, "rice": rice.id, "bread": bread.id}


def checkout(client, items, **extra):
    body = {"customer_phone": PHONE, "customer_name": "Asha", "items": items, **extra}
    return client.post("/api/billing/checkout", json=body)


def stock(db, pid):
    db.expire_all()
    return db.get(models.Product, pid).stock_quantity


def line(pid, qty=1, discount=0):
    return {"product_id": pid, "quantity": qty, "discount": discount}


# ------------------------------------------------------------------ shifts

def test_cashier_must_clock_in_before_billing_and_only_one_shift_is_open(shop, login, db):
    c = login("cashier", open_shift=False)
    r = checkout(c, [line(shop["milk"])], amount_tendered=100)
    assert r.status_code == 409 and "shift" in r.json()["detail"].lower()
    assert c.post("/api/billing/held", json={"items": [line(shop["milk"])]}).status_code == 409
    assert c.get("/api/shifts/current").json()["shift"] is None

    assert c.post("/api/shifts/open", json={"opening_cash": -5}).status_code == 422
    r = c.post("/api/shifts/open", json={"opening_cash": 500, "note": "Float from the safe"})
    assert r.status_code == 201, r.text
    shift = r.json()
    assert shift["status"] == "open" and shift["opening_cash"] == 500.0
    assert c.post("/api/shifts/open", json={"opening_cash": 100}).status_code == 409  # one open shift per person
    assert db.query(models.CashierShift).count() == 1

    r = checkout(c, [line(shop["milk"])], amount_tendered=100)
    assert r.status_code == 200, r.text
    assert db.get(models.Bill, r.json()["bill"]["id"]).shift_id == shift["id"]
    # D1 (2026-12-08): the Owner also bills only during their own open shift; the cashier's open shift does not count
    r = checkout(shop["owner"], [line(shop["milk"])], amount_tendered=60)
    assert r.status_code == 409 and "shift" in r.json()["detail"].lower()
    owner_shift = clock_in(shop["owner"])
    r = checkout(shop["owner"], [line(shop["milk"])], amount_tendered=60)
    assert r.status_code == 200 and db.get(models.Bill, r.json()["bill"]["id"]).shift_id == owner_shift["id"]


def test_shift_figures_expected_cash_and_clock_out(shop, login, db):
    c = login("cashier", open_shift=False)
    sid = c.post("/api/shifts/open", json={"opening_cash": 500}).json()["id"]
    assert checkout(c, [line(shop["milk"], 2)], payment_method="cash", amount_tendered=200).status_code == 200      # cash 120
    assert checkout(c, [line(shop["rice"])], payment_method="card", payment_reference="AUTH-1").status_code == 200   # card 500
    r = checkout(c, [line(shop["milk"]), line(shop["bread"])],
                 payments=[{"method": "cash", "amount": 30, "tendered": 50}, {"method": "upi", "amount": 70, "reference": "UPI-77"}])
    assert r.status_code == 200, r.text                                                                              # split 100

    live = c.get("/api/shifts/current").json()["shift"]["live"]
    assert live["bills"] == 3 and live["sales"] == 720.0
    assert (live["cash_sales"], live["upi_sales"], live["card_sales"]) == (150.0, 70.0, 500.0)  # cash kept, not cash handed over
    assert live["expected_cash"] == 650.0                                                        # 500 + 150; card/UPI are not cash

    # counted cash differs: a note is required
    r = c.post(f"/api/shifts/{sid}/close", json={"closing_cash": 640})
    assert r.status_code == 422 and "short" in r.json()["detail"]
    r = c.post(f"/api/shifts/{sid}/close", json={"closing_cash": 640, "note": "Gave Rs.10 extra change"})
    assert r.status_code == 200, r.text
    summary = r.json()["summary"]
    assert summary == {"bills": 3, "cash_sales": 150.0, "upi_sales": 70.0, "card_sales": 500.0, "cash_refunds": 0.0, "cash_receipts": 0.0,
                       "expected_cash": 650.0, "cash_difference": -10.0, "result": "short"}
    row = db.get(models.CashierShift, sid)
    assert row.status == "closed" and row.closing_cash == Decimal("640.00") and row.cash_difference == Decimal("-10.00")

    # a closed shift is never changed, and billing stops until the next clock-in
    assert c.post(f"/api/shifts/{sid}/close", json={"closing_cash": 650}).status_code == 409
    assert checkout(c, [line(shop["milk"])], amount_tendered=60).status_code == 409
    # the Owner (Billing page) is told about the shortage
    owner_id = db.query(models.User.id).filter_by(email="owner@test.local").scalar()
    note = db.query(models.Notification).filter_by(user_id=owner_id, kind="shift_closed").one()
    assert "₹10.00 short" in note.body and note.priority == "high"


def test_cash_refund_paid_in_the_shift_reduces_expected_cash(shop, login, db):
    c, m = login("cashier", open_shift=False), login("manager")
    sid = c.post("/api/shifts/open", json={"opening_cash": 100}).json()["id"]
    bill = checkout(c, [line(shop["milk"], 2)], amount_tendered=120).json()["bill"]
    item = db.query(models.BillItem).filter_by(bill_id=bill["id"]).one()
    rid = c.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": item.id, "quantity": 1, "reason": "damaged",
                                       "item_condition": "damaged", "refund_method": "cash"}).json()["id"]
    assert m.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert c.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    live = c.get("/api/shifts/current").json()["shift"]["live"]
    assert live["cash_sales"] == 120.0 and live["cash_refunds"] == 60.0 and live["expected_cash"] == 160.0
    r = c.post(f"/api/shifts/{sid}/close", json={"closing_cash": 160})
    assert r.json()["summary"]["result"] == "matched" and r.json()["summary"]["cash_refunds"] == 60.0


def test_only_the_cashier_or_a_manager_closes_a_shift(shop, login, db):
    c1 = login("cashier")
    c2 = login("cashier", email="second@test.local")
    m = login("manager")
    sid = c1.get("/api/shifts/current").json()["shift"]["id"]
    assert c2.post(f"/api/shifts/{sid}/close", json={"closing_cash": 0}).status_code == 404   # not visible to another cashier
    assert c2.get(f"/api/shifts/{sid}").status_code == 404
    assert {s["id"] for s in c2.get("/api/shifts?scope=all").json()} == {c2.get("/api/shifts/current").json()["shift"]["id"]}
    r = m.post(f"/api/shifts/{sid}/close", json={"closing_cash": 0})                          # left open: the manager closes it
    assert r.status_code == 200 and r.json()["closed_by"] == "manager@test.local"
    c1_id = db.query(models.User.id).filter_by(email="cashier@test.local").scalar()
    assert db.query(models.Notification).filter_by(user_id=c1_id, title="Your shift was closed").count() == 1
    acc = login("accountant")
    assert len(acc.get("/api/shifts?scope=all").json()) == 2                                  # Accounts page: view only
    assert acc.post("/api/shifts/open", json={"opening_cash": 0}).status_code == 403


# ------------------------------------------------------------------ payments

def test_split_payment_is_recorded_per_method_and_validated(shop, login, db):
    c = login("cashier")
    items = [line(shop["milk"], 2), line(shop["rice"])]  # 620.00
    bad = [
        ([{"method": "cash", "amount": 100}, {"method": "upi", "amount": 500}], "add up to Rs. 600.00"),
        ([{"method": "cash", "amount": 300}, {"method": "cash", "amount": 320}], "once"),
        ([{"method": "upi", "amount": 320, "tendered": 400}, {"method": "card", "amount": 300}], "cash part"),
        ([{"method": "cash", "amount": 320, "tendered": 300}, {"method": "card", "amount": 300}], "less than the cash part"),
    ]
    for payments, msg in bad:
        r = checkout(c, items, payments=payments)
        assert r.status_code == 422 and msg in r.text, (payments, r.text)
    assert checkout(c, items, payments=[{"method": "cash", "amount": 0}, {"method": "upi", "amount": 620}]).status_code == 422
    assert db.query(models.Bill).count() == 0 and stock(db, shop["milk"]) == 20   # nothing saved by a refused payment

    r = checkout(c, items, payments=[{"method": "cash", "amount": 320, "tendered": 500},
                                     {"method": "upi", "amount": 200, "reference": " UPI-1 "},
                                     {"method": "card", "amount": 100, "reference": "CARD-9"}], client_txn_id=str(uuid.uuid4()))
    assert r.status_code == 200, r.text
    b = r.json()["bill"]
    assert b["payment_method"] == "split" and b["change_due"] == 180.0
    assert b["payments"] == [{"method": "cash", "amount": 320.0, "tendered": 500.0, "change": 180.0, "reference": None},
                             {"method": "upi", "amount": 200.0, "tendered": None, "change": None, "reference": "UPI-1"},
                             {"method": "card", "amount": 100.0, "tendered": None, "change": None, "reference": "CARD-9"}]
    rows = db.query(models.BillPayment).filter_by(bill_id=b["id"]).order_by(models.BillPayment.id).all()
    assert [(p.method, p.amount) for p in rows] == [("cash", Decimal("320.00")), ("upi", Decimal("200.00")), ("card", Decimal("100.00"))]

    # accounts count each part under its own method; only the cash part is cash
    t = finance.daily_totals(db, finance.today_ist(), finance.today_ist())[finance.today_ist()]
    assert (t.cash_sales, t.upi_sales, t.card_sales, t.gross_sales) == (Decimal("320.00"), Decimal("200.00"), Decimal("100.00"), Decimal("620.00"))
    assert finance.cash_figures(db, finance.today_ist())["cash_sales"] == Decimal("320.00")
    # a duplicate payment row for the same method is impossible
    db.add(models.BillPayment(bill_id=b["id"], method="cash", amount=1))
    with pytest.raises(Exception):
        db.commit()
    db.rollback()


def test_single_method_bills_get_one_payment_row(shop, login, db):
    c = login("cashier")
    for method, extra in (("cash", {"amount_tendered": 100}), ("upi", {"payment_reference": "UPI-55"}), ("card", {"payment_reference": "AUTH"})):
        b = checkout(c, [line(shop["milk"])], payment_method=method, **extra).json()["bill"]
        assert b["payment_method"] == method
        assert [(p["method"], p["amount"]) for p in b["payments"]] == [(method, 60.0)]
    assert checkout(c, [line(shop["milk"])], payment_method="cash", amount_tendered=59).status_code == 422  # insufficient cash
    assert db.query(models.BillPayment).count() == 3


# ------------------------------------------------------------------ discounts

def test_discount_above_the_cashier_limit_needs_an_owner_or_manager(shop, login, db, monkeypatch):
    monkeypatch.setenv("CASHIER_DISCOUNT_LIMIT_PERCENT", "10")
    c = login("cashier")
    login("manager")
    login("cashier", email="other@test.local")
    items = [line(shop["milk"], 2)]  # 120.00: the limit is Rs.12
    assert c.get("/api/billing/settings").json()["discount_limit_percent"] == 10.0
    assert checkout(c, items, bill_discount=12, amount_tendered=108).status_code == 200            # at the limit: fine
    r = checkout(c, items, bill_discount=20, amount_tendered=100)
    assert r.status_code == 403 and "need an Owner or Store Manager" in r.json()["detail"]
    r = checkout(c, items, bill_discount=20, amount_tendered=100, discount_approval={"email": "manager@test.local", "password": "nope"})
    assert r.status_code == 403 and "not correct" in r.json()["detail"]
    assert db.query(models.AuditLog).filter_by(action="DISCOUNT_APPROVAL_FAILED").count() == 1
    r = checkout(c, items, bill_discount=20, amount_tendered=100, discount_approval={"email": "other@test.local", "password": PASSWORD})
    assert r.status_code == 403 and "Owner or Store Manager" in r.json()["detail"]                 # a cashier cannot approve
    assert checkout(c, items, bill_discount=-5).status_code == 422                                   # negative discounts refused
    assert checkout(c, [line(shop["milk"], 1, discount=61)], amount_tendered=0).status_code == 422   # more than the line

    r = checkout(c, items, bill_discount=20, amount_tendered=100, discount_approval={"email": "MANAGER@test.local", "password": PASSWORD})
    assert r.status_code == 200, r.text
    b = r.json()["bill"]
    assert b["total"] == 100.0 and b["discount_approved_by"] == "manager@test.local"
    assert db.query(models.AuditLog).filter_by(action="DISCOUNT_APPROVED", user_email="manager@test.local").count() == 1
    # the Owner and Store Manager have no limit
    assert shop["owner"].get("/api/billing/settings").json()["discount_limit_percent"] is None
    clock_in(shop["owner"])                                                                          # D1: the Owner sells in a shift
    assert checkout(shop["owner"], items, bill_discount=60, amount_tendered=60).status_code == 200


# ------------------------------------------------------------------ held bills

def test_held_bills_persist_resume_complete_and_cancel(shop, login, db):
    c = login("cashier")
    other = login("cashier", email="other@test.local")
    r = c.post("/api/billing/held", json={"customer_phone": PHONE, "customer_name": "Asha", "items": [line(shop["milk"], 3)],
                                         "note": "Went to get wallet"})
    assert r.status_code == 201, r.text
    held = r.json()
    assert held["estimated_total"] == 180.0 and held["problems"] == []
    assert stock(db, shop["milk"]) == 20 and db.query(models.Bill).count() == 0     # not a sale
    assert [h["id"] for h in c.get("/api/billing/held").json()] == [held["id"]]
    assert other.get("/api/billing/held").json() == []                              # another cashier's held bills are private
    assert other.get(f"/api/billing/held/{held['id']}").status_code == 404
    assert other.post(f"/api/billing/held/{held['id']}/cancel", json={}).status_code == 404

    # resume, change, hold again: the same held bill is updated (never a duplicate)
    r = c.post("/api/billing/held", json={"held_bill_id": held["id"], "customer_phone": PHONE, "customer_name": "Asha",
                                         "items": [line(shop["milk"], 2), line(shop["rice"])]})
    assert r.status_code == 201 and r.json()["id"] == held["id"]
    assert db.query(models.HeldBill).count() == 1
    # stock is checked again when it is resumed and when it is completed
    db.get(models.Product, shop["rice"]).stock_quantity = 0
    db.commit()
    assert "only 0 in stock" in c.get(f"/api/billing/held/{held['id']}").json()["problems"][0]
    assert checkout(c, [line(shop["milk"], 2), line(shop["rice"])], held_bill_id=held["id"], amount_tendered=1000).status_code == 409
    db.get(models.Product, shop["rice"]).stock_quantity = 3
    db.commit()
    r = checkout(c, [line(shop["milk"], 2), line(shop["rice"])], held_bill_id=held["id"], amount_tendered=1000)
    assert r.status_code == 200, r.text
    db.expire_all()
    h = db.get(models.HeldBill, held["id"])
    assert h.status == "completed" and h.bill_id == r.json()["bill"]["id"]
    assert c.get("/api/billing/held").json() == []

    # discard another held bill (the customer left)
    hid = c.post("/api/billing/held", json={"items": [line(shop["bread"])]}).json()["id"]
    r = c.post(f"/api/billing/held/{hid}/cancel", json={"reason": "Customer left"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert c.post(f"/api/billing/held/{hid}/cancel", json={}).status_code == 409
    # the manager sees every held bill
    assert shop["owner"].get("/api/billing/held?scope=all").status_code == 200


# ------------------------------------------------------------------ cancellation

def test_cashier_cancels_own_bill_from_the_current_shift(shop, login, db):
    c = login("cashier")
    other = login("cashier", email="other@test.local")
    acc = login("accountant")
    b = checkout(c, [line(shop["milk"], 4), line(shop["rice"])], payments=[{"method": "cash", "amount": 240, "tendered": 300},
                                                                          {"method": "upi", "amount": 500}]).json()["bill"]
    assert stock(db, shop["milk"]) == 16 and stock(db, shop["rice"]) == 2
    assert c.post(f"/api/bills/{b['id']}/cancel", json={"reason": "no"}).status_code == 422          # a reason is required
    assert other.post(f"/api/bills/{b['id']}/cancel", json={"reason": "Wrong bill"}).status_code == 403
    assert acc.post(f"/api/bills/{b['id']}/cancel", json={"reason": "Wrong bill"}).status_code == 403
    r = c.post(f"/api/bills/{b['id']}/cancel", json={"reason": "Customer changed their mind at the till"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["payment_status"] == "cancelled" and out["amount_paid"] == 0.0 and out["balance_due"] == 0.0
    assert out["cancellation"]["by"] == "cashier@test.local"
    assert stock(db, shop["milk"]) == 20 and stock(db, shop["rice"]) == 3                             # units back on the shelf
    assert db.query(models.StockMovement).filter_by(bill_id=b["id"], movement_type="cancellation").count() == 2
    assert c.post(f"/api/bills/{b['id']}/cancel", json={"reason": "Again please"}).status_code == 409
    # the record stays, but it is no longer a sale anywhere
    t = finance.daily_totals(db, finance.today_ist(), finance.today_ist())[finance.today_ist()]
    assert t.transactions == 0 and t.gross_sales == 0 and t.cash_sales == 0
    assert c.get("/api/shifts/current").json()["shift"]["live"]["cancelled_bills"] == 1
    assert c.get("/api/shifts/current").json()["shift"]["live"]["expected_cash"] == 0.0
    prof = shop["owner"].get(f"/api/customers/{out['customer']['id']}").json()["summary"]
    assert prof["visits"] == 0 and prof["outstanding"] == 0.0
    purchases = shop["owner"].get("/api/customers/purchases").json()
    assert purchases[0]["status"] == "cancelled" and purchases[0]["balance"] == 0.0
    assert c.post(f"/api/bills/{b['id']}/print", json={}).status_code == 409                           # no receipt for a voided bill
    assert c.get(f"/api/bills/{b['id']}/pdf").status_code == 409
    assert c.get(f"/api/returns/bills/{b['id']}").status_code == 404                                   # nor a return against it
    assert c.get("/api/bills?status=cancelled").json()[0]["id"] == b["id"]
    owner_id = db.query(models.User.id).filter_by(email="owner@test.local").scalar()
    assert db.query(models.Notification).filter_by(user_id=owner_id, kind="bill_cancelled").count() == 1


def test_bill_cancellation_limits(shop, login, db):
    c = login("cashier")
    m = login("manager")
    acc = login("accountant")
    b1 = checkout(c, [line(shop["milk"], 2)], amount_tendered=120).json()["bill"]
    b2 = checkout(c, [line(shop["milk"])], amount_tendered=60).json()["bill"]
    # a bill with a return request cannot be cancelled
    item = db.query(models.BillItem).filter_by(bill_id=b1["id"]).one()
    assert c.post("/api/returns", json={"bill_id": b1["id"], "bill_item_id": item.id, "quantity": 1, "reason": "damaged"}).status_code == 201
    r = c.post(f"/api/bills/{b1['id']}/cancel", json={"reason": "Wrong items"})
    assert r.status_code == 409 and "return" in r.json()["detail"]
    # an older bill cannot be cancelled (use a return)
    old = db.get(models.Bill, b2["id"])
    old.created_at = finance.day_start(finance.today_ist()) - finance.timedelta(hours=2)
    db.commit()
    assert m.post(f"/api/bills/{b2['id']}/cancel", json={"reason": "Wrong items"}).status_code == 409
    # after today's cash verification, nothing of today can be cancelled
    b3 = checkout(c, [line(shop["bread"])], amount_tendered=40).json()["bill"]
    assert acc.post("/api/accounts/cash/verifications", json={"business_date": finance.today_ist().isoformat(),
                                                               "opening_cash": 0, "actual_cash": 160}).status_code == 201
    r = m.post(f"/api/bills/{b3['id']}/cancel", json={"reason": "Wrong items"})
    assert r.status_code == 409 and "verified" in r.json()["detail"]


def test_manager_cancels_a_cashier_bill_and_stock_returns_to_its_batch(shop, login, db):
    owner, c, m = shop["owner"], login("cashier"), login("manager")
    r = owner.post(f"/api/inventory/products/{shop['milk']}/stock",
                   json={"kind": "received", "unit_cost": 10, "quantity": 10, "batch_number": "B-1", "expires_on": (finance.today_ist() + finance.timedelta(days=30)).isoformat()})
    assert r.status_code == 200, r.text
    b = checkout(c, [line(shop["milk"], 25)], amount_tendered=1500).json()["bill"]
    batch = db.query(models.StockBatch).filter_by(batch_number="B-1").one()
    assert batch.remaining_quantity == 5          # unbatched units first (20), then 5 from the batch
    assert m.post(f"/api/bills/{b['id']}/cancel", json={"reason": "Duplicate bill"}).status_code == 200
    db.expire_all()
    assert db.get(models.StockBatch, batch.id).remaining_quantity == 10 and stock(db, shop["milk"]) == 30


# ------------------------------------------------------------------ scanning

def test_scan_resolves_only_supported_codes(shop, login, db):
    c = login("cashier")
    get = lambda code: c.get("/api/billing/products/scan", params={"code": code})
    assert get("milk-001").json()["product"]["id"] == shop["milk"]                       # barcode, any case
    assert get("890123456789").json()["product"]["id"] == shop["rice"]                   # UPC-A of the stored EAN-13
    assert get(f"grozia:product:{shop['bread']}").json()["product"]["id"] == shop["bread"]  # GROZIA product QR
    assert get("https://id.gs1.org/01/0890123456789/10/LOT1").json()["product"]["id"] == shop["rice"]  # GS1 Digital Link
    assert get('{"barcode": "MILK-001"}').json()["product"]["id"] == shop["milk"]
    assert get("https://shop.example/item?sku=MILK-001").json()["product"]["id"] == shop["milk"]
    for junk in ("WIFI:S:Home;T:WPA;P:secret;;", "https://example.com/promo", '{"product_id": 1}', "99999"):
        r = get(junk)
        assert r.status_code == 404 and "No product has the code" in r.json()["detail"], junk
    db.get(models.Product, shop["milk"]).is_active = False
    db.commit()
    assert get("MILK-001").status_code == 409
    assert login("accountant").get("/api/billing/products/scan", params={"code": "MILK-001"}).status_code == 403


# ------------------------------------------------------------------ returns

def test_multi_product_return_request_and_approval_rules(shop, login, db):
    c, m = login("cashier"), login("manager")
    b = checkout(c, [line(shop["milk"], 3), line(shop["rice"], 2)], payment_method="upi").json()["bill"]
    items = {i.product_id: i.id for i in db.query(models.BillItem).filter_by(bill_id=b["id"])}
    body = {"bill_id": b["id"], "reason": "quality", "refund_method": "cash", "lines": [
        {"bill_item_id": items[shop["milk"]], "quantity": 2, "item_condition": "unopened", "client_request_id": str(uuid.uuid4())},
        {"bill_item_id": items[shop["rice"]], "quantity": 3, "item_condition": "opened", "client_request_id": str(uuid.uuid4())}]}
    r = c.post("/api/returns/batch", json=body)
    assert r.status_code == 422 and "Only 2 of Rice" in r.json()["detail"]
    assert db.query(models.ReturnRequest).count() == 0                     # all or nothing
    body["lines"][1]["quantity"] = 1
    r = c.post("/api/returns/batch", json=body)
    assert r.status_code == 201, r.text
    reqs = r.json()["requests"]
    assert [x["status"] for x in reqs] == ["pending_approval", "pending_approval"]
    assert [x["item_condition"] for x in reqs] == ["unopened", "opened"] and [x["restock"] for x in reqs] == [True, False]
    assert all(x["requested_refund_method"] == "cash" and x["number"].startswith("RR-") for x in reqs)
    assert c.post("/api/returns/batch", json=body).json()["replayed"] is True          # a retry creates nothing new
    assert db.query(models.ReturnRequest).count() == 2
    assert stock(db, shop["milk"]) == 17                                                 # no stock change before approval

    milk_r, rice_r = reqs[0]["id"], reqs[1]["id"]
    assert c.post(f"/api/returns/{milk_r}/approve", json={}).status_code == 403            # never their own
    assert m.post(f"/api/returns/{milk_r}/approve", json={}).status_code == 200
    assert m.post(f"/api/returns/{milk_r}/approve", json={}).status_code == 409            # no double approval
    db.expire_all()
    assert db.get(models.ReturnRequest, milk_r).refund_method == "cash"                   # the proposed method
    r = c.post(f"/api/returns/{milk_r}/cancel", json={"reason": "Customer kept it"})
    assert r.status_code == 409 and "already approved" in r.json()["detail"]             # cashiers: only before a decision
    assert c.post(f"/api/returns/{rice_r}/cancel", json={"reason": "Customer kept it"}).status_code == 200
    assert m.post(f"/api/returns/{rice_r}/approve", json={}).status_code == 409

    assert c.post(f"/api/returns/{milk_r}/complete", json={"refund_method": "cash"}).status_code == 200
    assert stock(db, shop["milk"]) == 19                                                 # unopened: back on the shelf
    rr = db.get(models.ReturnRequest, milk_r)
    assert rr.status == "completed" and rr.refunded_at is not None and rr.refund_amount == Decimal("120.00")


def test_opened_item_is_not_restocked_and_refund_needs_an_open_shift(shop, login, db):
    c, m = login("cashier"), login("manager")
    b = checkout(c, [line(shop["milk"], 2)], amount_tendered=120).json()["bill"]
    item = db.query(models.BillItem).filter_by(bill_id=b["id"]).one()
    rid = c.post("/api/returns", json={"bill_id": b["id"], "bill_item_id": item.id, "quantity": 1, "reason": "quality",
                                       "item_condition": "opened"}).json()["id"]
    m.post(f"/api/returns/{rid}/approve", json={})
    sid = c.get("/api/shifts/current").json()["shift"]["id"]
    c.post(f"/api/shifts/{sid}/close", json={"closing_cash": 120})
    r = c.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"})
    assert r.status_code == 409 and "shift" in r.json()["detail"].lower()
    c.post("/api/shifts/open", json={"opening_cash": 0})
    assert c.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    assert stock(db, shop["milk"]) == 18                                                  # opened: not resold


# ------------------------------------------------------------------ permissions

def test_cashier_inventory_is_read_only_and_hides_purchase_cost(shop, login, db):
    c = login("cashier")
    rows = c.get("/api/products").json()
    assert {r["name"] for r in rows} == {"Milk 1L", "Rice 5kg", "Bread"}
    assert all(r["cost_price"] is None for r in rows)
    milk = next(r for r in rows if r["name"] == "Milk 1L")
    assert milk["stock_quantity"] == 20 and milk["stock_status"] == "ok"
    assert {r["name"]: r["cost_price"] for r in shop["owner"].get("/api/products").json()}["Milk 1L"] == 50.0
    pid = shop["milk"]
    for method, url, body in (
        ("post", f"/api/inventory/products/{pid}/stock", {"kind": "count", "quantity": 5}),
        ("post", f"/api/inventory/products/{pid}/stock", {"kind": "received", "unit_cost": 10, "quantity": 5}),
        ("post", f"/api/inventory/products/{pid}/stock", {"kind": "adjustment", "quantity": -1, "reason": "Broken"}),
        ("post", "/api/products", {"name": "X", "category": "Dairy", "price": 1}),
        ("put", f"/api/products/{pid}", {"name": "Milk", "category": "Dairy", "price": 1, "reorder_level": 1}),
        ("delete", f"/api/products/{pid}", None),
        ("post", f"/api/inventory/products/{pid}/batches", {"batch_number": "Z", "quantity": 1}),
    ):
        r = getattr(c, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (url, r.status_code, r.text)
    assert c.get(f"/api/inventory/products/{pid}/batches").status_code == 200        # batches and expiry: view only
    assert c.get("/api/inventory/insights").status_code == 403                      # stock analysis is not for cashiers
    assert stock(db, pid) == 20


def test_new_endpoints_need_a_session_and_the_right_role(shop, client, login):
    for method, url in (("get", "/api/shifts/current"), ("post", "/api/shifts/open"), ("get", "/api/billing/held"),
                        ("post", "/api/bills/1/cancel"), ("get", "/api/billing/products/scan?code=1"), ("get", "/api/cashier/today"),
                        ("post", "/api/returns/batch"), ("post", "/api/notifications/messages"), ("get", "/api/billing/settings")):
        assert getattr(client, method)(url).status_code == 401, url
    acc = login("accountant")
    for method, url in (("get", "/api/shifts/current"), ("get", "/api/billing/held"), ("get", "/api/cashier/today"),
                        ("get", "/api/billing/settings")):
        assert getattr(acc, method)(url).status_code == 403, url
    c = login("cashier")
    assert c.get("/api/notifications/recipients").status_code == 403
    assert c.post("/api/notifications/messages", json={"to": "cashiers", "title": "Hello all"}).status_code == 403
    assert c.get("/api/returns/actions").status_code == 403
    assert c.get("/api/accounts/overview").status_code == 403
    assert c.get("/api/dashboard/stats").status_code == 403
    assert c.get("/api/users").status_code == 403


def test_cashier_adds_and_edits_customers_but_not_credit_limits(shop, login, db):
    c = login("cashier")
    r = c.post("/api/customers", json={"name": "Meera Nair", "phone": "9123456780", "email": "meera@example.com", "city": "Kochi"})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert r.json()["can"] == {"edit": True, "edit_credit_limit": False}
    assert c.post("/api/customers", json={"name": "Ravi", "phone": "9123456781", "credit_limit": 500}).status_code == 403
    assert c.patch(f"/api/customers/{cid}", json={"address": "Rose Villa"}).status_code == 200
    assert c.patch(f"/api/customers/{cid}", json={"credit_limit": 1000}).status_code == 403
    assert c.patch(f"/api/customers/{cid}", json={"credit_limit": 0, "city": "Kochi"}).status_code == 200  # unchanged limit: fine
    db.expire_all()
    row = db.get(models.Customer, cid)
    assert (row.email, row.address, row.city, row.credit_limit) == ("meera@example.com", "Rose Villa", "Kochi", 0)
    assert c.delete(f"/api/customers/{cid}").status_code == 403
    assert c.post("/api/customers", json={"name": "Copy", "phone": "9123456780"}).status_code == 409   # no duplicates


# ------------------------------------------------------------------ notifications

def test_manager_message_and_low_stock_notifications(shop, login, db):
    c, m = login("cashier"), login("manager")
    r = m.post("/api/notifications/messages", json={"to": "cashiers", "title": "Count the drawer at 6", "important": True})
    assert r.status_code == 201 and r.json()["sent"] == 1
    msgs = c.get("/api/notifications").json()
    assert msgs[0]["kind"] == "message" and msgs[0]["priority"] == "high" and "manager@test.local" in msgs[0]["body"]
    # Rice: 3 counted, reorder level 2. Selling 1 crosses the level: one notification each for the Owner and the
    # Manager (who reorder stock), not again on the next sale; the cashier who sold it is not told
    checkout(c, [line(shop["rice"])], amount_tendered=500)
    checkout(c, [line(shop["rice"])], amount_tendered=500)
    cid = db.query(models.User.id).filter_by(email="cashier@test.local").scalar()
    for email in ("owner@test.local", "manager@test.local"):
        uid = db.query(models.User.id).filter_by(email=email).scalar()
        assert db.query(models.Notification).filter_by(user_id=uid, kind="low_stock").count() == 1
    assert db.query(models.Notification).filter_by(user_id=cid, kind="low_stock").count() == 0
    assert c.get("/api/notifications/unread-count").json()["count"] == 1           # the manager's message only


# ------------------------------------------------------------------ dashboard and AI

def test_cashier_dashboard_uses_only_their_records(shop, login, db):
    c = login("cashier")
    other = login("cashier", email="other@test.local")
    checkout(c, [line(shop["milk"], 2)], amount_tendered=200)
    checkout(c, [line(shop["rice"])], payments=[{"method": "cash", "amount": 100}, {"method": "card", "amount": 400}])
    cancelled = checkout(c, [line(shop["bread"])], payment_method="upi").json()["bill"]
    c.post(f"/api/bills/{cancelled['id']}/cancel", json={"reason": "Wrong customer"})
    checkout(other, [line(shop["milk"])], amount_tendered=60)
    d = c.get("/api/cashier/today").json()
    assert (d["bills"], d["sales"], d["cancelled_bills"], d["split_bills"]) == (2, 620.0, 1, 1)
    assert (d["cash"], d["upi"], d["card"]) == (220.0, 0.0, 400.0)
    assert d["shift"]["status"] == "open" and d["shift"]["live"]["expected_cash"] == 220.0
    assert [b["payment_status"] for b in d["recent_bills"]] == ["cancelled", "paid", "paid"]
    assert d["low_stock"] == {"count": 1, "items": [{"id": shop["rice"], "name": "Rice 5kg", "stock": 2, "reorder_level": 2, "unit": "piece"}]}
    assert d["returns"]["requested_today"] == 0


def test_ai_shift_lookup_is_read_only_and_own(shop, login, db):
    from app.services import ai_assistant as A
    c = login("cashier")
    checkout(c, [line(shop["milk"], 2)], amount_tendered=200)
    acc = A.access_for(db, {"sub": "cashier@test.local"})
    result, _, err = A.run_tool(db, acc, "get_my_shift", {})
    assert not err and result["status"] == "open" and result["cash_sales"] == Decimal("120.00")
    assert result["expected_cash_in_drawer"] == Decimal("120.00")
    login("accountant")
    acc2 = A.access_for(db, {"sub": "accountant@test.local"})
    assert A.run_tool(db, acc2, "get_my_shift", {})[0]["error"] == "permission_denied"
    assert db.query(models.CashierShift).count() == 1                                    # looking never changes anything
