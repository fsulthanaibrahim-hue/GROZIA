"""My Shift cash reconciliation, duration and permissions: the brief's scenarios, checked against the rows the API wrote.

expected cash = opening + cash sales + cash paid on customer accounts - cash refunds paid from the drawer
difference    = counted - expected   (positive: excess, negative: shortage, zero: balanced)
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import models

PHONE = "9876500001"


@pytest.fixture
def shop(db, login):
    """Pen Rs.10, Book Rs.80, Eraser Rs.20, Bag Rs.500 (no GST needed for these figures); plenty counted."""
    owner = login("owner")
    ids = {}
    for name, price in (("Pen", 10), ("Book", 80), ("Eraser", 20), ("Bag", 500)):
        p = models.Product(name=name, category="Stationery", price=price, gst_rate=0, cost_price=price / 2)
        db.add(p)
        db.commit()
        assert owner.post(f"/api/inventory/products/{p.id}/stock", json={"kind": "count", "quantity": 50}).status_code == 200
        ids[name] = p.id
    return {"owner": owner, **ids}


def sell(c, items, method="cash", **extra):
    body = {"customer_phone": PHONE, "customer_name": "Asha", "payment_method": method, "client_txn_id": str(uuid.uuid4()),
            "items": [{"product_id": pid, "quantity": q} for pid, q in items], **extra}
    r = c.post("/api/billing/checkout", json=body)
    assert r.status_code == 200, r.text
    return r.json()["bill"]


def open_shift(c, cash=100):
    r = c.post("/api/shifts/open", json={"opening_cash": cash})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def close(c, sid, counted, note=None):
    return c.post(f"/api/shifts/{sid}/close", json={"closing_cash": counted, "note": note})


@pytest.mark.parametrize("counted, result, diff, note", [
    (110, "matched", 0.0, None),                 # 1. balanced
    (100, "short", -10.0, "Rs.10 missing"),      # 2. shortage of 10
    (890, "excess", 780.0, "Extra notes found"), # 3. excess of 780: the count differs, the formula does not
])
def test_cash_sale_then_count(shop, login, db, counted, result, diff, note):
    c = login("cashier", open_shift=False)
    sid = open_shift(c, 100)
    sell(c, [(shop["Pen"], 1)], amount_tendered=50)                  # Rs.40 change handed back: only Rs.10 stays
    live = c.get("/api/shifts/current").json()["shift"]["live"]
    assert (live["cash_sales"], live["expected_cash"]) == (10.0, 110.0)
    if note:  # a difference cannot be closed without saying why
        r = close(c, sid, counted)
        assert r.status_code == 422 and "note" in r.json()["detail"]
    r = close(c, sid, counted, note)
    assert r.status_code == 200, r.text
    s = r.json()["summary"]
    assert (s["expected_cash"], s["cash_difference"], s["result"]) == (110.0, diff, result)
    db.expire_all()
    row = db.get(models.CashierShift, sid)
    assert (float(row.expected_cash), float(row.closing_cash), float(row.cash_difference), row.closing_note, row.status) == \
        (110.0, float(counted), diff, note, "closed")


@pytest.mark.parametrize("method", ["upi", "card"])
def test_upi_and_card_sales_and_refunds_never_touch_the_drawer(shop, login, db, method):
    """4 / 5: a Rs.500 UPI or card sale leaves the drawer at the opening Rs.100; refunding it the same way changes nothing."""
    c, m = login("cashier", open_shift=False), login("manager")
    sid = open_shift(c, 100)
    bill = sell(c, [(shop["Bag"], 1)], method=method, payment_reference="REF-1")
    live = c.get("/api/shifts/current").json()["shift"]["live"]
    assert live[f"{method}_sales"] == 500.0 and live["cash_sales"] == 0.0 and live["expected_cash"] == 100.0
    item = db.query(models.BillItem).filter_by(bill_id=bill["id"]).one()
    rid = c.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": item.id, "quantity": 1, "reason": "damaged",
                                       "item_condition": "damaged", "refund_method": method}).json()["id"]
    assert m.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert c.post(f"/api/returns/{rid}/complete", json={"refund_method": method, "refund_reference": "RF-1"}).status_code == 200
    live = c.get("/api/shifts/current").json()["shift"]["live"]
    assert live["cash_refunds"] == 0.0 and live["refunds"] == 500.0 and live["expected_cash"] == 100.0
    assert close(c, sid, 100).json()["summary"]["result"] == "matched"


def test_cash_refund_paid_from_the_drawer_is_linked_to_the_shift(shop, login, db):
    """6: opening 100 + cash sale 100 - cash refund 20 = 180 counted -> balanced."""
    c, m = login("cashier", open_shift=False), login("manager")
    sid = open_shift(c, 100)
    bill = sell(c, [(shop["Book"], 1), (shop["Eraser"], 1)], amount_tendered=100)
    eraser = db.query(models.BillItem).filter_by(bill_id=bill["id"], product_id=shop["Eraser"]).one()
    rid = c.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": eraser.id, "quantity": 1, "reason": "damaged",
                                       "item_condition": "damaged", "refund_method": "cash"}).json()["id"]
    assert m.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert c.get("/api/shifts/current").json()["shift"]["live"]["expected_cash"] == 200.0   # approved, not paid yet: no change
    assert c.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    db.expire_all()
    assert db.get(models.ReturnRequest, rid).refund_shift_id == sid                        # the drawer it came out of
    r = close(c, sid, 180)
    s = r.json()["summary"]
    assert (s["cash_sales"], s["cash_refunds"], s["expected_cash"], s["result"]) == (100.0, 20.0, 180.0, "matched")
    # the refund belongs to that shift only: the cashier's next shift starts clean
    sid2 = open_shift(c, 50)
    assert c.get("/api/shifts/current").json()["shift"]["live"]["cash_refunds"] == 0.0
    assert close(c, sid2, 50).status_code == 200


def test_cancelled_held_and_unpaid_never_count(shop, login, db):
    """7: a cancelled bill, a held bill and an approved-but-unpaid refund leave expected cash alone."""
    c, m = login("cashier", open_shift=False), login("manager")
    sid = open_shift(c, 100)
    keep = sell(c, [(shop["Pen"], 1)], amount_tendered=10)
    gone = sell(c, [(shop["Book"], 1)], amount_tendered=80)
    assert c.post(f"/api/bills/{gone['id']}/cancel", json={"reason": "Customer changed mind"}).status_code == 200
    assert c.post("/api/billing/held", json={"items": [{"product_id": shop["Bag"], "quantity": 1}]}).status_code == 201
    item = db.query(models.BillItem).filter_by(bill_id=keep["id"]).one()
    rid = c.post("/api/returns", json={"bill_id": keep["id"], "bill_item_id": item.id, "quantity": 1, "reason": "damaged",
                                       "item_condition": "damaged", "refund_method": "cash"}).json()["id"]
    assert m.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    cur = c.get("/api/shifts/current").json()
    live = cur["shift"]["live"]
    assert (live["bills"], live["cancelled_bills"], live["cash_sales"], live["cash_refunds"], live["expected_cash"]) == (1, 1, 10.0, 0.0, 110.0)
    assert len(cur["held"]) == 1 and cur["held"][0]["reference"].startswith("HB-")           # shown apart, not a sale
    assert {b["payment_status"] for b in cur["recent_bills"]} == {"paid", "cancelled"}       # both listed, one counted
    assert close(c, sid, 110).json()["summary"]["bills"] == 1


def test_duration_comes_from_the_real_clock_in(shop, login, db):
    """8: a shift opened 7 days ago reads ~168 h on every read; once closed the duration is fixed."""
    c = login("cashier", open_shift=False)
    sid = open_shift(c, 100)
    db.query(models.CashierShift).filter_by(id=sid).update({"opened_at": datetime.now(timezone.utc) - timedelta(days=7, minutes=5)})
    db.commit()
    s1 = c.get("/api/shifts/current").json()["shift"]
    assert 7 * 1440 + 5 <= s1["duration_minutes"] <= 7 * 1440 + 6
    assert s1["opened_at"].endswith("+00:00") and s1["server_time"].endswith("+00:00")    # explicit offset: no timezone guessing
    opened, now = datetime.fromisoformat(s1["opened_at"]), datetime.fromisoformat(s1["server_time"])
    assert int((now - opened).total_seconds() // 60) == s1["duration_minutes"]
    done = close(c, sid, 100).json()
    first = done["duration_minutes"]
    again = c.get(f"/api/shifts/{sid}").json()
    assert again["duration_minutes"] == first and again["closed_at"] == done["closed_at"]    # a closed shift's duration never moves


def test_closing_creates_exactly_one_record_and_refuses_moved_figures(shop, login, db):
    """9: one close only; a close based on stale figures is refused and the shift stays open."""
    c = login("cashier", open_shift=False)
    sid = open_shift(c, 100)
    sell(c, [(shop["Pen"], 1)], amount_tendered=10)
    r = c.post(f"/api/shifts/{sid}/close", json={"closing_cash": 100, "expected_cash": "100.00"})   # counted before the sale
    assert r.status_code == 409 and "110" in r.json()["detail"]
    db.expire_all()
    assert db.get(models.CashierShift, sid).status == "open"
    assert c.post(f"/api/shifts/{sid}/close", json={"closing_cash": 110, "expected_cash": "110.00"}).status_code == 200
    assert close(c, sid, 110).status_code == 409                                            # double click / second tab
    assert db.query(models.CashierShift).filter_by(user_id=db.get(models.CashierShift, sid).user_id).count() == 1
    closed = c.get("/api/shifts", params={"status": "closed", "page": 1, "page_size": 10}).json()
    assert closed["total"] == 1 and closed["items"][0]["id"] == sid
    assert db.query(models.AuditLog).filter_by(action="SHIFT_CLOSE").count() == 1
    assert c.post("/api/shifts/open", json={"opening_cash": -1}).status_code == 422            # opening cash validated
    assert c.post("/api/shifts/open", json={}).status_code == 422                               # and required
    assert close(c, sid, -5).status_code == 422


def test_four_roles(shop, login, db):
    """10: cashier own only; owner and manager all; accountant reads all but cannot clock in or close."""
    c = login("cashier", open_shift=False)
    other = login("cashier", email="cashier2@test.local", open_shift=False)
    sid = open_shift(c, 100)
    sell(c, [(shop["Pen"], 1)], amount_tendered=10)
    assert close(c, sid, 110).status_code == 200
    osid = open_shift(other, 10)

    assert other.get(f"/api/shifts/{sid}").status_code == 404                               # not their shift
    assert other.post(f"/api/shifts/{sid}/close", json={"closing_cash": 0}).status_code == 404
    assert [s["id"] for s in other.get("/api/shifts", params={"scope": "all"}).json()] == [osid]   # 'all' falls back to own

    acc = login("accountant")
    ids = {s["id"] for s in acc.get("/api/shifts", params={"scope": "all"}).json()}
    assert {sid, osid} <= ids
    d = acc.get(f"/api/shifts/{sid}").json()
    assert d["summary"]["expected_cash"] == 110.0 and len(d["bills"]) == 1
    assert acc.post("/api/shifts/open", json={"opening_cash": 0}).status_code == 403          # no till
    assert acc.post(f"/api/shifts/{osid}/close", json={"closing_cash": 10}).status_code == 403
    assert acc.get("/api/shifts/current").status_code == 403

    for key in ("owner", "manager"):
        u = shop["owner"] if key == "owner" else login("manager")
        assert {sid, osid} <= {s["id"] for s in u.get("/api/shifts", params={"scope": "all"}).json()}
        assert u.get(f"/api/shifts/{sid}").json()["closing_cash"] == 110.0
    # a closed shift has no edit route at all
    assert shop["owner"].put(f"/api/shifts/{sid}", json={"closing_cash": 1}).status_code == 405
