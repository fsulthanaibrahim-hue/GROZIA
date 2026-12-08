"""Automatic expiry monitoring (Celery Beat task grozia.expiry_scan): per batch and per location, the four alert levels,
recipients, duplicates, transfers and deductions, emails, the job log and the Celery wiring."""
import threading
from datetime import timedelta

import pytest

from app import models
from app.db.session import SessionLocal
from app.services import expiry_alerts, finance
from tests.smtp_server import SmtpServer

TODAY = finance.today_ist()


def product(owner, name, price=50, cost=40, unit="piece"):
    pid = owner.post("/api/products", json={"name": name, "category": "Dairy", "price": price, "cost_price": cost, "unit": unit}).json()["id"]
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0})
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0, "location": "godown"})
    return pid


def batch(db, owner, pid, qty, days, location="store", number=None, cost="30"):
    """A delivery, then its expiry date set to today + days (a past date cannot be entered for new goods)."""
    r = owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "quantity": qty, "unit_cost": cost, "location": location,
                                                               "batch_number": number, "expires_on": str(TODAY + timedelta(days=60))})
    assert r.status_code == 200, r.text
    bid = r.json()["batch"]["id"]
    db.query(models.StockBatch).filter_by(id=bid).update({"expires_on": TODAY + timedelta(days=days)})
    db.commit()
    return bid


def alerts(db):
    db.expire_all()
    return {(a.details["product_name"], a.details["batch_number"], a.details["location"]): a
            for a in db.query(models.Alert).filter_by(alert_type="expiry").all() if a.status != "resolved"}


_NOT_GIVEN = object()


def run(today=_NOT_GIVEN):
    # default read when called (conftest.current_dates keeps TODAY current), not frozen at import;
    # an explicit today=None still lets the scan work out the India date itself
    today = TODAY if today is _NOT_GIVEN else today
    s = SessionLocal()
    try:
        out = expiry_alerts.scan(s, today=today)
        s.commit()
        return out
    finally:
        s.close()


@pytest.fixture
def shop(db, login):
    o, m, acc, c = login("owner"), login("manager"), login("accountant"), login("cashier", open_shift=False)
    milk, butter, bread, cheese, jam, oil, rice = (product(o, n) for n in ("Milk", "Butter", "Bread", "Cheese", "Jam", "Oil", "Rice"))
    ids = {
        "milk_store": batch(db, o, milk, 10, 2, number="MILK-S"),            # 7. same product in both locations
        "milk_godown": batch(db, o, milk, 20, 2, "godown", "MILK-G"),
        "butter": batch(db, o, butter, 10, 1, number="BUT-005"),               # 2. tomorrow
        "bread": batch(db, o, bread, 6, 0, "godown", "BRD-1"),                 # 3. today
        "cheese": batch(db, o, cheese, 4, -3, number="CHS-1"),                 # 4. already expired
        "jam": batch(db, o, jam, 5, 1, number="JAM-1"),                        # 5. will have zero quantity
        "oil": batch(db, o, oil, 7, 2, number="OIL-1"),                        # 6. missing purchase cost
        "rice_soon": batch(db, o, rice, 3, 1, number="RICE-A"),                # 8. one product, two expiry dates
        "rice_later": batch(db, o, rice, 9, 10, number="RICE-B"),
    }
    o.post(f"/api/inventory/products/{jam}/stock", json={"kind": "adjustment", "quantity": -5, "batch_id": ids["jam"], "reason": "Sold out"})
    db.query(models.StockBatch).filter_by(id=ids["oil"]).update({"unit_cost": None})
    db.commit()
    return {"o": o, "m": m, "acc": acc, "c": c, "pid": {"milk": milk, "butter": butter, "rice": rice}, **ids}


