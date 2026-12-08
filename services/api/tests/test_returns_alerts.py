"""Return requests -> alert rules -> alerts -> actions -> notifications -> accounts.

Bill used throughout (cash): 2 x Milk Rs.62.50 (Rs.5 off, cost 50) + 1 x Rice Rs.549 (cost 480), bill discount Rs.10.
  Milk line: 125 - 5 = 120.00, share of bill discount 1.79 -> paid 118.21, GST 5.63
  Rice line: 549.00,           share 8.21                    -> paid 540.79, GST 82.49
  Returning 1 Milk refunds 118.21 / 2 = 59.11 (GST 2.82); the second Milk refunds the rest, 59.10 (GST 2.81).
"""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.services import finance
from app import models
from tests.conftest import PASSWORD


@pytest.fixture
def world(db, login):
    milk = models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5, cost_price=50)
    rice = models.Product(name="Rice 5kg", category="Grocery", price=549, gst_rate=18, cost_price=480)
    db.add_all([milk, rice])
    db.commit()
    cashier, manager, owner, acc = login("cashier"), login("manager"), login("owner"), login("accountant")
    bill = cashier.post("/api/billing/checkout", json={
        "customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash", "amount_tendered": 700,
        "bill_discount": 10, "items": [{"product_id": milk.id, "quantity": 2, "discount": 5}, {"product_id": rice.id, "quantity": 1}],
    }).json()["bill"]
    lines = cashier.get(f"/api/returns/bills/{bill['id']}").json()["lines"]
    return {"c": cashier, "m": manager, "o": owner, "acc": acc, "bill": bill,
            "milk": next(l for l in lines if l["name"] == "Milk 1L"), "rice": next(l for l in lines if l["name"] == "Rice 5kg")}


def submit(w, line="milk", qty=1, **extra):
    return w["c"].post("/api/returns", json={"bill_id": w["bill"]["id"], "bill_item_id": w[line]["bill_item_id"],
                                             "quantity": qty, "reason": "damaged", **extra})


def unread(client):
    return client.get("/api/notifications/unread-count").json()["count"]


# ------------------------------------------------------------------ submit -> rule -> alert -> notifications

def test_returnable_lines(world):
    milk = world["milk"]
    assert (milk["quantity"], milk["returned"], milk["returnable"], milk["net_paid"], milk["refund_per_unit"]) == (2, 0, 2, 118.21, 59.11)


def test_submit_creates_alert_for_manager_and_owner(world, db):
    r = submit(world, description="Leaking pack")
    assert r.status_code == 201
    rr = r.json()
    assert (rr["status"], rr["refund_amount"], rr["refund_tax"], rr["number"]) == ("pending_approval", 59.11, 2.82, f"RR-{rr['id']:06d}")
    assert rr["product"] == {"id": world["milk"]["product_id"], "name": "Milk 1L", "unit_price": 62.5, "purchased_quantity": 2,
                             "previously_returned": 0, "requested_quantity": 1}
    assert rr["bill"]["payment_method"] == "cash" and rr["customer"]["name"] == "Priya"
    assert [a["action_type"] for a in rr["actions"]] == ["submitted"]

    alert = db.query(models.Alert).one()
    assert (alert.priority, alert.status, alert.entity_id, alert.alert_type) == ("normal", "pending_action", rr["id"], "return_request")
    recipients = {u.email for u in db.query(models.User).join(models.AlertRecipient, models.AlertRecipient.user_id == models.User.id)}
    assert recipients == {"manager@test.local", "owner@test.local"}
    for who in ("m", "o"):
        assert unread(world[who]) == 1
        assert {k: v for k, v in world[who].get("/api/alerts/summary").json().items() if k != "expiry"} == {"total": 1, "unread": 1, "pending_action": 1,
                                                                    "approved": 0, "rejected": 0, "urgent_open": 0}
    assert unread(world["c"]) == 0


def test_validation(world):
    assert submit(world, qty=3).status_code == 422  # bought 2
    other_bill_item = world["rice"]["bill_item_id"]
    r = world["c"].post("/api/returns", json={"bill_id": 999, "bill_item_id": other_bill_item, "quantity": 1, "reason": "damaged"})
    assert r.status_code == 422 and "Bill not found" in r.json()["detail"]
    assert submit(world, reason="bored").status_code == 422
    assert submit(world, qty=0).status_code == 422
    # pending requests reserve quantity: 2 pending -> nothing left to request
    assert submit(world, qty=2).status_code == 201
    r = submit(world, qty=1)
    assert r.status_code == 422 and "pending 2" in r.json()["detail"]


