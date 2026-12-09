"""D1 (owner decision, 2026-12-08): every role that sells (Owner, Store Manager, Cashier) can check out or hold a bill
only during its OWN open shift; every sale is linked to that shift; an Accountant never sells and cannot open a shift.
Refused attempts write nothing: no bill, no payment, no held bill, no stock movement, stock unchanged.
Refund pay-outs keep the earlier Cashier-only rule (not changed by D1)."""
import uuid

import pytest

from app import models
from app.services.shifts import NO_SHIFT, NOT_A_SELLER
from tests.conftest import PASSWORD, clock_in
from tests.test_cashier_module import checkout, line, shop, stock  # noqa: F401  (shop is a fixture)

SELLERS = ["owner", "manager", "cashier"]


def counts(db):
    db.expire_all()
    return {"bills": db.query(models.Bill).count(), "payments": db.query(models.BillPayment).count(),
            "held": db.query(models.HeldBill).count(), "movements": db.query(models.StockMovement).count()}


def hold(client, items):
    return client.post("/api/billing/held", json={"items": items})


def seller(shop, login, key):
    """The seller WITHOUT an open shift (the shop fixture already made the Owner; cashiers opt out of the auto clock-in)."""
    return shop["owner"] if key == "owner" else login(key, open_shift=False) if key == "cashier" else login(key)


@pytest.mark.parametrize("key", SELLERS)
def test_a_seller_without_an_open_shift_cannot_check_out_or_hold_and_nothing_is_written(shop, login, db, key):
    c = seller(shop, login, key)
    before, milk_before = counts(db), stock(db, shop["milk"])
    r = checkout(c, [line(shop["milk"])], amount_tendered=60)
    assert r.status_code == 409 and r.json()["detail"] == NO_SHIFT
    r = hold(c, [line(shop["milk"])])
    assert r.status_code == 409 and r.json()["detail"] == NO_SHIFT
    assert counts(db) == before and stock(db, shop["milk"]) == milk_before


@pytest.mark.parametrize("key", SELLERS)
def test_a_seller_with_its_own_open_shift_sells_and_holds_linked_to_that_shift(shop, login, db, key):
    c = seller(shop, login, key)
    s = clock_in(c)
    r = checkout(c, [line(shop["milk"], 2)], amount_tendered=120)
    assert r.status_code == 200, r.text
    bill = db.get(models.Bill, r.json()["bill"]["id"])
    assert bill.shift_id == s["id"] and stock(db, shop["milk"]) == 18
    assert db.query(models.BillPayment).filter_by(bill_id=bill.id).count() == 1
    r = hold(c, [line(shop["rice"])])
    assert r.status_code == 201, r.text
    assert db.get(models.HeldBill, r.json()["id"]).shift_id == s["id"]


@pytest.mark.parametrize("key", ["owner", "manager"])
def test_another_persons_open_shift_does_not_count(shop, login, db, key):
    cashier = login("cashier")                       # the cashier's shift is open
    c = seller(shop, login, key)                           # this seller has none
    before = counts(db)
    assert checkout(c, [line(shop["milk"])], amount_tendered=60).status_code == 409
    assert hold(c, [line(shop["milk"])]).status_code == 409
    assert counts(db) == before
    r = checkout(cashier, [line(shop["milk"])], amount_tendered=60)   # the cashier still sells, on the cashier's shift
    assert r.status_code == 200
    uid = db.query(models.User.id).filter_by(email="cashier@test.local").scalar()
    assert db.get(models.CashierShift, db.get(models.Bill, r.json()["bill"]["id"]).shift_id).user_id == uid


def test_closing_the_shift_blocks_selling_again(shop, login, db):
    m = login("manager")
    s = clock_in(m)
    assert checkout(m, [line(shop["milk"])], amount_tendered=60).status_code == 200
    assert m.post(f"/api/shifts/{s['id']}/close", json={"closing_cash": 60}).status_code == 200
    before = counts(db)
    r = checkout(m, [line(shop["milk"])], amount_tendered=60)
    assert r.status_code == 409 and r.json()["detail"] == NO_SHIFT
    assert counts(db) == before and stock(db, shop["milk"]) == 19