def test_every_batch_is_checked_per_location_with_the_right_level_quantity_and_days(shop, db):
    out = run()
    a = alerts(db)
    assert set(a) == {("Milk", "MILK-S", "Store"), ("Milk", "MILK-G", "Godown"), ("Butter", "BUT-005", "Store"),
                      ("Bread", "BRD-1", "Godown"), ("Cheese", "CHS-1", "Store"), ("Oil", "OIL-1", "Store"), ("Rice", "RICE-A", "Store")}
    # Jam (0 left) and Rice batch B (10 days away) raise nothing; Rice batch A does, on its own
    assert out["alerts_created"] == 7 and out["created_by_level"] == {"expiry_2_days": 3, "expiry_1_day": 2, "expires_today": 1, "expired": 1}
    want = {("Milk", "MILK-S", "Store"): ("expiry_2_days", 10, 2), ("Milk", "MILK-G", "Godown"): ("expiry_2_days", 20, 2),
            ("Butter", "BUT-005", "Store"): ("expiry_1_day", 10, 1), ("Bread", "BRD-1", "Godown"): ("expires_today", 6, 0),
            ("Cheese", "CHS-1", "Store"): ("expired", 4, -3)}
    for k, (level, qty, days) in want.items():
        assert (a[k].alert_level, a[k].details["quantity"], a[k].details["days_remaining"]) == (level, qty, days), k
    g = a[("Milk", "MILK-G", "Godown")]
    assert g.location_id == models.GODOWN_ID and g.title == "Expires in 2 days: Milk batch MILK-G (Godown)"
    assert g.details["stock_value"] == 600.0 and g.details["selling_price"] == 50.0 and "20 piece(s)" in g.message
    oil = a[("Oil", "OIL-1", "Store")]
    assert oil.details["cost_missing"] is True and oil.details["stock_value"] is None and "Purchase cost not recorded" in oil.message
    assert a[("Cheese", "CHS-1", "Store")].priority == "urgent" and a[("Butter", "BUT-005", "Store")].priority == "high"


def test_recipients_are_active_owners_and_managers_only(shop, db, make_user):
    gone = make_user("old.manager@test.local", "Store Manager", ["products", "alerts"])
    gone.is_active, gone.deactivated_at = False, models.utcnow()
    db.commit()
    run()
    o, m, acc, c = shop["o"], shop["m"], shop["acc"], shop["c"]
    for client in (o, m):
        notes = [n for n in client.get("/api/notifications").json() if n["kind"] == "expiry_alert"]
        assert len(notes) == 7 and all(n["module"] == "Expiry" for n in notes)
        milk = next(n for n in notes if "MILK-G" in n["title"])
        assert milk["link"] == f"/products/{shop['pid']['milk']}?batch={shop['milk_godown']}" and "2 days left" in milk["body"]
    for client in (acc, c):
        assert not [n for n in client.get("/api/notifications").json() if n["kind"] == "expiry_alert"]
    told = {u for (u,) in db.query(models.AlertRecipient.user_id)}
    assert gone.id not in told


def test_repeated_concurrent_and_manual_runs_never_duplicate(shop, db):
    run()
    before = (db.query(models.Alert).count(), db.query(models.Notification).count())
    again = run()
    assert again["alerts_created"] == 0 and again["alerts_refreshed"] == 7
    results = []
    threads = [threading.Thread(target=lambda: results.append(run())) for _ in range(3)]   # three at once
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(r["alerts_created"] for r in results) == 0
    r = shop["m"].post("/api/alerts/expiry-scan")
    assert r.status_code == 200 and r.json()["alerts_created"] == 0
    assert (db.query(models.Alert).count(), db.query(models.Notification).count()) == before
    assert shop["acc"].post("/api/alerts/expiry-scan").status_code == 403 and shop["c"].post("/api/alerts/expiry-scan").status_code == 403


def test_first_run_from_scratch_in_parallel_creates_each_alert_once(shop, db):
    results = []
    threads = [threading.Thread(target=lambda: results.append(run())) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r["alerts_created"] for r in results) == [0, 0, 7]
    assert db.query(models.Alert).filter_by(alert_type="expiry").count() == 7


def test_next_days_move_each_batch_to_the_next_level_and_keep_the_history(shop, db):
    run()
    nxt = run(TODAY + timedelta(days=1))
    a = alerts(db)
    assert a[("Milk", "MILK-G", "Godown")].alert_level == "expiry_1_day" and a[("Butter", "BUT-005", "Store")].alert_level == "expires_today"
    assert a[("Bread", "BRD-1", "Godown")].alert_level == "expired"
    assert nxt["superseded"] == 6 and nxt["alerts_created"] == 6         # cheese stays "expired" (same alert, refreshed)
    old = db.query(models.Alert).filter_by(alert_type="expiry", entity_id=shop["milk_godown"], alert_level="expiry_2_days").one()
    assert (old.status, old.resolution) == ("resolved", "superseded")     # the history is kept
    run(TODAY + timedelta(days=2))
    run(TODAY + timedelta(days=5))
    levels = [x.alert_level for x in db.query(models.Alert).filter_by(entity_id=shop["milk_godown"], alert_type="expiry").order_by(models.Alert.id)]
    assert levels == ["expiry_2_days", "expiry_1_day", "expires_today", "expired"]   # one of each, never repeated daily


