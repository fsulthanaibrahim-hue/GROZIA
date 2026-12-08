"""The Cashier's workflow end to end: billing (cash and UPI, stock limits, barcode search, duplicates, concurrency),
printing, bill history filters with return status, returns (partial, over-quantity, completion) and cancelling a
return (pending and approved; never a completed one), the Cashier's day figures and permissions.

Bill used for returns (see tests/test_returns_alerts.py): 2 x Milk (Rs.5 off) + 1 x Rice, bill discount Rs.10;
returning 1 Milk refunds Rs.59.11."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.services import finance
from app import models
from tests.conftest import PASSWORD
from tests import test_returns_alerts as RA

world = RA.world  # the shared bill fixture
submit = RA.submit


def stock_of(db, pid):
    db.expire_all()
    return db.get(models.Product, pid).stock_quantity


def movements(db, pid):
    db.expire_all()
    return db.query(models.StockMovement).filter_by(product_id=pid).count()


def pnl(w):
    return w["acc"].get("/api/accounts/pnl").json()["totals"]


@pytest.fixture
def counted(db, login):
    """Two products with counted stock and one never counted."""
    owner = login("owner", email="stock-owner@test.local")
    made = {}
    for name, price, gst, code in (("Bread", 40, 5, "8901234567890"), ("Eggs", 7, 0, None), ("Salt", 25, None, None)):
        p = models.Product(name=name, category="Grocery", price=price, gst_rate=gst, barcode=code)
        db.add(p)
        db.commit()
        made[name] = p.id
    owner.post(f"/api/inventory/products/{made['Bread']}/stock", json={"kind": "count", "quantity": 5})
    owner.post(f"/api/inventory/products/{made['Eggs']}/stock", json={"kind": "count", "quantity": 30})
    return made


def bill(client, items, method="cash", **extra):
    body = {"customer_phone": "9876500001", "customer_name": "Asha", "payment_method": method, "items": items, **extra}
    return client.post("/api/billing/checkout", json=body)


# ------------------------------------------------------------------ billing

def test_cash_and_upi_bills_with_gst_discounts_and_stock(counted, login, db):
    c = login("cashier")
    r = bill(c, [{"product_id": counted["Bread"], "quantity": 2, "discount": 4}, {"product_id": counted["Eggs"], "quantity": 6}],
             amount_tendered=200, bill_discount=6)
    assert r.status_code == 200, r.text
    b = r.json()["bill"]
    # 2 x 40 - 4 = 76; 6 x 7 = 42; subtotal 122, discounts 4 + 6, total 112; change 88
    assert (b["subtotal"], b["discount_total"], b["total"], b["change_due"]) == (122.0, 10.0, 112.0, 88.0)
    assert [r["rate"] for r in b["tax"]["rows"]] == [0.0, 5.0] and b["tax"]["total_tax"] > 0  # GST inside the Bread line
    assert stock_of(db, counted["Bread"]) == 3 and stock_of(db, counted["Eggs"]) == 24
    upi = bill(c, [{"product_id": counted["Eggs"], "quantity": 1}], method="upi", payment_reference="UPI-123")
    assert upi.status_code == 200 and upi.json()["bill"]["payment_method"] == "upi"
    assert upi.json()["bill"]["payment_reference"] == "UPI-123" and upi.json()["bill"]["id"] != b["id"]  # unique numbers
    # bad input is refused by the server, not just the screen
    assert bill(c, [{"product_id": counted["Eggs"], "quantity": 1, "discount": -1}]).status_code == 422
    assert bill(c, [{"product_id": counted["Eggs"], "quantity": 1, "discount": 8}]).status_code == 422
    assert bill(c, [{"product_id": counted["Eggs"], "quantity": 0}]).status_code == 422
    assert bill(c, [{"product_id": counted["Eggs"], "quantity": 1}], amount_tendered=5).status_code == 422


def test_cannot_sell_more_than_counted_stock(counted, login, db):
    c = login("cashier")
    r = bill(c, [{"product_id": counted["Bread"], "quantity": 6}])
    assert r.status_code == 409 and r.json()["detail"] == "Not enough stock. Bread: only 5 left. Reduce the quantity and try again."
    # the same product on two lines counts together
    r = bill(c, [{"product_id": counted["Bread"], "quantity": 3}, {"product_id": counted["Bread"], "quantity": 3}])
    assert r.status_code == 409
    assert stock_of(db, counted["Bread"]) == 5 and db.query(models.Bill).count() == 0  # nothing was saved
    # never-counted products are not limited; exactly the stock left is fine
    assert bill(c, [{"product_id": counted["Salt"], "quantity": 50}, {"product_id": counted["Bread"], "quantity": 5}]).status_code == 200
    assert stock_of(db, counted["Bread"]) == 0
    assert "Bread: out of stock" in bill(c, [{"product_id": counted["Bread"], "quantity": 1}]).json()["detail"]


def test_two_tills_cannot_both_sell_the_last_units(app, counted, login, db):
    login("cashier")
    login("cashier", email="cashier2@test.local")

    def go(email):
        with TestClient(app) as c:
            c.post("/api/login", json={"email": email, "password": PASSWORD})
            return bill(c, [{"product_id": counted["Bread"], "quantity": 4}]).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(go, ["cashier@test.local", "cashier2@test.local"]))
    assert codes == [200, 409]
    assert stock_of(db, counted["Bread"]) == 1 and db.query(models.StockMovement).filter_by(movement_type="sale").count() == 1


def test_duplicate_payment_submission_makes_one_bill(app, counted, login, db):
    login("cashier")
    txn = str(uuid.uuid4())

    def go(_):
        with TestClient(app) as c:
            c.post("/api/login", json={"email": "cashier@test.local", "password": PASSWORD})
            return bill(c, [{"product_id": counted["Bread"], "quantity": 2}], client_txn_id=txn).json()["bill"]["id"]

    with ThreadPoolExecutor(3) as pool:
        ids = set(pool.map(go, range(3)))
    assert len(ids) == 1 and db.query(models.Bill).count() == 1 and stock_of(db, counted["Bread"]) == 3


def test_search_by_name_barcode_and_code_shows_stock(counted, login):
    c = login("cashier")
    by_code = c.get("/api/billing/products?q=8901234567890").json()
    assert [p["name"] for p in by_code] == ["Bread"] and by_code[0]["stock"] == 5
    assert [p["name"] for p in c.get(f"/api/billing/products?q={counted['Eggs']}").json()] == ["Eggs"]
    salt = c.get("/api/billing/products?q=salt").json()
    assert salt[0]["stock"] is None  # never counted


def test_print_and_bill_history_filters(world, db):
    c, m = world["c"], world["m"]
    bid = world["bill"]["id"]
    assert c.post(f"/api/bills/{bid}/print", json={"copy": "original"}).status_code == 200
    assert c.get(f"/api/bills/{bid}/pdf").status_code == 200
    assert m.post(f"/api/bills/{bid}/print", json={"copy": "original"}).status_code == 403  # unchanged: only cashiers print
    today = finance.today_ist()
    assert [b["id"] for b in c.get(f"/api/bills?date_from={today}&date_to={today}").json()] == [bid]
    assert c.get(f"/api/bills?date_from={today + timedelta(days=1)}").json() == []
    assert c.get(f"/api/bills?date_from={today}&date_to={today - timedelta(days=1)}").status_code == 422
    assert c.get("/api/bills?returns=with_returns").json() == []
    rid = submit(world).json()["id"]
    listed = c.get("/api/bills?returns=with_returns").json()
    assert [b["id"] for b in listed] == [bid] and listed[0]["returns"][0]["status_label"] == "Pending"
    detail = c.get(f"/api/bills/{bid}").json()
    assert detail["returns"][0]["number"] == f"RR-{rid:06d}" and detail["tax"]["total_tax"] > 0
    c.post(f"/api/returns/{rid}/cancel", json={"reason": "Customer changed their mind"})
    assert c.get("/api/bills?returns=with_returns").json() == []  # cancelled returns do not count
    assert c.get(f"/api/bills/{bid}").json()["returns"][0]["status_label"] == "Cancelled"


# ------------------------------------------------------------------ returns and cancelling them

def test_cancel_pending_return_changes_no_money_or_stock(world, db):
    c = world["c"]
    milk_id = world["milk"]["product_id"]
    before = (pnl(world), movements(db, milk_id))
    rid = submit(world, qty=2).json()["id"]
    assert c.get(f"/api/returns/{rid}").json()["can"]["cancel"] is True
    # a reason is required
    assert c.post(f"/api/returns/{rid}/cancel", json={"reason": ""}).status_code == 422
    assert c.post(f"/api/returns/{rid}/cancel", json={}).status_code == 422
    r = c.post(f"/api/returns/{rid}/cancel", json={"reason": "Customer changed their mind"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "cancelled" and d["cancellation"]["reason"] == "Customer changed their mind"
    assert d["cancellation"]["by"] == "cashier@test.local" and d["refund"] is None and d["can"]["cancel"] is False
    assert [a["action_type"] for a in d["actions"]] == ["submitted", "cancelled"]  # history kept
    # no refund, no stock movement, bill untouched, the alert is closed for the Manager
    assert (pnl(world), movements(db, milk_id)) == before
    db.expire_all()
    assert db.get(models.BillItem, world["milk"]["bill_item_id"]).returned_quantity == 0
    assert db.get(models.Bill, world["bill"]["id"]) is not None
    alert = db.query(models.Alert).filter_by(entity_type="return_request", entity_id=rid).one()
    assert (alert.status, alert.resolution) == ("resolved", "cancelled")
    assert db.query(models.AuditLog).filter_by(action="RETURN_CANCELLED").count() == 1
    # the Manager is told, and can no longer approve it; cancelling twice is refused
    assert world["m"].post(f"/api/returns/{rid}/approve", json={}).status_code == 409
    assert c.post(f"/api/returns/{rid}/cancel", json={"reason": "again"}).status_code == 409
    titles = [n["title"] for n in world["m"].get("/api/notifications").json()]
    assert f"Return RR-{rid:06d} cancelled" in titles
    # the units can be returned again later
    assert c.get(f"/api/returns/bills/{world['bill']['id']}").json()["lines"][0]["returnable"] == 2


def test_cancel_approved_return_gives_the_units_back(world, db):
    rid = submit(world).json()["id"]
    world["m"].post(f"/api/returns/{rid}/approve", json={})
    db.expire_all()
    assert db.get(models.BillItem, world["milk"]["bill_item_id"]).returned_quantity == 1
    r = world["c"].post(f"/api/returns/{rid}/cancel", json={"reason": "Customer kept the item"})
    assert r.status_code == 409  # approved: the cashier can no longer withdraw it
    r = world["m"].post(f"/api/returns/{rid}/cancel", json={"reason": "Customer kept the item"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    db.expire_all()
    assert db.get(models.BillItem, world["milk"]["bill_item_id"]).returned_quantity == 0
    assert pnl(world)["refunds"] == 0.0 and world["c"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 409


def test_completed_return_cannot_be_cancelled(world, db):
    rid = submit(world).json()["id"]
    world["m"].post(f"/api/returns/{rid}/approve", json={})
    assert world["c"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    refunds, moves = pnl(world)["refunds"], movements(db, world["milk"]["product_id"])
    for who in ("c", "m", "o"):
        r = world[who].post(f"/api/returns/{rid}/cancel", json={"reason": "Changed mind"})
        assert r.status_code == 409 and "refund was already paid" in r.json()["detail"]
    assert world["c"].get(f"/api/returns/{rid}").json()["can"]["cancel"] is False
    assert (pnl(world)["refunds"], movements(db, world["milk"]["product_id"])) == (refunds, moves)


def test_partial_returns_over_quantity_and_completed_totals(world, db):
    c = world["c"]
    assert submit(world, qty=3).status_code == 422                        # bought 2
    first = submit(world, qty=1).json()
    assert first["refund_amount"] == 59.11
    assert "Only 1 of Milk 1L can be returned" in submit(world, qty=2).json()["detail"]  # 1 pending, 1 left
    second = submit(world, qty=1).json()
    assert submit(world, qty=1).status_code == 422                        # nothing left
    world["m"].post(f"/api/returns/{first['id']}/approve", json={})
    c.post(f"/api/returns/{first['id']}/complete", json={"refund_method": "cash"})
    c.post(f"/api/returns/{second['id']}/cancel", json={"reason": "Customer kept one"})
    t = pnl(world)
    assert (t["refunds"], t["refund_count"]) == (59.11, 1)                 # the cancelled one is not a refund
    assert c.get("/api/returns?scope=mine&status=cancelled").json()[0]["id"] == second["id"]
    assert c.get(f"/api/returns/bills/{world['bill']['id']}").json()["lines"][0]["returnable"] == 1
    db.expire_all()
    milk = db.get(models.Product, world["milk"]["product_id"])
    assert milk.stock_quantity is None  # never counted: returns leave it alone


def test_concurrent_cancel_and_approve_never_both_win(app, world, db):
    rid = submit(world).json()["id"]

    def go(who):
        with TestClient(app) as c:
            c.post("/api/login", json={"email": f"{who}@test.local", "password": PASSWORD})
            if who == "cashier":
                return c.post(f"/api/returns/{rid}/cancel", json={"reason": "Changed mind"}).status_code
            return c.post(f"/api/returns/{rid}/approve", json={}).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(go, ["cashier", "manager"]))
    db.expire_all()
    r = db.get(models.ReturnRequest, rid)
    item = db.get(models.BillItem, world["milk"]["bill_item_id"])
    # Exactly one wins. Cancel first: the approval is refused and nothing is reserved. Approve first: a Cashier may only
    # withdraw a request still waiting for a decision, so the cancel is refused (409) and the unit stays reserved.
    cancel_code, approve_code = codes
    if r.status == "cancelled":
        assert (cancel_code, item.returned_quantity) == (200, 0) and approve_code == 409, codes
    else:
        assert (r.status, approve_code, cancel_code, item.returned_quantity) == ("approved", 200, 409, 1), (r.status, codes)


def test_cancel_permissions(world, make_user, login):
    rid = submit(world).json()["id"]
    other = login("cashier", email="cashier2@test.local")
    assert other.post(f"/api/returns/{rid}/cancel", json={"reason": "not mine"}).status_code == 404
    assert world["acc"].post(f"/api/returns/{rid}/cancel", json={"reason": "Not my return"}).status_code == 404
    assert world["m"].post(f"/api/returns/{rid}/cancel", json={"reason": "Customer phoned to withdraw"}).status_code == 200


# ------------------------------------------------------------------ the Cashier's day and permissions

def test_cashier_day_counts_only_own_records(world, counted, login, db):
    c = world["c"]
    bill(c, [{"product_id": counted["Eggs"], "quantity": 2}], method="upi")
    other = login("cashier", email="cashier2@test.local")
    bill(other, [{"product_id": counted["Eggs"], "quantity": 1}])
    a = submit(world).json()["id"]
    b = submit(world).json()["id"]
    world["m"].post(f"/api/returns/{a}/approve", json={})
    c.post(f"/api/returns/{a}/complete", json={"refund_method": "cash"})
    c.post(f"/api/returns/{b}/cancel", json={"reason": "Changed mind"})
    submit(world, line="rice")
    d = c.get("/api/cashier/today").json()
    assert (d["bills"], d["cash"], d["upi"], d["card"]) == (2, 659.0, 14.0, 0.0)
    assert d["sales"] == 673.0
    assert d["returns"] == {"requested_today": 2, "pending": 1, "refund_due": 0, "completed_today": 1, "refunded_today": 59.11,
                            "cash_refunded_today": 59.11, "cancelled_today": 1}  # requested today: 3 submitted, 1 cancelled
    assert other.get("/api/cashier/today").json()["bills"] == 1
    assert world["acc"].get("/api/cashier/today").status_code == 403  # no Billing page


def test_cashier_cannot_use_owner_or_manager_controls(world, counted, login):
    c = world["c"]
    pid = counted["Bread"]
    assert c.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 99}).status_code == 403
    assert c.put(f"/api/products/{pid}", json={"name": "Bread", "category": "Grocery", "price": 1}).status_code in (403, 405)
    assert c.get("/api/users").status_code == 403
    assert c.get("/api/accounts/pnl").status_code == 403
    assert c.get("/api/dashboard/stats").status_code == 403
    rid = submit(world).json()["id"]
    assert c.post(f"/api/returns/{rid}/approve", json={}).status_code == 403
    assert c.get("/api/inventory/insights/summary").status_code == 403
