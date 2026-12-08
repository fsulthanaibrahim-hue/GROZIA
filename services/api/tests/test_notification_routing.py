"""Who is told about what (in-app notifications), with real users for all four roles:

  return submitted          -> active Owner / Store Manager with the Alerts page (never the Accountant or a Cashier)
  return approved/rejected  -> the cashier who asked (+ the other approvers)
  return cancelled          -> the Owner / Store Manager who had the request
  refund paid               -> the cashier and the approvers
  low stock                 -> Owner / Store Manager with Products (not the cashier who sold it, not the Accountant)
  transfer awaiting approval-> the Owner; approved / rejected -> the Manager who asked
  purchase invoice, payment -> Owner and Accountant with Accounts (not the one who recorded it)
  complaint logged          -> Owner / Store Manager with Complaints
plus: deactivated users are never notified, nobody reads another user's notification, unread counts and mark-as-read,
and a repeated action adds no duplicate."""
from datetime import timedelta

import pytest

from app import models
from app.services import finance
from tests.test_returns_alerts import submit, world  # noqa: F401  (fixture)

TODAY = finance.today_ist()


def inbox(client):
    return [(n["kind"], n["title"]) for n in client.get("/api/notifications").json()]


def kinds(client):
    return sorted(k for k, _ in inbox(client))


def uid(db, email):
    return db.query(models.User.id).filter(models.User.email == email).scalar()


def test_return_lifecycle_reaches_the_right_people(world, db):
    c, m, o, acc = world["c"], world["m"], world["o"], world["acc"]
    a = submit(world).json()["id"]
    assert kinds(o) == ["alert"] and kinds(m) == ["alert"] and kinds(acc) == [] and kinds(c) == []
    note = o.get("/api/notifications").json()[0]
    assert "Priya" in note["body"] and "Pending Approval" in note["body"] and note["status_label"] == "Pending Approval"
    # approve: the cashier hears, the other approver is updated; the Accountant hears nothing
    assert m.post(f"/api/returns/{a}/approve", json={}).status_code == 200
    assert ("return_update", f"Return RR-{a:06d} approved") in inbox(c)
    assert any(k == "alert_update" for k, _ in inbox(o)) and kinds(acc) == []
    assert o.get("/api/notifications").json()[-1]["status_label"] == "Approved"   # the old request note shows it moved on
    # a repeated approval is refused and adds nothing
    before = db.query(models.Notification).count()
    assert o.post(f"/api/returns/{a}/approve", json={}).status_code == 409
    assert db.query(models.Notification).count() == before
    # refund paid: the cashier and the approvers
    assert c.post(f"/api/returns/{a}/complete", json={"refund_method": "cash"}).status_code == 200
    assert any("Refund paid" in t for _, t in inbox(o)) and any("Refund paid" in t for _, t in inbox(m))
    assert kinds(acc) == []
    # reject: the cashier gets the reason
    b = submit(world, line="rice").json()["id"]
    assert o.post(f"/api/returns/{b}/reject", json={"text": "Seal intact, item used"}).status_code == 200
    rej = [n for n in c.get("/api/notifications").json() if n["return_request_id"] == b]
    assert rej and "rejected" in rej[0]["title"] and rej[0]["status_label"] == "Rejected"


def test_cancel_tells_the_approvers_and_inactive_or_pageless_users_get_nothing(world, db, make_user, login):
    c, m, o = world["c"], world["m"], world["o"]
    # a second manager who is deactivated, and a third without the Alerts page: neither can act, so neither is told
    gone = make_user("old.manager@test.local", "Store Manager", ["billing", "alerts"])
    gone.is_active, gone.deactivated_at = False, models.utcnow()
    make_user("floor.manager@test.local", "Store Manager", ["billing", "products"])
    db.commit()
    rid = submit(world).json()["id"]
    alert_to = {u for (u,) in db.query(models.AlertRecipient.user_id)}
    assert alert_to == {uid(db, "owner@test.local"), uid(db, "manager@test.local")}
    assert c.post(f"/api/returns/{rid}/cancel", json={"reason": "Customer kept the item"}).status_code == 200
    for client in (o, m):
        assert any(t == f"Return RR-{rid:06d} cancelled" for _, t in inbox(client))
    told = {n.user_id for n in db.query(models.Notification)}
    assert uid(db, "old.manager@test.local") not in told and uid(db, "floor.manager@test.local") not in told


def test_low_stock_goes_to_owner_and_manager_only(world, db):
    c, m, o, acc = world["c"], world["m"], world["o"], world["acc"]
    pid = o.post("/api/products", json={"name": "Salt 1kg", "category": "Grocery", "price": 20, "reorder_level": 3}).json()["id"]
    o.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 4})
    r = c.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                              "amount_tendered": 100, "items": [{"product_id": pid, "quantity": 2}]})
    assert r.status_code == 200, r.text
    assert ("low_stock", "Low stock: Salt 1kg") in inbox(o) and ("low_stock", "Low stock: Salt 1kg") in inbox(m)
    assert not any(k == "low_stock" for k, _ in inbox(c)) and kinds(acc) == []