def test_a_blocked_completion_keeps_the_held_bill_and_completes_after_clocking_in(shop, login, db):
    o = shop["owner"]
    first = clock_in(o)
    hid = hold(o, [line(shop["milk"], 3)]).json()["id"]
    assert o.post(f"/api/shifts/{first['id']}/close", json={"closing_cash": 0}).status_code == 200
    before = counts(db)
    r = checkout(o, [line(shop["milk"], 3)], amount_tendered=180, held_bill_id=hid)
    assert r.status_code == 409 and r.json()["detail"] == NO_SHIFT
    db.expire_all()
    h = db.get(models.HeldBill, hid)
    assert (h.status, h.bill_id) == ("held", None) and counts(db) == before and stock(db, shop["milk"]) == 20
    second = clock_in(o)
    r = checkout(o, [line(shop["milk"], 3)], amount_tendered=180, held_bill_id=hid)
    assert r.status_code == 200, r.text
    db.expire_all()
    bill = db.get(models.Bill, r.json()["bill"]["id"])
    assert db.get(models.HeldBill, hid).status == "completed" and bill.shift_id == second["id"] and stock(db, shop["milk"]) == 17


def test_a_retried_payment_after_clock_out_returns_the_saved_bill_never_a_second_one(shop, login, db):
    c = login("cashier")
    sid = c.get("/api/shifts/current").json()["shift"]["id"]
    key = str(uuid.uuid4())
    first = checkout(c, [line(shop["milk"])], amount_tendered=60, client_txn_id=key)
    assert first.status_code == 200
    assert c.post(f"/api/shifts/{sid}/close", json={"closing_cash": 60}).status_code == 200
    again = checkout(c, [line(shop["milk"])], amount_tendered=60, client_txn_id=key)
    assert again.status_code == 200 and again.json()["bill"]["id"] == first.json()["bill"]["id"]
    assert db.query(models.Bill).filter_by(client_txn_id=key).count() == 1 and stock(db, shop["milk"]) == 19
    assert checkout(c, [line(shop["milk"])], amount_tendered=60, client_txn_id=str(uuid.uuid4())).status_code == 409


def test_an_accountant_never_sells_or_opens_a_shift_even_with_the_billing_page(shop, app, make_user, db):
    from fastapi.testclient import TestClient
    make_user("acc.till@test.local", "Accountant", ["billing", "customers", "accounts"])
    a = TestClient(app)
    assert a.post("/api/login", json={"email": "acc.till@test.local", "password": PASSWORD}).status_code == 200
    before = counts(db)
    r = a.post("/api/shifts/open", json={"opening_cash": 0})
    assert r.status_code == 403 and r.json()["detail"] == NOT_A_SELLER
    r = checkout(a, [line(shop["milk"])], amount_tendered=60)
    assert r.status_code == 403 and r.json()["detail"] == NOT_A_SELLER
    r = hold(a, [line(shop["milk"])])
    assert r.status_code == 403 and r.json()["detail"] == NOT_A_SELLER
    assert counts(db) == before and db.query(models.CashierShift).count() == 0 and stock(db, shop["milk"]) == 20
    till = a.get("/api/billing/settings").json()
    assert till["can_sell"] is False and till["shift_required"] is False and till["shift"] is None
    cur = a.get("/api/shifts/current").json()
    assert cur["can_sell"] is False and cur["required"] is False
    a.close()


@pytest.mark.parametrize("key", SELLERS)
def test_the_till_and_shift_page_tell_every_seller_that_a_shift_is_required(shop, login, key):
    c = seller(shop, login, key)
    till = c.get("/api/billing/settings").json()
    assert till["shift_required"] is True and till["can_sell"] is True and till["shift"] is None
    cur = c.get("/api/shifts/current").json()
    assert cur["required"] is True and cur["can_sell"] is True and cur["shift"] is None
    s = clock_in(c)
    assert c.get("/api/billing/settings").json()["shift"]["id"] == s["id"]


def test_refund_payouts_keep_the_cashier_only_rule(shop, login, db):
    """D1 did not change refunds: a Cashier needs an open shift to pay one out; the Store Manager still may without one."""
    cashier, m = login("cashier"), login("manager")              # the manager has no shift
    bill = checkout(cashier, [line(shop["milk"], 2)], amount_tendered=120).json()["bill"]
    item = cashier.get(f"/api/returns/bills/{bill['id']}").json()["lines"][0]["bill_item_id"]

    def approved_return():
        rid = cashier.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": item, "quantity": 1,
                                                 "reason": "not_needed", "item_condition": "resellable"}).json()["id"]
        assert m.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
        return rid

    first, second = approved_return(), approved_return()
    sid = cashier.get("/api/shifts/current").json()["shift"]["id"]
    assert cashier.post(f"/api/shifts/{sid}/close", json={"closing_cash": 120}).status_code == 200
    r = cashier.post(f"/api/returns/{first}/complete", json={"refund_method": "cash"})
    assert r.status_code == 409 and r.json()["detail"] == NO_SHIFT                       # Cashier: unchanged
    r = m.post(f"/api/returns/{second}/complete", json={"refund_method": "cash"})
    assert r.status_code == 200, r.text                                                  # Manager without a shift: unchanged
    db.expire_all()
    assert db.get(models.ReturnRequest, second).refund_shift_id is None