def test_duplicate_submission_returns_the_same_request(world, db):
    key = str(uuid.uuid4())
    a = submit(world, client_request_id=key).json()
    b = submit(world, client_request_id=key).json()
    assert a["id"] == b["id"] and b["replayed"] is True
    assert db.query(models.ReturnRequest).count() == 1 and db.query(models.Alert).count() == 1


# ------------------------------------------------------------------ decisions

def test_approve_then_others_see_it_and_cannot_process_again(world, db):
    rid = submit(world).json()["id"]
    r = world["m"].post(f"/api/returns/{rid}/approve", json={"remarks": "Pack was leaking"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert r.json()["decision"]["by"] == "manager@test.local"

    again = world["o"].post(f"/api/returns/{rid}/approve", json={})
    assert again.status_code == 409 and "already approved (by manager@test.local)" in again.json()["detail"]
    assert world["o"].post(f"/api/returns/{rid}/reject", json={"text": "Not eligible"}).status_code == 409

    item = db.get(models.BillItem, world["milk"]["bill_item_id"])
    db.refresh(item)
    assert item.returned_quantity == 1
    alert = db.query(models.Alert).one()
    assert (alert.status, alert.resolution) == ("resolved", "approved")
    assert world["o"].get(f"/api/alerts/{alert.id}").json()["request_status"] == "approved"
    titles = [n["title"] for n in world["c"].get("/api/notifications").json()]
    assert any("approved" in t for t in titles)
    assert any("approved by manager@test.local" in n["title"] for n in world["o"].get("/api/notifications").json())


def test_last_unit_refunds_exactly_what_is_left(world):
    first = submit(world).json()["id"]
    world["m"].post(f"/api/returns/{first}/approve", json={})
    second = submit(world).json()
    assert (second["refund_amount"], second["refund_tax"]) == (59.10, 2.81)
    assert second["product"]["previously_returned"] == 1
    world["o"].post(f"/api/returns/{second['id']}/approve", json={})
    assert submit(world).status_code == 422  # fully returned


def test_reject_changes_nothing(world, db):
    rid = submit(world).json()["id"]
    assert world["m"].post(f"/api/returns/{rid}/reject", json={"text": ""}).status_code == 422  # reason required
    r = world["m"].post(f"/api/returns/{rid}/reject", json={"text": "Opened and used"})
    assert r.json()["status"] == "rejected" and r.json()["decision"]["remarks"] == "Opened and used"
    assert db.get(models.BillItem, world["milk"]["bill_item_id"]).returned_quantity == 0
    assert world["c"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 409
    assert world["c"].get("/api/accounts/pnl").status_code == 403  # (cashier has no accounts page)
    assert world["acc"].get("/api/accounts/pnl").json()["totals"]["refunds"] == 0.0


def test_more_information_round_trip(world, db):
    rid = submit(world).json()["id"]
    world["o"].post(f"/api/alerts/{db.query(models.Alert).one().id}/read")
    r = world["m"].post(f"/api/returns/{rid}/request-info", json={"text": "Photo of the damage please"})
    assert r.json()["status"] == "awaiting_information"
    assert world["m"].post(f"/api/returns/{rid}/request-info", json={"text": "again"}).status_code == 409
    assert db.query(models.Alert).one().status == "awaiting_information"
    assert world["c"].get(f"/api/returns/{rid}").json()["can"]["respond"] is True

    r = world["c"].post(f"/api/returns/{rid}/respond", json={"text": "Photo shared on WhatsApp; seal broken"})
    assert r.json()["status"] == "pending_approval"
    db.expire_all()
    assert db.query(models.Alert).one().status == "pending_action"
    assert world["o"].get("/api/alerts/summary").json()["unread"] == 1  # surfaced again for the owner
    assert world["c"].post(f"/api/returns/{rid}/respond", json={"text": "more"}).status_code == 409
    r = world["o"].post(f"/api/returns/{rid}/approve", json={})
    assert [a["action_type"] for a in r.json()["actions"]] == ["submitted", "info_requested", "info_provided", "approved"]


def test_concurrent_approvals_process_once(app, world, db):
    rid = submit(world).json()["id"]

    def go(email):
        with TestClient(app) as c:
            c.post("/api/login", json={"email": email, "password": PASSWORD})
            return c.post(f"/api/returns/{rid}/approve", json={}).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(go, ["manager@test.local", "owner@test.local"]))
    assert codes == [200, 409]
    db.expire_all()
    assert db.get(models.BillItem, world["milk"]["bill_item_id"]).returned_quantity == 1
    assert db.query(models.AlertAction).filter_by(action_type="approved").count() == 1


def test_permissions(world, make_user):
    rid = submit(world).json()["id"]
    c = world["c"]
    assert c.post(f"/api/returns/{rid}/approve", json={}).status_code == 403
    assert c.get("/api/alerts").status_code == 403
    assert world["acc"].post(f"/api/returns/{rid}/approve", json={}).status_code == 403
    assert world["acc"].get(f"/api/returns/{rid}").status_code == 404

    make_user("cashier2@test.local", "Cashier", ["billing", "returns"])
    c2 = TestClient(c.app)
    c2.post("/api/login", json={"email": "cashier2@test.local", "password": PASSWORD})
    assert c2.get(f"/api/returns/{rid}").status_code == 404  # not their request
    assert c2.get("/api/returns").json() == []
    assert len(c.get("/api/returns").json()) == 1
    assert len(world["m"].get("/api/returns").json()) == 1


def test_no_self_approval(world, make_user):
    make_user("boss@test.local", "Owner", ["billing", "returns", "alerts"])
    boss = TestClient(world["c"].app)
    boss.post("/api/login", json={"email": "boss@test.local", "password": PASSWORD})
    rid = boss.post("/api/returns", json={"bill_id": world["bill"]["id"], "bill_item_id": world["milk"]["bill_item_id"],
                                          "quantity": 1, "reason": "damaged"}).json()["id"]
    r = boss.post(f"/api/returns/{rid}/approve", json={})
    assert r.status_code == 403 and "own return request" in r.json()["detail"]


def test_action_history_is_append_only(world, db):
    submit(world)
    with pytest.raises(Exception, match="append-only"):
        db.execute(text("UPDATE alert_actions SET remarks = 'changed'"))
    db.rollback()
    with pytest.raises(Exception, match="append-only"):
        db.execute(text("DELETE FROM alert_actions"))
    db.rollback()
    history = world["m"].get("/api/returns/actions").json()
    assert [h["action_type"] for h in history] == ["submitted"]


# ------------------------------------------------------------------ refund -> accounts

def test_refund_paid_flows_into_accounts(world):
    acc = world["acc"]
    before = acc.get("/api/accounts/pnl").json()["totals"]
    assert (before["gross_sales"], before["gst_collected"], before["cogs"]) == (659.0, 88.12, 580.0)
    rid = submit(world).json()["id"]
    world["m"].post(f"/api/returns/{rid}/approve", json={})
    assert acc.get("/api/accounts/pnl").json()["totals"]["refunds"] == 0.0  # approved but not yet paid

    r = world["c"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"})
    assert r.status_code == 200 and r.json()["status"] == "completed" and r.json()["refund"]["method"] == "cash"
    assert world["c"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 409

    t = acc.get("/api/accounts/pnl").json()["totals"]
    assert (t["refunds"], t["refund_count"], t["cash_refunds"]) == (59.11, 1, 59.11)
    assert t["gst_collected"] == 85.30            # 88.12 - 2.82
    assert t["net_revenue"] == 514.59             # 659 - 59.11 - 85.30
    assert t["cogs"] == 530.0                     # 580 - 50 (resellable milk back in stock)
    cash = acc.get("/api/accounts/cash").json()["figures"]
    assert (cash["cash_sales"], cash["cash_refunds"]) == (659.0, 59.11)
    assert acc.get("/api/accounts/sales").json()["summary"]["refunds"] == 59.11


def test_damaged_return_keeps_its_cost_as_a_loss(world):
    rid = submit(world, item_condition="damaged").json()["id"]
    world["o"].post(f"/api/returns/{rid}/approve", json={})
    world["o"].post(f"/api/returns/{rid}/complete", json={"refund_method": "upi", "refund_reference": "UPI-9"})
    t = world["acc"].get("/api/accounts/pnl").json()["totals"]
    assert (t["cogs"], t["cash_refunds"], t["refunds"]) == (580.0, 0.0, 59.11)


# ------------------------------------------------------------------ rules

def test_rules_drive_priority_and_can_be_disabled(world, db):
    o = world["o"]
    rules = o.get("/api/alert-rules").json()
    default = rules[0]
    assert (default["name"], default["is_system"], default["priority"]) == ("Cashier Product Return Request", True, "normal")
    hv = o.post("/api/alert-rules", json={"name": "High-value return", "trigger_event": "return_request.created",
                                          "priority": "urgent", "recipient_roles": ["Owner"], "conditions": {"min_refund_amount": 500}})
    assert hv.status_code == 201
    submit(world, line="rice")   # refund 540.79 -> both rules match -> one urgent alert
    submit(world)                # refund 59.11 -> only the default rule
    alerts = {a.title.split(":")[1].strip(): a for a in db.query(models.Alert).all()}
    assert db.query(models.Alert).count() == 2
    assert alerts["1 × Rice 5kg"].priority == "urgent" and alerts["1 × Milk 1L"].priority == "normal"
    assert o.get("/api/alerts/summary").json()["urgent_open"] == 1

    # turning every rule off: requests still saved, no alert
    for r in o.get("/api/alert-rules").json():
        body = {k: r[k] for k in ("name", "description", "trigger_event", "priority", "recipient_roles", "conditions")}
        assert o.put(f"/api/alert-rules/{r['id']}", json={**body, "is_active": False}).status_code == 200
    db.expire_all()
    w2 = world["c"].post("/api/returns", json={"bill_id": world["bill"]["id"], "bill_item_id": world["milk"]["bill_item_id"],
                                               "quantity": 1, "reason": "other"})
    assert w2.status_code == 201 and w2.json()["alert"] is None
    assert db.query(models.Alert).count() == 2


def test_rule_management_permissions_and_validation(world):
    o, m = world["o"], world["m"]
    base = {"name": "Big refunds", "trigger_event": "return_request.created", "priority": "high", "recipient_roles": ["Owner"]}
    assert m.post("/api/alert-rules", json=base).status_code == 403
    assert len(m.get("/api/alert-rules").json()) == 1  # manager may view
    assert o.post("/api/alert-rules", json={**base, "trigger_event": "low_stock"}).status_code == 422
    assert o.post("/api/alert-rules", json={**base, "conditions": {"colour": "red"}}).status_code == 422
    assert o.post("/api/alert-rules", json={**base, "conditions": {"reasons": ["bored"]}}).status_code == 422
    assert o.post("/api/alert-rules", json={**base, "recipient_roles": []}).status_code == 422
    system_id = o.get("/api/alert-rules").json()[0]["id"]
    assert o.delete(f"/api/alert-rules/{system_id}").status_code == 409
    new = o.post("/api/alert-rules", json=base).json()
    assert o.delete(f"/api/alert-rules/{new['id']}").status_code == 200


# ------------------------------------------------------------------ alerts list, read state, notifications

def test_read_state_is_per_user_and_separate_from_status(world, db):
    submit(world)
    alert_id = db.query(models.Alert).one().id
    assert world["m"].post(f"/api/alerts/{alert_id}/read").status_code == 200
    assert world["m"].get("/api/alerts/summary").json()["unread"] == 0
    assert unread(world["m"]) == 0  # reading the alert also clears its notification
    assert world["o"].get("/api/alerts/summary").json()["unread"] == 1
    assert world["m"].get(f"/api/alerts/{alert_id}").json()["status"] == "pending_action"  # still needs action


def test_alert_filters(world):
    submit(world)
    m = world["m"]
    bill_no = world["bill"]["bill_number"]
    assert len(m.get("/api/alerts", params={"search": bill_no}).json()) == 1
    assert len(m.get("/api/alerts", params={"priority": "urgent"}).json()) == 0
    assert len(m.get("/api/alerts", params={"status": "pending_action", "alert_type": "return_request"}).json()) == 1
    assert len(m.get("/api/alerts", params={"unread": True}).json()) == 1
    today = finance.today_ist().isoformat()
    assert len(m.get("/api/alerts", params={"date_from": today, "date_to": today}).json()) == 1
    row = m.get("/api/alerts").json()[0]
    assert (row["cashier"], row["bill_number"], row["request_status"]) == ("cashier@test.local", bill_no, "pending_approval")


def test_notifications_api(world, db):
    submit(world)
    m = world["m"]
    notes = m.get("/api/notifications").json()
    assert len(notes) == 1 and notes[0]["link"].startswith("/alerts/")
    nid = notes[0]["id"]
    assert world["o"].post(f"/api/notifications/{nid}/read").status_code == 404  # not theirs
    assert m.post(f"/api/notifications/{nid}/read").json()["read"] is True
    assert unread(m) == 0 and unread(world["o"]) == 1
    assert world["o"].post("/api/notifications/read-all").json()["marked"] == 1


# ------------------------------------------------------------------ notification links (per-recipient destinations)

def api_for(link):
    """The API call the page at `link` makes first (what returned 403 when a link pointed at the wrong page)."""
    kind, rid = link.strip("/").split("/")
    return {"alerts": f"/api/alerts/{rid}", "returns": f"/api/returns/{rid}"}[kind]


def test_refund_paid_by_manager_links_the_cashier_to_their_request(world):
    """Regression: the manager records the refund; the cashier's 'Refund paid' notification used to link to
    /alerts/{id}, a page cashiers do not have, so clicking it ended in 403 Forbidden."""
    rid = submit(world).json()["id"]
    world["m"].post(f"/api/returns/{rid}/approve", json={})
    assert world["m"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200

    paid = next(n for n in world["c"].get("/api/notifications").json() if n["title"].startswith("Refund paid"))
    assert paid["link"] == f"/returns/{rid}"
    detail = world["c"].get(api_for(paid["link"]))
    assert detail.status_code == 200
    d = detail.json()
    assert (d["status"], d["refund"]["method"], d["refund"]["by"], d["refund_amount"]) == ("completed", "cash", "manager@test.local", 59.11)
    assert d["bill"]["number"] == world["bill"]["bill_number"] and d["actions"][-1]["action_type"] == "resolved"
    assert world["c"].post(f"/api/notifications/{paid['id']}/read").json()["link"] == f"/returns/{rid}"

    owner_paid = next(n for n in world["o"].get("/api/notifications").json() if n["title"].startswith("Refund paid"))
    assert owner_paid["link"].startswith("/alerts/") and world["o"].get(api_for(owner_paid["link"])).status_code == 200
    # the fix did not open anything up
    assert world["c"].get(owner_paid["link"].replace("/alerts/", "/api/alerts/")).status_code == 403


def test_every_notification_link_opens_for_its_recipient(world):
    """Walk the whole workflow, then follow every notification each role received: none may be forbidden."""
    a = submit(world).json()["id"]
    world["m"].post(f"/api/returns/{a}/request-info", json={"text": "Photo of the pack?"})
    world["c"].post(f"/api/returns/{a}/respond", json={"text": "Seal broken, photo taken"})
    world["o"].post(f"/api/returns/{a}/approve", json={})
    world["o"].post(f"/api/returns/{a}/complete", json={"refund_method": "upi", "refund_reference": "UPI-9"})
    b = submit(world, line="rice").json()["id"]
    world["m"].post(f"/api/returns/{b}/reject", json={"text": "Opened and used"})
    world["c"].post(f"/api/returns/{a}/complete", json={"refund_method": "cash"})  # already paid: 409, no notification

    seen = 0
    for who in ("c", "m", "o"):
        for n in world[who].get("/api/notifications").json():
            assert n["link"], n
            assert world[who].get(api_for(n["link"])).status_code == 200, (who, n)
            seen += 1
    assert seen >= 10


def test_stored_links_are_rechecked_when_listed(world, db):
    """Rows written before per-user links (like the one in the bug report) are corrected when read."""
    rid = submit(world).json()["id"]
    alert = db.query(models.Alert).one()
    cashier = db.query(models.User).filter_by(email="cashier@test.local").one()
    db.add(models.Notification(user_id=cashier.id, kind="return_update", title="Refund paid for RR-000001",
                               link=f"/alerts/{alert.id}", alert_id=alert.id, return_request_id=rid))
    db.commit()
    assert [n["link"] for n in world["c"].get("/api/notifications").json()] == [f"/returns/{rid}"]


def test_return_alerts_go_only_to_people_who_can_approve(world, db):
    """The return-approval alert reaches active Owners / Store Managers with the Alerts page, never the Accountant
    or a Cashier: a rule cannot be set up to send it to them, and nobody else is notified."""
    r = world["o"].post("/api/alert-rules", json={"name": "Tell accounts", "trigger_event": "return_request.created",
                                                  "recipient_roles": ["Accountant"], "priority": "low"})
    assert r.status_code == 422 and "Accountant cannot receive this alert" in r.json()["detail"]
    r = world["o"].post("/api/alert-rules", json={"name": "Tell everyone", "trigger_event": "return_request.created",
                                                  "recipient_roles": ["Owner", "Cashier"], "priority": "low"})
    assert r.status_code == 422
    rid = submit(world).json()["id"]
    assert world["acc"].get("/api/notifications").json() == []
    assert world["acc"].get(f"/api/returns/{rid}").status_code == 404
    owner_note = world["o"].get("/api/notifications").json()[0]
    assert (owner_note["module"], owner_note["reference"], owner_note["status_label"]) == ("Returns", f"RR-{rid:06d}", "Pending Approval")
    assert owner_note["link"] == f"/alerts/{owner_note['alert_id']}" and "Status: Pending Approval" in owner_note["body"]
