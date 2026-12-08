"""Store / Godown locations and stock transfers: Store and Godown kept apart, request -> Owner approval -> dispatch ->
receipt (with damaged / missing units), batches travelling with the goods, exactly-once stock moves, the Owner-only
steps, cancellation rules, and that billing sells Store stock only."""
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


def product(owner, name="Atta 5kg", reorder_level=5):
    r = owner.post("/api/products", json={"name": name, "category": "Grocery", "price": 250, "reorder_level": reorder_level})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def entry(client, pid, **kw):
    if kw.get("kind") == "received":
        kw.setdefault("unit_cost", "10")  # goods received always carry a purchase cost
    r = client.post(f"/api/inventory/products/{pid}/stock", json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def stock(db, pid):
    db.expire_all()
    p = db.get(models.Product, pid)
    g = db.get(models.LocationStock, (pid, models.GODOWN_ID))
    return p.stock_quantity, (g.quantity if g else 0)


def setup_atta(owner):
    """Atta: 4 on the Store floor, 50 in the Godown in two dated batches."""
    pid = product(owner)
    entry(owner, pid, kind="count", quantity=4)
    entry(owner, pid, kind="received", quantity=20, location="godown", batch_number="G-EARLY",
          expires_on=str(TODAY + timedelta(days=20)))
    entry(owner, pid, kind="received", quantity=30, location="godown", batch_number="G-LATE",
          expires_on=str(TODAY + timedelta(days=90)))
    return pid


def request(client, pid, qty, **kw):
    body = {"from_location": "godown", "to_location": "store", "items": [{"product_id": pid, "quantity": qty}],
            "reason": "Shelf is running low", **kw}
    return client.post("/api/transfers", json=body)


def test_store_and_godown_are_kept_apart(owner, db):
    pid = setup_atta(owner)
    assert stock(db, pid) == (4, 50)
    listed = next(p for p in owner.get("/api/products").json() if p["id"] == pid)
    assert listed["stock_quantity"] == 4 and listed["godown_quantity"] == 50 and listed["stock_status"] == "low"
    d = owner.get(f"/api/products/{pid}/detail").json()
    assert d["stock"] == {"store": 4, "godown": 50, "store_unbatched": 4, "godown_unbatched": 0}
    assert {(b["batch_number"], b["location"]) for b in d["batches"]} == {("G-EARLY", "Godown"), ("G-LATE", "Godown")}
    # the product list's expiry column describes the Store only: no Store batches, so no expiry there
    assert listed["expiry"]["batches_in_stock"] == 0
    # a Godown count / adjustment changes the Godown only
    entry(owner, pid, kind="adjustment", quantity=-2, location="godown", reason="Torn bags")
    assert stock(db, pid) == (4, 48)
    low = owner.get("/api/products", params={"stock": "low", "page": 1, "page_size": 20}).json()
    assert [p["id"] for p in low["items"]] == [pid]


def test_full_transfer_lifecycle_with_owner_approval(owner, manager, login, db):
    pid = setup_atta(owner)
    r = request(manager, pid, 25)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["status"] == "pending_approval" and t["ref"] == f"TR-{t['id']:05d}" and t["requested_by"] == "manager@test.local"
    assert stock(db, pid) == (4, 50)                                    # a request moves nothing
    owner_bell = db.query(models.Notification).join(models.User, models.User.id == models.Notification.user_id).filter(
        models.User.role == "Owner", models.Notification.kind == "stock_transfer").count()
    assert owner_bell == 1

    # the Manager cannot approve (own request or not), nor dispatch before approval
    r = manager.post(f"/api/transfers/{t['id']}/approve", json={})
    assert r.status_code == 403 and "Only the Owner" in r.json()["detail"]
    assert manager.post(f"/api/transfers/{t['id']}/reject", json={"reason": "Not needed"}).status_code == 403
    assert manager.post(f"/api/transfers/{t['id']}/dispatch", json={}).status_code == 409
    assert manager.get(f"/api/transfers/{t['id']}").json()["can"]["approve"] is False

    r = owner.post(f"/api/transfers/{t['id']}/approve", json={"items": [{"product_id": pid, "quantity": 24}], "note": "OK"})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["items"][0]["approved"] == 24
    assert owner.post(f"/api/transfers/{t['id']}/approve", json={}).status_code == 409    # decided once

    r = manager.post(f"/api/transfers/{t['id']}/dispatch", json={"items": [{"product_id": pid, "quantity": 25}]})
    assert r.status_code == 422                                          # more than approved
    r = manager.post(f"/api/transfers/{t['id']}/dispatch", json={"note": "Van 2"})
    assert r.status_code == 200 and r.json()["status"] == "in_transit"
    assert stock(db, pid) == (4, 26)                                     # left the Godown, not yet in the Store
    batches = r.json()["items"][0]["batches"]
    assert batches == [{"batch_number": "G-EARLY", "expires_on": str(TODAY + timedelta(days=20)), "quantity": 20, "received": None},
                       {"batch_number": "G-LATE", "expires_on": str(TODAY + timedelta(days=90)), "quantity": 4, "received": None}]
    assert manager.post(f"/api/transfers/{t['id']}/dispatch", json={}).status_code == 409   # no second dispatch
    assert stock(db, pid) == (4, 26)

    # receipt with a discrepancy: 21 good, 2 damaged, 1 missing
    bad = {"items": [{"product_id": pid, "received": 21, "damaged": 2, "missing": 0}]}
    assert manager.post(f"/api/transfers/{t['id']}/receive", json=bad).status_code == 422   # must add up to 24
    r = manager.post(f"/api/transfers/{t['id']}/receive",
                     json={"items": [{"product_id": pid, "received": 21, "damaged": 2, "missing": 1}], "note": "2 bags torn"})
    assert r.status_code == 200 and r.json()["status"] == "partially_received" and r.json()["has_discrepancy"]
    assert stock(db, pid) == (25, 26)                                    # only accepted units reach the Store
    again = manager.post(f"/api/transfers/{t['id']}/receive", json={"items": [{"product_id": pid, "received": 24}]})
    assert again.status_code == 409 and stock(db, pid) == (25, 26)        # never added twice
    # the batches travelled: G-EARLY (20) then 1 of G-LATE, with the same numbers and dates, in the Store
    B = models.StockBatch
    store_batches = {b.batch_number: (b.remaining_quantity, b.expires_on) for b in db.query(B).filter_by(product_id=pid, location_id=models.STORE_ID)}
    assert store_batches == {"G-EARLY": (20, TODAY + timedelta(days=20)), "G-LATE": (1, TODAY + timedelta(days=90))}
    godown_batches = {b.batch_number: b.remaining_quantity for b in db.query(B).filter_by(product_id=pid, location_id=models.GODOWN_ID)}
    assert godown_batches == {"G-EARLY": 0, "G-LATE": 26}
    # the ledger: one transfer_out at the Godown, one transfer_in at the Store
    M = models.StockMovement
    moves = [(m.movement_type, m.location_id, m.quantity_change, m.quantity_after)
             for m in db.query(M).filter(M.transfer_id == t["id"]).order_by(M.id)]
    assert moves == [("transfer_out", models.GODOWN_ID, -24, 26), ("transfer_in", models.STORE_ID, 21, 25)]
    # the Owner hears about the discrepancy; every step is in the audit log
    assert db.query(models.Notification).filter(models.Notification.title.like("%discrepancy%")).count() >= 1
    actions = [a.action for a in db.query(models.AuditLog).filter_by(entity_type="stock_transfer", entity_id=str(t["id"])).order_by(models.AuditLog.id)]
    assert actions == ["TRANSFER_REQUEST", "TRANSFER_APPROVE", "TRANSFER_DISPATCH", "TRANSFER_RECEIVE"]
    d = owner.get(f"/api/transfers/{t['id']}").json()
    assert d["totals"] == {"requested": 25, "approved": 24, "dispatched": 24, "received": 21, "damaged": 2, "missing": 1}
    assert [h["action"] for h in d["history"]] == actions


def test_owner_only_rejection_and_cancellation_rules(owner, manager, login, db):
    pid = setup_atta(owner)
    t1 = request(manager, pid, 5).json()
    r = owner.post(f"/api/transfers/{t1['id']}/reject", json={"reason": "Enough on the shelf"})
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["decision_note"] == "Enough on the shelf"
    assert owner.post(f"/api/transfers/{t1['id']}/approve", json={}).status_code == 409
    # pending: the requester may cancel it
    t2 = request(manager, pid, 5).json()
    assert manager.post(f"/api/transfers/{t2['id']}/cancel", json={"reason": "Typo"}).json()["status"] == "cancelled"
    # approved: only the Owner may cancel it
    t3 = request(manager, pid, 5).json()
    owner.post(f"/api/transfers/{t3['id']}/approve", json={})
    r = manager.post(f"/api/transfers/{t3['id']}/cancel", json={"reason": "Not needed"})
    assert r.status_code == 403 and "Owner only" in r.json()["detail"]
    assert owner.post(f"/api/transfers/{t3['id']}/cancel", json={"reason": "Not needed"}).json()["status"] == "cancelled"
    # in transit: nobody can cancel (the goods already left)
    t4 = request(manager, pid, 5).json()
    owner.post(f"/api/transfers/{t4['id']}/approve", json={})
    manager.post(f"/api/transfers/{t4['id']}/dispatch", json={})
    assert owner.post(f"/api/transfers/{t4['id']}/cancel", json={"reason": "Changed mind"}).status_code == 409
    assert stock(db, pid) == (4, 45)


def test_requests_and_dispatch_check_the_source_stock(owner, manager, db):
    pid = setup_atta(owner)
    r = request(manager, pid, 51)
    assert r.status_code == 409 and "only 50 unit(s) in the Godown" in r.json()["detail"]
    t = request(manager, pid, 40).json()
    owner.post(f"/api/transfers/{t['id']}/approve", json={})
    entry(owner, pid, kind="adjustment", quantity=-15, location="godown", reason="Water damage")   # 35 left meanwhile
    r = manager.post(f"/api/transfers/{t['id']}/dispatch", json={})
    assert r.status_code == 409 and "only 35 unit(s) in the Godown now" in r.json()["detail"]
    assert stock(db, pid) == (4, 35)                                     # nothing moved
    assert manager.post(f"/api/transfers/{t['id']}/dispatch", json={"items": [{"product_id": pid, "quantity": 35}]}).status_code == 200
    assert stock(db, pid) == (4, 0)
    # a new product with no Store history at all may be requested (the Store starts at 0); one sold while uncounted
    # must be counted first (test_inventory_locations.test_new_product_received_into_the_godown_can_be_moved_to_the_store)
    fresh = product(owner, "Sugar 1kg")
    entry(owner, fresh, kind="received", quantity=10, location="godown")
    assert request(manager, fresh, 5).status_code == 201


def test_expired_godown_batches_are_never_transferred(owner, manager, db):
    pid = product(owner, "Curd")
    entry(owner, pid, kind="count", quantity=0)
    entry(owner, pid, kind="received", quantity=10, location="godown", batch_number="OLD", expires_on=str(TODAY + timedelta(days=1)))
    B = models.StockBatch
    b = db.query(B).filter_by(product_id=pid, batch_number="OLD").one()
    b.expires_on = TODAY - timedelta(days=1)                            # it has expired since
    db.commit()
    t = request(manager, pid, 5).json()
    owner.post(f"/api/transfers/{t['id']}/approve", json={})
    r = manager.post(f"/api/transfers/{t['id']}/dispatch", json={})
    assert r.status_code == 409 and "expired batches are never transferred" in r.json()["detail"]
    assert stock(db, pid) == (0, 10)


def test_store_to_godown_and_billing_sells_store_stock_only(owner, manager, login, db):
    pid = setup_atta(owner)
    entry(owner, pid, kind="received", quantity=10, batch_number="S-1", expires_on=str(TODAY + timedelta(days=60)))  # Store: 14
    t = owner.post("/api/transfers", json={"from_location": "store", "to_location": "godown", "reason": "Overstocked shelf",
                                           "items": [{"product_id": pid, "quantity": 6}]}).json()
    owner.post(f"/api/transfers/{t['id']}/approve", json={})
    owner.post(f"/api/transfers/{t['id']}/dispatch", json={})
    owner.post(f"/api/transfers/{t['id']}/receive", json={"items": [{"product_id": pid, "received": 6}]})
    assert stock(db, pid) == (8, 56)
    assert owner.get(f"/api/transfers/{t['id']}").json()["status"] == "received"
    # a Godown batch scanned at the till is refused; the Store's stock is what checkout checks
    gb = db.query(models.StockBatch).filter_by(product_id=pid, location_id=models.GODOWN_ID, batch_number="G-LATE").one()
    cashier = login("cashier")
    cashier.post("/api/shifts/open", json={"opening_cash": 0})
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876500001", "customer_name": "Asha", "payment_method": "cash",
                                                    "amount_tendered": 5000, "items": [{"product_id": pid, "quantity": 9}]})
    assert r.status_code == 409                                          # 8 on the Store floor, Godown units are not sold
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876500001", "customer_name": "Asha", "payment_method": "cash",
                                                    "amount_tendered": 5000, "items": [{"product_id": pid, "quantity": 1, "batch_id": gb.id}]})
    assert r.status_code == 409 and "in the Godown" in r.json()["detail"]
    assert stock(db, pid) == (8, 56)