def test_transfer_and_deductions_follow_the_current_stock(shop, db):
    o, m, pid = shop["o"], shop["m"], shop["pid"]["milk"]
    run()
    # move 8 of the Godown milk batch to the Store: the Godown alert shows 12, the Store gets its own batch and alert
    t = m.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "reason": "Shelf", "items": [{"product_id": pid, "quantity": 8}]})
    assert t.status_code in (200, 201), t.text
    tid = t.json()["id"]
    for step, body in (("approve", {}), ("dispatch", {}), ("receive", {"items": [{"product_id": pid, "received": 8}]})):
        r = o.post(f"/api/transfers/{tid}/{step}", json=body)
        assert r.status_code == 200, (step, r.text)
    out = run()
    a = alerts(db)
    assert a[("Milk", "MILK-G", "Godown")].details["quantity"] == 12
    moved = [k for k in a if k[0] == "Milk" and k[2] == "Store" and k[1] == "MILK-G"]
    assert moved and a[moved[0]].details["quantity"] == 8 and out["alerts_created"] == 1   # the units are not counted twice
    # Butter written off / sold to zero: its alert is closed (kept as history), nothing is deducted by an alert
    o.post(f"/api/inventory/products/{shop['pid']['butter']}/stock", json={"kind": "adjustment", "quantity": -10, "batch_id": shop["butter"], "reason": "Damaged"})
    out = run()
    assert out["cleared"] == 1 and ("Butter", "BUT-005", "Store") not in alerts(db)
    b = db.query(models.Alert).filter_by(entity_id=shop["butter"], alert_type="expiry").one()
    assert (b.status, b.resolution) == ("resolved", "stock_cleared")
    db.expire_all()
    assert db.get(models.StockBatch, shop["cheese"]).remaining_quantity == 4          # expired stock is never removed by an alert


def test_emails_go_once_to_opted_in_recipients_only(shop, db, monkeypatch):
    o, m, acc = shop["o"], shop["m"], shop["acc"]
    assert acc.put("/api/notifications/preferences", json={"email_expiry_alerts": True}).status_code == 403
    p = o.put("/api/notifications/preferences", json={"email_expiry_alerts": True}).json()
    assert p["email_expiry_alerts"] is True and p["eligible_for_expiry_alerts"] is True
    with SmtpServer(username="grozia@example.com", password="pw") as s:
        for k, v in {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(s.port), "SMTP_USERNAME": "grozia@example.com", "SMTP_PASSWORD": "pw",
                     "SMTP_FROM_EMAIL": "grozia@example.com", "SMTP_USE_TLS": "false", "SMTP_USE_SSL": "false", "SMTP_TIMEOUT": "5"}.items():
            monkeypatch.setenv(k, v)
        r = o.post("/api/alerts/expiry-scan").json()
        assert r["emails_queued"] == 7 and r["emails"] == {"sent": 7, "failed": 0, "skipped": 0}
        assert len(s.messages) == 1 and s.messages[0]["To"] == "owner@test.local"          # one message listing 7 batches
        body = s.messages[0].get_body(("plain",)).get_content()
        assert "MILK-G" in body and "Godown" in body
        # the Manager did not opt in; the sender address is never used as a recipient
        assert all(env[1] == ["owner@test.local"] for env in s.envelopes)
        o.post("/api/alerts/expiry-scan")
        run()
        assert len(s.messages) == 1                                                           # never emailed twice
        job = SessionLocal()
        try:   # the next day's job (as Celery runs it: scan, then deliver)
            assert expiry_alerts.run_job(job, "beat", today=TODAY + timedelta(days=1))["emails"]["sent"] == 6
        finally:
            job.close()
        assert len(s.messages) == 2                                                           # the next level is new news
    rows = db.query(models.AlertEmail).all()
    assert rows and all(e.status == "sent" and e.recipient == "owner@test.local" for e in rows)


