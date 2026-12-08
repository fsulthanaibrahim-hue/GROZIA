"""The Stock Transfers workflow end to end against the database: both directions, reject, dispatch, receipt (full,
partial with damaged / missing), totals that never grow, refusals (too many units, expired batch, repeated dispatch /
receipt, two approved transfers competing for the same stock), the before / after figures on the detail, and the
503 a schema that is behind the code produces (the cause of the reported error) naming the fix."""
from datetime import timedelta

import pytest

from app import models
from app.services import finance

TODAY = finance.today_ist()


@pytest.fixture
def owner(login):
    return login("owner")


@pytest.fixture
def manager(login):
    return login("manager")


def entry(c, pid, **kw):
    if kw.get("kind") == "received":
        kw.setdefault("unit_cost", "10")  # goods received always carry a purchase cost
    r = c.post(f"/api/inventory/products/{pid}/stock", json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def stock(db, pid):
    db.expire_all()
    g = db.get(models.LocationStock, (pid, models.GODOWN_ID))
    return db.get(models.Product, pid).stock_quantity, (g.quantity if g else 0)


def setup(owner):
    """Godown 100 (batch G-1), Store 20 (batch S-1): 120 in all."""
    pid = owner.post("/api/products", json={"name": "Sugar 1kg", "category": "Grocery", "price": 50}).json()["id"]
    entry(owner, pid, kind="count", quantity=0)
    entry(owner, pid, kind="received", quantity=20, batch_number="S-1", expires_on=str(TODAY + timedelta(days=90)))
    entry(owner, pid, kind="received", quantity=100, location="godown", batch_number="G-1", unit_cost="40",
          expires_on=str(TODAY + timedelta(days=60)), manufactured_on=str(TODAY - timedelta(days=3)))
    return pid


def req(c, pid, n, frm="godown", to="store", **item):
    return c.post("/api/transfers", json={"from_location": frm, "to_location": to, "reason": "Shelf needs it",
                                          "items": [{"product_id": pid, "quantity": n, **item}]})


def run(owner, manager, tid, pid, received, damaged=0, missing=0, dispatched=None):
    assert owner.post(f"/api/transfers/{tid}/approve", json={}).status_code == 200
    body = {"items": [{"product_id": pid, "quantity": dispatched}]} if dispatched is not None else {}
    assert manager.post(f"/api/transfers/{tid}/dispatch", json=body).status_code == 200
    r = manager.post(f"/api/transfers/{tid}/receive", json={"items": [{"product_id": pid, "received": received, "damaged": damaged,
                                                                        "missing": missing, "note": "2 bags torn" if damaged else None}]})
    assert r.status_code == 200, r.text
    return r.json()


def test_godown_to_store_30_keeps_the_total(owner, manager, db):
    pid = setup(owner)
    r = req(manager, pid, 30)
    assert r.status_code == 201 and r.json()["status"] == "pending_approval" and r.json()["ref"].startswith("TR-")
    tid = r.json()["id"]
    assert stock(db, pid) == (20, 100)                           # a request moves nothing
    assert owner.post(f"/api/transfers/{tid}/approve", json={}).status_code == 200
    assert stock(db, pid) == (20, 100)                           # nor does approval
    assert manager.post(f"/api/transfers/{tid}/dispatch", json={}).status_code == 200
    assert stock(db, pid) == (20, 70)                            # in transit: out of the Godown, not yet in the Store
    assert manager.post(f"/api/transfers/{tid}/dispatch", json={}).status_code == 409   # never twice
    r = manager.post(f"/api/transfers/{tid}/receive", json={"items": [{"product_id": pid, "received": 30}]})
    assert r.status_code == 200 and r.json()["status"] == "received"
    assert stock(db, pid) == (50, 70) and sum(stock(db, pid)) == 120
    assert manager.post(f"/api/transfers/{tid}/receive", json={"items": [{"product_id": pid, "received": 30}]}).status_code == 409
    d = owner.get(f"/api/transfers/{tid}").json()
    assert d["items"][0]["stock_moves"] == [
        {**d["items"][0]["stock_moves"][0], "location": "Godown", "before": 100, "after": 70, "change": -30},
        {**d["items"][0]["stock_moves"][1], "location": "Store", "before": 20, "after": 50, "change": 30}]
    assert [h["action"] for h in d["history"]] == ["TRANSFER_REQUEST", "TRANSFER_APPROVE", "TRANSFER_DISPATCH", "TRANSFER_RECEIVE"]
    assert (d["requested_by"], d["decided_by"], d["dispatched_by"], d["received_by"]) == (
        "manager@test.local", "owner@test.local", "manager@test.local", "manager@test.local")
    dst = db.query(models.StockBatch).filter_by(product_id=pid, batch_number="G-1", location_id=models.STORE_ID).one()
    assert (dst.remaining_quantity, dst.unit_cost, str(dst.expires_on)) == (30, 40, str(TODAY + timedelta(days=60)))


def test_store_to_godown(owner, manager, db):
    pid = setup(owner)
    t = req(manager, pid, 5, frm="store", to="godown").json()
    run(owner, manager, t["id"], pid, received=5)
    assert stock(db, pid) == (15, 105)


def test_reject_and_cancel_move_nothing(owner, manager, db):
    pid = setup(owner)
    t = req(manager, pid, 10).json()
    assert owner.post(f"/api/transfers/{t['id']}/reject", json={"reason": "x"}).status_code == 422   # a real reason is required
    r = owner.post(f"/api/transfers/{t['id']}/reject", json={"reason": "Godown stock is reserved"})
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["decision_note"] == "Godown stock is reserved"
    assert owner.post(f"/api/transfers/{t['id']}/approve", json={}).status_code == 409
    t2 = req(manager, pid, 10).json()
    owner.post(f"/api/transfers/{t2['id']}/approve", json={})
    assert owner.post(f"/api/transfers/{t2['id']}/cancel", json={"reason": "Not needed after all"}).json()["status"] == "cancelled"
    assert stock(db, pid) == (20, 100)


def test_partial_receipt_with_damaged_and_missing(owner, manager, db):
    pid = setup(owner)
    t = req(manager, pid, 30).json()
    # 30 approved, 28 actually sent; at the Store 25 accepted, 2 damaged, 1 missing
    assert manager.post(f"/api/transfers/{t['id']}/receive", json={"items": [{"product_id": pid, "received": 1}]}).status_code == 409
    bad = None
    owner.post(f"/api/transfers/{t['id']}/approve", json={})
    manager.post(f"/api/transfers/{t['id']}/dispatch", json={"items": [{"product_id": pid, "quantity": 28}]})
    bad = manager.post(f"/api/transfers/{t['id']}/receive", json={"items": [{"product_id": pid, "received": 25, "damaged": 2, "missing": 2}]})
    assert bad.status_code == 422                                # must add up to what was dispatched (no excess)
    d = manager.post(f"/api/transfers/{t['id']}/receive", json={"items": [{"product_id": pid, "received": 25, "damaged": 2, "missing": 1,
                                                                           "note": "2 bags torn, 1 short"}]}).json()
    assert d["status"] == "partially_received" and d["has_discrepancy"]
    assert d["totals"] == {"requested": 30, "approved": 30, "dispatched": 28, "received": 25, "damaged": 2, "missing": 1}
    assert stock(db, pid) == (45, 72)                            # 120 - 3 lost in transit, nothing created
    assert sum(stock(db, pid)) == 120 - 3


def test_refusals(owner, manager, db):
    pid = setup(owner)
    r = req(manager, pid, 101)
    assert r.status_code == 409 and "only 100" in r.json()["detail"]
    assert req(manager, pid, 0).status_code == 422
    assert manager.post("/api/transfers", json={"from_location": "godown", "to_location": "godown", "reason": "Same place",
                                                "items": [{"product_id": pid, "quantity": 1}]}).status_code == 422
    entry(owner, pid, kind="received", quantity=5, location="godown", batch_number="OLD", expires_on=str(TODAY + timedelta(days=1)))
    old = db.query(models.StockBatch).filter_by(batch_number="OLD").one()
    old.expires_on = TODAY - timedelta(days=1)
    db.commit()
    r = req(manager, pid, 5, batch_id=old.id)
    assert r.status_code == 409 and "expired" in r.json()["detail"]
    # two approved transfers cannot together send more than the Godown holds
    a, b = req(manager, pid, 60).json(), req(manager, pid, 60).json()
    for t in (a, b):
        owner.post(f"/api/transfers/{t['id']}/approve", json={})
    assert manager.post(f"/api/transfers/{a['id']}/dispatch", json={}).status_code == 200
    r = manager.post(f"/api/transfers/{b['id']}/dispatch", json={})
    assert r.status_code == 409 and "only 45" in r.json()["detail"]        # 105 - 60 (expired units are never sent)
    assert stock(db, pid) == (20, 45)


def test_owner_creates_and_approves_own_request(owner, db):
    pid = setup(owner)
    t = req(owner, pid, 10).json()
    assert t["status"] == "pending_approval"
    assert owner.post(f"/api/transfers/{t['id']}/approve", json={}).json()["status"] == "approved"


def test_schema_behind_is_a_503_that_names_the_fix(monkeypatch):
    """The reported 503: the model had a column the database did not have yet (migration not applied)."""
    import asyncio

    from sqlalchemy.exc import ProgrammingError

    from app.core import exceptions

    class Orig(Exception):
        pgcode = "42703"

    monkeypatch.setattr(exceptions, "schema_behind", lambda: "0029 < 0030")

    class Req:
        method, url = "POST", type("U", (), {"path": "/api/transfers"})()

    resp = asyncio.run(exceptions.schema_mismatch(Req(), ProgrammingError("INSERT", {}, Orig('column "source_batch_id" does not exist'))))
    assert resp.status_code == 503
    assert b"alembic upgrade head" in resp.body and b"0029" in resp.body