def test_permissions_cashier_refused_accountant_reads_only(owner, manager, login):
    pid = setup_atta(owner)
    t = request(manager, pid, 5).json()
    clients = {}
    for who in ("cashier", "accountant"):
        c = clients[who] = login(who)
        # an Accountant may read the records (valuation / audit); a Cashier may not
        assert c.get("/api/transfers").status_code == (200 if who == "accountant" else 403)
        assert c.get(f"/api/transfers/{t['id']}").status_code == (200 if who == "accountant" else 403)
        assert request(c, pid, 5).status_code == 403
        for step, body in (("approve", {}), ("reject", {"reason": "No reason"}), ("dispatch", {}), ("cancel", {"reason": "No reason"}),
                           ("receive", {"items": [{"product_id": pid, "received": 5}]})):
            assert c.post(f"/api/transfers/{t['id']}/{step}", json=body).status_code == 403, (who, step)
        assert c.get("/api/dashboard/operations").status_code == 403
    acc = clients["accountant"].get(f"/api/transfers/{t['id']}").json()
    assert acc["can"] == {"approve": False, "dispatch": False, "receive": False, "cancel": False}
    assert clients["accountant"].get("/api/transfers").json()["can_request"] is False
    assert manager.get("/api/transfers", params={"status": "open"}).json()["counts"]["pending_approval"] == 1


def test_operations_dashboard_counts_come_from_the_records(owner, manager, login, db):
    pid = setup_atta(owner)                                              # Store 4 <= reorder 5: low
    other = product(owner, "Oil 1L", reorder_level=2)
    entry(owner, other, kind="count", quantity=10)
    entry(owner, other, kind="received", quantity=5, batch_number="OIL-1", expires_on=str(TODAY + timedelta(days=3)))
    request(manager, pid, 5)
    ops = manager.get("/api/dashboard/operations").json()
    assert ops["cards"] == {"low_stock": 1, "pending_transfers": 1, "near_expiry": 1, "pending_returns": 0}
    assert ops["store"]["low"] == 1 and ops["godown"] == {"products": 1, "units": 50}
    assert ops["expiry"]["store"]["expiring_7_days"] == {"batches": 1, "units": 5}
    assert ops["expiry"]["godown"]["expiring_30_days"] == {"batches": 1, "units": 20}
    # the card's list shows exactly what it counts
    near = owner.get("/api/inventory/batches", params={"status": "near", "page": 1, "page_size": 20}).json()
    assert {b["product"]["id"] for b in near["items"]} == {other}