def test_transfers_owner_approves_and_the_requesting_manager_hears(world, db):
    m, o, acc, c = world["m"], world["o"], world["acc"], world["c"]
    pid = o.post("/api/products", json={"name": "Sugar 1kg", "category": "Grocery", "price": 50}).json()["id"]
    o.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0})
    o.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "quantity": 50, "location": "godown", "unit_cost": "40",
                                                       "batch_number": "G-1", "expires_on": str(TODAY + timedelta(days=60))})
    r = m.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "reason": "Shelf needs it",
                                       "items": [{"product_id": pid, "quantity": 10}]})
    assert r.status_code in (200, 201), r.text
    tid = r.json()["id"]
    assert any("needs your approval" in t for k, t in inbox(o) if k == "stock_transfer")
    assert not any(k == "stock_transfer" for k, _ in inbox(m) + inbox(acc) + inbox(c))
    assert o.post(f"/api/transfers/{tid}/approve", json={}).status_code == 200
    assert any("approved" in t for k, t in inbox(m) if k == "stock_transfer")
    assert not any(k == "stock_transfer" for k, _ in inbox(acc) + inbox(c))


def test_purchases_and_payments_go_to_the_books_not_the_shop_floor(world, db):
    m, o, acc, c = world["m"], world["o"], world["acc"], world["c"]
    v = acc.post("/api/vendors", json={"company_name": "Grain Traders"}).json()
    pid = o.post("/api/products", json={"name": "Rice 10kg", "category": "Grocery", "price": 900}).json()["id"]
    o.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0, "location": "godown"})
    bid = o.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "quantity": 10, "unit_cost": "700",
                                                              "vendor_id": v["id"], "location": "godown"}).json()["batch"]["id"]
    inv = acc.post(f"/api/vendors/{v['id']}/invoices", json={"invoice_number": "GT-9", "invoice_date": str(TODAY),
                                                             "lines": [{"batch_id": bid, "quantity": 10, "unit_cost": "700", "gst_rate": "5"}]})
    assert inv.status_code == 201, inv.text
    assert any(k == "purchase_update" and "GT-9" in t for k, t in inbox(o))
    assert not any(k == "purchase_update" for k, _ in inbox(acc) + inbox(m) + inbox(c))   # not the recorder, not the floor
    r = o.post(f"/api/vendors/{v['id']}/payments", json={"payment_date": str(TODAY), "amount": "1000", "method": "bank",
                                                        "allocations": [{"invoice_id": inv.json()["id"], "amount": "1000"}]})
    assert r.status_code in (200, 201), r.text
    assert any(k == "purchase_update" and "payment" in t.lower() for k, t in inbox(acc))
    assert not any(k == "purchase_update" for k, _ in inbox(m) + inbox(c))
    note = acc.get("/api/notifications").json()[0]
    assert note["module"] == "Purchases" and note["link"] == f"/vendors/{v['id']}"


def test_complaints_go_to_owner_and_manager(world, db):
    m, o, acc, c = world["m"], world["o"], world["acc"], world["c"]
    r = m.post("/api/complaints", json={"customer_name": "Anil", "description": "Bread was stale", "category": "quality"})
    assert r.status_code == 200, r.text
    assert ("complaint", "New complaint from Anil") in inbox(o)
    assert kinds(m) == [] and kinds(acc) == [] and kinds(c) == []


def test_privacy_unread_counts_and_mark_read(world, db):
    c, m, o, acc = world["c"], world["m"], world["o"], world["acc"]
    submit(world)
    submit(world, line="rice")
    assert o.get("/api/notifications/unread-count").json()["count"] == 2
    mine = o.get("/api/notifications").json()
    # nobody can read or mark another user's notification by changing the id
    for other in (m, acc, c):
        assert other.post(f"/api/notifications/{mine[0]['id']}/read").status_code == 404
    assert o.get("/api/notifications/unread-count").json()["count"] == 2
    assert o.post(f"/api/notifications/{mine[0]['id']}/read").json()["read"] is True
    assert o.get("/api/notifications/unread-count").json()["count"] == 1
    assert o.post("/api/notifications/read-all").json()["marked"] == 1
    assert o.get("/api/notifications/unread-count").json()["count"] == 0
    assert m.get("/api/notifications/unread-count").json()["count"] == 2           # the Manager's own are untouched
    assert acc.get("/api/notifications/unread-count").json()["count"] == 0
