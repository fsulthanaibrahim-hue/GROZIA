"""Customer emails through the whole return workflow, sent over real SMTP to a local test server (tests/smtp_server.py):
submitted -> approved / rejected -> refund completed; invalid addresses; no address; server down; wrong login; refused
recipient; retry; no duplicates on repeats; the return, stock and accounts are never undone by a mail failure."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import models
from tests.smtp_server import SmtpServer

CUSTOMER = "priya.k@example.com"


@pytest.fixture
def smtp(monkeypatch):
    with SmtpServer(username="grozia@example.com", password="app-pass-123") as s:
        for k, v in {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(s.port), "SMTP_USERNAME": "grozia@example.com",
                     "SMTP_PASSWORD": "app-pass-123", "SMTP_FROM_EMAIL": "grozia@example.com", "SMTP_FROM_NAME": "GROZIA Supermarket",
                     "SMTP_USE_TLS": "false", "SMTP_USE_SSL": "false", "SMTP_TIMEOUT": "5"}.items():
            monkeypatch.setenv(k, v)
        yield s


@pytest.fixture
def world(db, login):
    milk = models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5, cost_price=50, stock_quantity=10)
    rice = models.Product(name="Rice 5kg", category="Grocery", price=549, gst_rate=18, cost_price=480, stock_quantity=10)
    db.add_all([milk, rice])
    db.commit()
    cashier, manager, owner, acc = login("cashier"), login("manager"), login("owner"), login("accountant")
    bill = cashier.post("/api/billing/checkout", json={
        "customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash", "amount_tendered": 700,
        "items": [{"product_id": milk.id, "quantity": 2}, {"product_id": rice.id, "quantity": 1}],
    }).json()["bill"]
    lines = cashier.get(f"/api/returns/bills/{bill['id']}").json()["lines"]
    return {"c": cashier, "m": manager, "o": owner, "acc": acc, "bill": bill, "milk_id": milk.id,
            "milk": next(x for x in lines if x["name"] == "Milk 1L"), "rice": next(x for x in lines if x["name"] == "Rice 5kg")}


def submit(w, line="milk", qty=1, **extra):
    body = {"bill_id": w["bill"]["id"], "bill_item_id": w[line]["bill_item_id"], "quantity": qty, "reason": "damaged",
            "refund_method": "upi", **extra}
    return w["c"].post("/api/returns", json=body)


def html_of(msg) -> str:
    return msg.get_body(preferencelist=("html",)).get_content()


def text_of(msg) -> str:
    return msg.get_body(preferencelist=("plain",)).get_content()


def emails(client, rid):
    return {e["kind"]: e for e in client.get(f"/api/returns/{rid}").json()["emails"]}


def counts(db):
    db.expire_all()
    return (db.query(models.ReturnRequest).count(), db.query(models.StockMovement).count(), db.query(models.JournalEntry).count(),
            db.query(models.Customer).count())


# ------------------------------------------------------------------ the full happy path

def test_submitted_approved_refund_completed(world, smtp, db):
    r = submit(world, customer_email=" Priya.K@Example.com ", description="Pack was leaking")
    assert r.status_code == 201, r.text
    rr = r.json()
    rid, ref, bill_no = rr["id"], rr["number"], world["bill"]["number"] if "number" in world["bill"] else f"GZ-{world['bill']['id']:06d}"
    # saved with the return and on the customer's own record (same customer, not a new one)
    assert rr["customer_email"] == CUSTOMER
    assert db.query(models.Customer).one().email == CUSTOMER

    # 1. submitted
    assert len(smtp.messages) == 1
    m = smtp.messages[0]
    assert m["Subject"] == f"GROZIA – Your Return Request Has Been Submitted (Return #{ref})"
    assert m["To"] == CUSTOMER and "GROZIA Supermarket" in m["From"] and smtp.envelopes[0][1] == [CUSTOMER]
    assert smtp.logins == ["grozia@example.com"]
    h = html_of(m)
    for s in ("Dear Priya,", ref, bill_no, "1 × Milk 1L", "Damaged", "Pending approval", "Pack was leaking", "not approved yet"):
        assert s in h, s
    assert "Pending approval" in text_of(m)
    e = emails(world["c"], rid)["submitted"]
    assert (e["status"], e["recipient"], e["attempts"], e["retry_count"], e["error"]) == ("sent", CUSTOMER, 1, 0, None)
    assert e["sent_at"]
    # refreshing / opening the return as Manager or Owner sends nothing
    for who in ("c", "m", "o", "c"):
        assert world[who].get(f"/api/returns/{rid}").status_code == 200
    assert len(smtp.messages) == 1

    # 2. approved (only after the approval is saved; the figures are the stored ones)
    a = world["m"].post(f"/api/returns/{rid}/approve", json={"remarks": "Checked the pack"})
    assert a.status_code == 200, a.text
    assert len(smtp.messages) == 2
    m = smtp.messages[1]
    assert m["Subject"] == f"GROZIA – Your Return Request Has Been Approved (Return #{ref})"
    h = html_of(m)
    for s in (ref, bill_no, "1 × Milk 1L", "Approved on", f"₹{a.json()['refund_amount']:,.2f}", "UPI", "Refund status", "Pending",
              "Checked the pack", "We will send another email when the refund is completed"):
        assert s in h, s
    assert "Completed" not in h  # never claims the refund is done when it is only approved
    # approving again: refused, and no second email
    assert world["o"].post(f"/api/returns/{rid}/approve", json={}).status_code == 409
    assert len(smtp.messages) == 2

    # 3. refund completed (only when it is actually paid)
    before = counts(db)
    c = world["c"].post(f"/api/returns/{rid}/complete", json={"refund_method": "upi", "refund_reference": "UPI-778812"})
    assert c.status_code == 200, c.text
    assert len(smtp.messages) == 3
    m = smtp.messages[2]
    assert m["Subject"] == f"GROZIA – Your Refund Has Been Completed (Return #{ref})"
    h = html_of(m)
    for s in (ref, f"₹{c.json()['refund_amount']:,.2f}", "UPI", "UPI-778812", "Completed on"):
        assert s in h, s
    paid = counts(db)
    # the refund moved stock back (one movement) and posted to the ledger, exactly as before emails existed
    assert paid[0] == before[0] and paid[1] == before[1] + 1 and paid[2] > before[2] and paid[3] == before[3]
    # a repeated refund call: refused; no second refund, stock movement, journal entry or email
    assert world["c"].post(f"/api/returns/{rid}/complete", json={"refund_method": "upi"}).status_code == 409
    assert counts(db) == paid
    assert len(smtp.messages) == 3
    hist = world["o"].get(f"/api/returns/{rid}").json()["emails"]
    assert [(x["kind"], x["status"]) for x in hist] == [("submitted", "sent"), ("approved", "sent"), ("refund_completed", "sent")]
    assert db.query(models.ReturnEmail).count() == 3


def test_rejected_sends_only_the_rejection(world, smtp):
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    r = world["o"].post(f"/api/returns/{rid}/reject", json={"text": "Seal is intact and the item was used"})
    assert r.status_code == 200, r.text
    assert [m["Subject"].split(" – ")[1].split(" (")[0] for m in smtp.messages] == ["Your Return Request Has Been Submitted",
                                                                                  "Update on Your Return Request"]
    h = html_of(smtp.messages[1])
    for s in ("Milk 1L", "Decision date", "Seal is intact and the item was used", "unable to approve"):
        assert s in h, s
    assert "approved by the store" not in h
    # neither an approval nor a refund can follow a rejection
    assert world["m"].post(f"/api/returns/{rid}/approve", json={}).status_code == 409
    assert world["c"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 409
    assert len(smtp.messages) == 2
    assert set(emails(world["o"], rid)) == {"submitted", "rejected"}


def test_batch_and_duplicate_submission_send_once_per_request(world, smtp):
    key1, key2 = str(uuid.uuid4()), str(uuid.uuid4())
    body = {"bill_id": world["bill"]["id"], "reason": "quality", "customer_email": CUSTOMER,
            "lines": [{"bill_item_id": world["milk"]["bill_item_id"], "quantity": 1, "client_request_id": key1},
                      {"bill_item_id": world["rice"]["bill_item_id"], "quantity": 1, "client_request_id": key2}]}
    first = world["c"].post("/api/returns/batch", json=body)
    assert first.status_code == 201 and len(first.json()["requests"]) == 2
    again = world["c"].post("/api/returns/batch", json=body)       # the same submission sent twice (double click, retry)
    assert again.json()["replayed"] is True
    assert len(smtp.messages) == 2
    assert sorted(m["Subject"].split("#")[1].rstrip(")") for m in smtp.messages) == sorted(x["number"] for x in first.json()["requests"])


def test_two_approvers_at_once_send_one_email(world, smtp):
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(lambda who: world[who].post(f"/api/returns/{rid}/approve", json={}).status_code, ("m", "o")))
    assert codes == [200, 409]
    assert [m["Subject"].count("Approved") for m in smtp.messages] == [0, 1]


# ------------------------------------------------------------------ addresses

def test_invalid_email_is_refused(world, smtp, db):
    for bad in ("priya", "priya@", "pri ya@example.com", "@example.com", "priya@example"):
        r = submit(world, customer_email=bad)
        assert r.status_code == 422, (bad, r.text)
    assert db.query(models.ReturnRequest).count() == 0 and smtp.messages == []


def test_no_address_is_recorded_then_added_and_retried(world, smtp, db):
    rid = submit(world).json()["id"]                              # the bill's customer has no email
    e = emails(world["c"], rid)["submitted"]
    assert (e["status"], e["recipient"], e["can_retry"]) == ("skipped", None, True)
    assert "no email address" in e["error"]
    assert smtp.messages == []
    # nothing can be retried without an address
    assert world["c"].post(f"/api/returns/{rid}/emails/{e['id']}/retry", json={}).status_code == 422
    assert world["c"].post(f"/api/returns/{rid}/emails/{e['id']}/retry", json={"email": "not-an-email"}).status_code == 422
    r = world["c"].post(f"/api/returns/{rid}/emails/{e['id']}/retry", json={"email": CUSTOMER})
    assert r.status_code == 200, r.text
    e = {x["kind"]: x for x in r.json()["emails"]}["submitted"]
    assert (e["status"], e["recipient"], e["retry_count"]) == ("sent", CUSTOMER, 1)
    assert len(smtp.messages) == 1 and smtp.messages[0]["To"] == CUSTOMER
    assert db.query(models.Customer).one().email == CUSTOMER and db.query(models.Customer).count() == 1
    # the next email of this return goes to the new address automatically
    world["m"].post(f"/api/returns/{rid}/approve", json={})
    assert smtp.messages[1]["To"] == CUSTOMER
    # a sent email is never sent again
    assert world["c"].post(f"/api/returns/{rid}/emails/{e['id']}/retry", json={}).status_code == 409
    assert len(smtp.messages) == 2


def test_existing_customer_email_is_used_and_updated_in_place(world, smtp, db):
    c = db.query(models.Customer).one()
    c.email = "old.address@example.com"
    db.commit()
    assert world["c"].get(f"/api/returns/bills/{world['bill']['id']}").json()["bill"]["customer"]["email"] == "old.address@example.com"
    submit(world)                                                  # no address on the form: the saved one is used
    assert smtp.messages[-1]["To"] == "old.address@example.com"
    submit(world, line="rice", customer_email=CUSTOMER)            # a new one replaces it, on the same record
    assert smtp.messages[-1]["To"] == CUSTOMER
    db.expire_all()
    assert db.query(models.Customer).count() == 1 and db.query(models.Customer).one().email == CUSTOMER
    assert db.query(models.AuditLog).filter(models.AuditLog.action == "UPDATE_CUSTOMER",
                                            models.AuditLog.details.contains("old.address@example.com -> " + CUSTOMER)).count() == 1


# ------------------------------------------------------------------ failures never undo the return; retry works

def test_server_down_keeps_the_return_and_retry_sends_it(world, smtp, monkeypatch, db):
    monkeypatch.setenv("SMTP_PORT", "1")   # nothing listens there: connection refused
    db.expire_all()
    stock_before = db.get(models.Product, world["milk_id"]).stock_quantity
    r = submit(world, customer_email=CUSTOMER)
    assert r.status_code == 201
    rid = r.json()["id"]
    e = emails(world["c"], rid)["submitted"]
    assert e["status"] == "failed" and "Could not connect to the mail server 127.0.0.1:1" in e["error"] and e["can_retry"]
    assert e["sent_at"] is None and smtp.messages == []
    # the return is saved and nothing else moved
    db.expire_all()
    assert db.query(models.ReturnRequest).one().status == "pending_approval"
    assert db.get(models.Product, world["milk_id"]).stock_quantity == stock_before
    # an approval while mail is down still succeeds
    assert world["m"].post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert emails(world["c"], rid)["approved"]["status"] == "failed"
    db.expire_all()
    assert db.query(models.ReturnRequest).one().status == "approved"
    # the server is back: retry each
    monkeypatch.setenv("SMTP_PORT", str(smtp.port))
    for kind in ("submitted", "approved"):
        e = emails(world["c"], rid)[kind]
        out = world["m"].post(f"/api/returns/{rid}/emails/{e['id']}/retry", json={})
        assert out.status_code == 200, out.text
        got = {x["kind"]: x for x in out.json()["emails"]}[kind]
        assert (got["status"], got["attempts"], got["retry_count"], got["error"]) == ("sent", 2, 1, None)
    assert [m["Subject"].split(" Has Been ")[1].split(" (")[0] for m in smtp.messages] == ["Submitted", "Approved"]


def test_wrong_login_and_refused_recipient_are_reported(world, smtp, monkeypatch):
    monkeypatch.setenv("SMTP_PASSWORD", "wrong")
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    e = emails(world["c"], rid)["submitted"]
    assert e["status"] == "failed" and "rejected the SMTP login" in e["error"] and "535" in e["error"]
    assert "wrong" not in e["error"] and "app-pass-123" not in e["error"]   # the password is never shown
    monkeypatch.setenv("SMTP_PASSWORD", "app-pass-123")
    smtp.refuse.add("nobody@example.com")
    rid2 = submit(world, line="rice", customer_email="nobody@example.com").json()["id"]
    e2 = emails(world["c"], rid2)["submitted"]
    assert e2["status"] == "failed" and "refused the address nobody@example.com" in e2["error"] and "550" in e2["error"]
    assert smtp.messages == []


def test_not_configured_is_explained(world, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "")
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    body = world["c"].get(f"/api/returns/{rid}").json()
    assert body["email_setup"] == {"configured": False, "missing": ["SMTP_HOST", "SMTP_FROM_EMAIL"], "from": None}
    assert "Email is not set up on the server: SMTP_HOST" in body["emails"][0]["error"]
    assert "password" not in str(body["email_setup"]).lower()


# ------------------------------------------------------------------ permissions and content safety

def test_who_can_see_and_retry(world, smtp, monkeypatch):
    monkeypatch.setenv("SMTP_PORT", "1")
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    eid = emails(world["c"], rid)["submitted"]["id"]
    monkeypatch.setenv("SMTP_PORT", str(smtp.port))
    # the Accountant has no access to return requests (existing permissions): cannot see or resend
    assert world["acc"].get(f"/api/returns/{rid}").status_code in (403, 404)
    assert world["acc"].post(f"/api/returns/{rid}/emails/{eid}/retry", json={}).status_code in (403, 404)
    assert smtp.messages == []
    # a Manager (reviewer) and the cashier who asked can
    assert world["m"].get(f"/api/returns/{rid}").json()["emails"][0]["can_retry"] is True
    assert world["c"].post(f"/api/returns/{rid}/emails/{eid}/retry", json={}).status_code == 200
    assert len(smtp.messages) == 1


def test_customer_text_is_escaped(world, smtp, db):
    c = db.query(models.Customer).one()
    c.name = "Priya <b>&</b> Co"
    db.commit()
    submit(world, customer_email=CUSTOMER, description="<script>alert(1)</script>")
    h = html_of(smtp.messages[0])
    assert "<script>" not in h and "&lt;script&gt;" in h and "Priya &lt;b&gt;&amp;&lt;/b&gt; Co" in h


# ------------------------------------------------------------------ cancellation (and its email)

def test_cashier_cancels_pending_return(world, smtp, db):
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    before = counts(db)
    stock = db.get(models.Product, world["milk_id"]).stock_quantity
    assert world["c"].post(f"/api/returns/{rid}/cancel", json={"reason": "no"}).status_code == 422    # reason required (>= 3)
    r = world["c"].post(f"/api/returns/{rid}/cancel", json={"reason": "Customer decided to keep the item"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "cancelled" and body["cancellation"]["by"] == "cashier@test.local"
    assert body["cancellation"]["reason"] == "Customer decided to keep the item" and body["cancellation"]["at"]
    assert body["decision"] is None and body["refund"] is None                     # neither approved nor rejected nor refunded
    db.expire_all()
    assert counts(db) == before and db.get(models.Product, world["milk_id"]).stock_quantity == stock   # no stock or ledger change
    # the customer is told, once
    assert [m["Subject"] for m in smtp.messages][-1] == f"GROZIA – Your Return Request Has Been Cancelled (Return #{body['number']})"
    h = html_of(smtp.messages[-1])
    for s in (body["number"], "Cancelled on", "Customer decided to keep the item", "No refund has been made"):
        assert s in h, s
    # cancelling again: refused, no second email; and nothing else can follow
    again = world["c"].post(f"/api/returns/{rid}/cancel", json={"reason": "again please"})
    assert again.status_code == 409 and "already cancelled" in again.json()["detail"]
    assert world["m"].post(f"/api/returns/{rid}/approve", json={}).status_code == 409
    assert world["m"].post(f"/api/returns/{rid}/reject", json={"text": "late reject"}).status_code == 409
    assert len(smtp.messages) == 2
    assert [(e["kind"], e["status"]) for e in emails(world["c"], rid).values()] == [("submitted", "sent"), ("cancelled", "sent")]


def test_cancel_rules_by_role_and_status(world, smtp, login, db):
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    other = login("cashier", email="cashier2@test.local")
    assert other.post(f"/api/returns/{rid}/cancel", json={"reason": "not mine"}).status_code == 404       # another cashier's
    assert world["acc"].post(f"/api/returns/{rid}/cancel", json={"reason": "accountant"}).status_code == 404
    # approved: the cashier can no longer cancel; the Manager can (the units go back to the bill line, no stock moves)
    assert world["m"].post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    r = world["c"].post(f"/api/returns/{rid}/cancel", json={"reason": "customer left"})
    assert r.status_code == 409 and "Only the Manager or Owner" in r.json()["detail"]
    before = counts(db)
    r = world["m"].post(f"/api/returns/{rid}/cancel", json={"reason": "Customer did not come back for the refund"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert counts(db) == before
    assert world["c"].get(f"/api/returns/bills/{world['bill']['id']}").json()["lines"][0]["returnable"] == 2   # units back on the line
    # completed (refunded): nobody can cancel it
    rid2 = submit(world, line="rice", customer_email=CUSTOMER).json()["id"]
    world["o"].post(f"/api/returns/{rid2}/approve", json={})
    world["c"].post(f"/api/returns/{rid2}/complete", json={"refund_method": "cash"})
    paid = counts(db)
    for who in ("c", "m", "o"):
        r = world[who].post(f"/api/returns/{rid2}/cancel", json={"reason": "undo the refund"})
        assert r.status_code == 409 and "refund was already paid" in r.json()["detail"], r.text
    assert counts(db) == paid
    kinds = [m["Subject"].split(" – ")[1].split(" (")[0] for m in smtp.messages]
    assert kinds.count("Your Return Request Has Been Cancelled") == 1                 # only the one real cancellation


def test_cancel_succeeds_when_mail_is_down(world, smtp, monkeypatch, db):
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    monkeypatch.setenv("SMTP_PORT", "1")
    r = world["c"].post(f"/api/returns/{rid}/cancel", json={"reason": "Customer changed their mind"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    e = emails(world["c"], rid)["cancelled"]
    assert e["status"] == "failed" and "Could not connect" in e["error"] and e["can_retry"]
    monkeypatch.setenv("SMTP_PORT", str(smtp.port))
    assert world["c"].post(f"/api/returns/{rid}/emails/{e['id']}/retry", json={}).status_code == 200
    assert smtp.messages[-1]["Subject"].startswith("GROZIA – Your Return Request Has Been Cancelled")


# ------------------------------------------------------------------ Settings > Email (Owner): status, connection check, test send

def test_owner_sees_setup_without_secrets_and_checks_the_connection(world, smtp, monkeypatch, db):
    o = world["o"]
    s = o.get("/api/settings/email").json()
    assert (s["configured"], s["host"], s["port"], s["security"], s["username"], s["password_set"], s["problems"]) == \
        (True, "127.0.0.1", smtp.port, "none (plain connection)", "grozia@example.com", True, [])
    assert "app-pass-123" not in str(s)
    r = o.post("/api/settings/email/check").json()
    assert r["ok"] and [x["step"] for x in r["steps"]] == ["Settings", "Connect", "Encryption", "Login", "Sender"]
    assert smtp.messages == [] and smtp.logins                                       # logged in, nothing sent
    monkeypatch.setenv("SMTP_PASSWORD", "wrong")
    r = o.post("/api/settings/email/check").json()
    assert not r["ok"] and "rejected the SMTP login" in r["error"] and "wrong" not in str(r)
    monkeypatch.setenv("SMTP_PORT", "70000")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "not-an-address")
    r = o.post("/api/settings/email/check").json()
    assert not r["ok"] and "SMTP_PORT must be a number" in r["error"]
    assert any("SMTP_FROM_EMAIL is not a valid" in p for p in r["status"]["problems"])
    logs = [a.details for a in db.query(models.AuditLog).filter_by(action="EMAIL_SMTP_CHECK")]
    assert len(logs) == 3 and not any("wrong" in d for d in logs)
    for who in ("c", "m", "acc"):                                                   # Owner only
        assert world[who].get("/api/settings/email").status_code == 403
        assert world[who].post("/api/settings/email/check").status_code == 403


def test_owner_sends_a_real_test_email(world, smtp, monkeypatch):
    o = world["o"]
    assert o.post("/api/settings/email/test", json={"to": "bad"}).status_code == 422
    r = o.post("/api/settings/email/test", json={"to": "Owner@Example.com"}).json()
    assert (r["sent"], r["label"]) == (True, "Test Email Sent") and r["message_id"]
    assert len(smtp.messages) == 1 and smtp.messages[0]["To"] == "owner@example.com" and "test email" in smtp.messages[0]["Subject"]
    assert r["status"]["last_test"]["label"] == "Test Email Sent" and r["status"]["last_test"]["at"]
    # each failure is named by the stage that failed, and is never reported as sent
    def outcome(**env):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        out = o.post("/api/settings/email/test", json={"to": "owner@example.com"}).json()
        assert out["sent"] is False and out["message_id"] is None
        return out["label"], out["error"]
    assert outcome(SMTP_PORT="1")[0] == "Connection Failed"                                   # server unavailable
    assert outcome(SMTP_PORT=str(smtp.port), SMTP_HOST="no-such-host.invalid") == \
        ("Connection Failed", "The mail server name no-such-host.invalid could not be found (check SMTP_HOST).")
    assert outcome(SMTP_HOST="127.0.0.1", SMTP_USE_TLS="true")[0] == "TLS Failed"             # no STARTTLS on this server
    label, error = outcome(SMTP_USE_TLS="false", SMTP_PASSWORD="wrong")
    assert label == "Authentication Failed" and "wrong" not in error
    smtp.refuse.add("nobody@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-pass-123")
    out = o.post("/api/settings/email/test", json={"to": "nobody@example.com"}).json()
    assert (out["sent"], out["label"]) == (False, "Delivery Failed")                          # recipient refused
    assert len(smtp.messages) == 1
    assert o.get("/api/settings/email").json()["last_test"]["label"] == "Delivery Failed"     # kept for the screen
    assert world["c"].post("/api/settings/email/test", json={"to": "x@example.com"}).status_code == 403


def test_email_history_lists_every_return_email_for_the_owner(world, smtp, monkeypatch):
    o = world["o"]
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    monkeypatch.setenv("SMTP_PORT", "1")
    assert world["m"].post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    h = o.get("/api/settings/email/history").json()
    assert [(i["kind"], i["status"], i["return_id"]) for i in h["items"]] == [("approved", "failed", rid), ("submitted", "sent", rid)]
    assert h["items"][0]["can_retry"] and h["items"][0]["attempts"] == 1 and h["items"][0]["return_number"] == f"RR-{rid:06d}"
    assert h["counts"] == {"failed": 1, "sent": 1}
    assert [i["kind"] for i in o.get("/api/settings/email/history", params={"status": "failed"}).json()["items"]] == ["approved"]
    # retry from the history (the return's own retry endpoint): sent once, never twice
    monkeypatch.setenv("SMTP_PORT", str(smtp.port))
    eid = h["items"][0]["id"]
    assert o.post(f"/api/returns/{rid}/emails/{eid}/retry", json={}).status_code == 200
    assert o.post(f"/api/returns/{rid}/emails/{eid}/retry", json={}).status_code == 409
    item = o.get("/api/settings/email/history").json()["items"][0]
    assert (item["status"], item["attempts"], item["retry_count"], item["sent_at"] is not None) == ("sent", 2, 1, True)
    assert world["m"].get("/api/settings/email/history").status_code == 403


def test_retry_while_mail_is_not_set_up_is_refused_but_a_new_address_is_kept(world, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "")
    rid = submit(world, customer_email=CUSTOMER).json()["id"]
    e = emails(world["c"], rid)["submitted"]
    assert e["status"] == "failed" and e["attempts"] == 1
    r = world["m"].post(f"/api/returns/{rid}/emails/{e['id']}/retry", json={})
    assert r.status_code == 503 and "Settings > Email" in r.json()["detail"]
    r = world["m"].post(f"/api/returns/{rid}/emails/{e['id']}/retry", json={"email": "priya.new@example.com"})
    assert r.status_code == 503 and "priya.new@example.com was saved" in r.json()["detail"]
    e = emails(world["c"], rid)["submitted"]
    assert (e["status"], e["recipient"], e["attempts"], e["retry_count"]) == ("failed", "priya.new@example.com", 1, 0)


# ------------------------------------------------------------------ each return's emails go to that return's own customer

def test_two_customers_each_get_their_own_emails_never_the_shop_account(world, smtp, db):
    c, m, o = world["c"], world["m"], world["o"]
    milk_id = world["milk_id"]
    bill_b = c.post("/api/billing/checkout", json={"customer_phone": "9847002233", "customer_name": "Second Customer",
                                                   "payment_method": "cash", "amount_tendered": 200,
                                                   "items": [{"product_id": milk_id, "quantity": 2}]}).json()["bill"]
    line_b = c.get(f"/api/returns/bills/{bill_b['id']}").json()["lines"][0]
    A, B = "customer.a@example.com", "customer.b@example.com"
    # A: submitted -> approved -> refund completed; B: submitted -> rejected; B again: submitted -> cancelled
    a = submit(world, customer_email=A).json()["id"]
    sub_b = lambda: c.post("/api/returns", json={"bill_id": bill_b["id"], "bill_item_id": line_b["bill_item_id"], "quantity": 1,
                                                 "reason": "damaged", "refund_method": "cash", "customer_email": "  Customer.B@Example.com "})
    b1 = sub_b().json()["id"]
    assert m.post(f"/api/returns/{a}/approve", json={}).status_code == 200
    assert o.post(f"/api/returns/{b1}/reject", json={"text": "Outside the return window"}).status_code == 200
    assert c.post(f"/api/returns/{a}/complete", json={"refund_method": "upi", "refund_reference": "UPI-1"}).status_code == 200
    b2 = sub_b().json()["id"]
    assert c.post(f"/api/returns/{b2}/cancel", json={"reason": "Customer kept the item"}).status_code == 200

    got = sorted((m_["To"], m_["Subject"].split(" (")[0]) for m_ in smtp.messages)
    to_a = [s for t, s in got if t == A]
    to_b = [s for t, s in got if t == B]
    assert len(to_a) == 3 and len(to_b) == 4 and len(got) == 7, got                # nothing to anyone else
    assert all(rcpts in ([A], [B]) for _, rcpts in smtp.envelopes)                 # the SMTP envelope too
    assert all(sender == "grozia@example.com" for sender, _ in smtp.envelopes)     # the shop is only the sender
    assert all(msg["From"] == "GROZIA Supermarket <grozia@example.com>" for msg in smtp.messages)
    # each email row keeps its own customer and address; the customer records hold the addresses given on the form
    for rid, addr, kinds in ((a, A, {"submitted", "approved", "refund_completed"}), (b1, B, {"submitted", "rejected"}),
                             (b2, B, {"submitted", "cancelled"})):
        rows = c.get(f"/api/returns/{rid}").json()["emails"]
        assert {e["kind"] for e in rows} == kinds and {(e["recipient"], e["status"]) for e in rows} == {(addr, "sent")}
        assert not any(e["recipient_is_shop_account"] for e in rows)
    db.expire_all()
    emails_on_file = {cu.phone: cu.email for cu in db.query(models.Customer)}
    assert emails_on_file == {"9876543210": A, "9847002233": B}
    hist = {(i["return_id"], i["customer_name"], i["recipient"]) for i in o.get("/api/settings/email/history").json()["items"]}
    assert hist == {(a, "Priya", A), (b1, "Second Customer", B), (b2, "Second Customer", B)}


def test_missing_or_invalid_address_never_falls_back_to_anyone(world, smtp, db):
    assert submit(world, customer_email="not-an-email").status_code == 422
    rid = submit(world).json()["id"]                      # no address on the form and none saved for the customer
    e = emails(world["c"], rid)["submitted"]
    assert (e["recipient"], e["status"], e["sent_at"]) == (None, "skipped", None) and "no email address" in e["error"]
    assert smtp.messages == []                            # nobody was emailed, not the shop's own account either