def test_email_failures_are_recorded_and_retried_a_limited_number_of_times(shop, db, monkeypatch):
    shop["m"].put("/api/notifications/preferences", json={"email_expiry_alerts": True})
    for k, v in {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": "1", "SMTP_USERNAME": "x@example.com", "SMTP_PASSWORD": "pw",
                 "SMTP_FROM_EMAIL": "x@example.com", "SMTP_USE_TLS": "false", "SMTP_USE_SSL": "false", "SMTP_TIMEOUT": "2"}.items():
        monkeypatch.setenv(k, v)
    out = shop["m"].post("/api/alerts/expiry-scan").json()
    assert out["emails"]["failed"] == 7 and out["emails"]["sent"] == 0
    for _ in range(4):
        shop["m"].post("/api/alerts/expiry-scan")
    db.expire_all()
    assert {(e.status, e.attempts) for e in db.query(models.AlertEmail)} == {("failed", 3)}   # gave up after 3 tries
    assert all(e.last_error for e in db.query(models.AlertEmail))


def test_alerts_page_filters_summary_and_run_log(shop, db):
    m = shop["m"]
    m.post("/api/alerts/expiry-scan")
    godown = m.get("/api/alerts?alert_type=expiry&location=godown&page=1&page_size=50").json()["items"]
    assert {(x["details"]["batch_number"], x["location"]) for x in godown} == {("MILK-G", "Godown"), ("BRD-1", "Godown")}
    expired = m.get("/api/alerts?alert_type=expiry&level=expired&page=1&page_size=50").json()["items"]
    assert [x["details"]["batch_number"] for x in expired] == ["CHS-1"] and expired[0]["link"].endswith(f"?batch={shop['cheese']}")
    s = m.get("/api/alerts/summary").json()["expiry"]
    assert s["total"] == 7 and s["by_location"] == {"store": 5, "godown": 2} and s["by_level"]["expiry_2_days"] == 3
    st = m.get("/api/alerts/expiry-scan").json()
    assert st["timezone"] == "Asia/Kolkata" and st["runs"][0]["trigger"] == "manual" and st["runs"][0]["status"] == "succeeded"
    assert st["runs"][0]["result"]["alerts_created"] == 7


def test_celery_task_is_registered_scheduled_in_ist_and_logs_its_run(shop, db, monkeypatch):
    from celery.schedules import crontab
    from app.worker import celery_app as ca
    from app.worker.tasks import expiry_scan
    assert "grozia.expiry_scan" in ca.celery.tasks and ca.celery.conf.timezone == "Asia/Kolkata"
    entry = ca.celery.conf.beat_schedule["expiry-scan-daily"]
    assert entry["task"] == "grozia.expiry_scan" and entry["kwargs"] == {"trigger": "beat"}
    assert isinstance(entry["schedule"], crontab) and entry["schedule"].hour == {7} and entry["schedule"].minute == {0}
    monkeypatch.setenv("EXPIRY_SCAN_TIME", "06:30")
    assert ca.expiry_schedule().hour == {6} and ca.expiry_schedule().minute == {30}
    monkeypatch.setenv("EXPIRY_SCAN_TIME", "7am")
    assert ca.scan_time() == (7, 0)                                                     # a bad value falls back, logged
    # run the task body as the worker would (eagerly): it records a job run with trigger 'beat'
    res = expiry_scan.apply(kwargs={"trigger": "beat"}).get()
    assert res["alerts_created"] == 7
    db.expire_all()
    j = db.query(models.JobRun).one()
    assert (j.job, j.trigger, j.status, j.result["alerts_created"]) == ("expiry_scan", "beat", "succeeded", 7)


def test_dates_are_the_india_calendar_date(shop, db, monkeypatch):
    """At 01:00 IST it is still the previous day in UTC: the scan must use the IST date."""
    monkeypatch.setattr(finance, "today_ist", lambda: TODAY + timedelta(days=1))
    out = run(today=None)
    assert out["date"] == str(TODAY + timedelta(days=1))
    assert alerts(db)[("Milk", "MILK-G", "Godown")].alert_level == "expiry_1_day"
