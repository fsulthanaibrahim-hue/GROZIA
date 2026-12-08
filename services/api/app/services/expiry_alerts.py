"""Automatic expiry monitoring: every batch with stock, in the Godown and in the Store, checked against today's date
in India (Asia/Kolkata), never the UTC date.

  days left = batch expiry date - today (IST)
  2 days  -> expiry_2_days   "Expires in 2 days"   (normal)
  1 day   -> expiry_1_day    "Expires tomorrow"    (high)
  0 days  -> expires_today   "Expires today"       (urgent)
  < 0     -> expired         "Expired"             (urgent)

Each batch is checked on its own (a product's batches can expire on different days) and a batch belongs to one
location: a transfer moves units into a batch at the destination, so Godown and Store always get separate alerts.
Only batches with units left are alerted; nothing is ever removed from stock by an alert.

One alert per batch + location + level + expiry date (alerts.dedupe_key, unique): running the scan again, a Celery
retry, or two scans at once (a transaction-level advisory lock serialises them) adds nothing. When a batch reaches the
next level its earlier alert is closed as superseded; when its stock is gone, its open alert is closed as cleared.
Both stay in the history.

Recipients: active Owners and Store Managers with the Inventory (products) page, for both locations. Cashiers and
Accountants are not told: they cannot write stock off or move it. A recipient who opted in (users.email_expiry_alerts)
also gets an email, at most once per alert (alert_emails, unique per alert and user), to their own address."""
import logging
import time
from datetime import date, timedelta
from decimal import Decimal
from html import escape

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import models
from app.services import finance, locations
from app.services.notifications import notify, staff_with

log = logging.getLogger("grozia.expiry")
B, P, A, R, AE = models.StockBatch, models.Product, models.Alert, models.AlertRecipient, models.AlertEmail
WINDOW_DAYS = 2
LOCK_KEY = 7420350          # pg_advisory_xact_lock key: one expiry scan at a time
JOB = "expiry_scan"
LEVEL_LABEL = {"expiry_2_days": "Expires in 2 days", "expiry_1_day": "Expires tomorrow", "expires_today": "Expires today",
               "expired": "Expired"}
LEVEL_PRIORITY = {"expiry_2_days": "normal", "expiry_1_day": "high", "expires_today": "urgent", "expired": "urgent"}
RECIPIENT_ROLES = ("Owner", "Store Manager")
MAX_EMAIL_ATTEMPTS = 3


def level_for(days: int) -> str | None:
    if days < 0:
        return "expired"
    return {2: "expiry_2_days", 1: "expiry_1_day", 0: "expires_today"}.get(days)


def days_text(days: int) -> str:
    if days < 0:
        return f"expired {-days} day{'s' if days != -1 else ''} ago"
    return {0: "expires today", 1: "1 day left"}.get(days, f"{days} days left")


def dedupe_key(b: models.StockBatch, level: str) -> str:
    return f"expiry:{b.id}:{b.location_id}:{level}:{b.expires_on.isoformat()}"


def batch_link(b_or_details) -> str:
    if isinstance(b_or_details, dict):
        return f"/products/{b_or_details['product_id']}?batch={b_or_details['batch_id']}"
    return f"/products/{b_or_details.product_id}?batch={b_or_details.id}"


def details(b: models.StockBatch, p: models.Product, today: date) -> dict:
    days = (b.expires_on - today).days
    cost = Decimal(str(b.unit_cost)) if b.unit_cost is not None else None
    return {"product_id": p.id, "product_name": p.name, "barcode": p.barcode, "unit": p.unit, "category": p.category,
            "batch_id": b.id, "batch_number": b.batch_number, "location_id": b.location_id, "location": locations.name(b.location_id),
            "quantity": b.remaining_quantity, "manufactured_on": b.manufactured_on.isoformat() if b.manufactured_on else None,
            "expires_on": b.expires_on.isoformat(), "days_remaining": days,
            "unit_cost": float(cost) if cost is not None else None, "selling_price": float(p.price) if p.price is not None else None,
            "stock_value": float((cost * b.remaining_quantity).quantize(Decimal("0.01"))) if cost is not None else None,
            "cost_missing": cost is None, "checked_on": today.isoformat()}


def _text(d: dict, level: str) -> tuple[str, str]:
    when = date.fromisoformat(d["expires_on"]).strftime("%d %b %Y")
    title = f"{LEVEL_LABEL[level]}: {d['product_name']} batch {d['batch_number']} ({d['location']})"
    value = f"Value ₹{d['stock_value']:,.2f} at cost." if d["stock_value"] is not None else "Purchase cost not recorded."
    msg = (f"{d['quantity']} {d['unit']}(s) of {d['product_name']} (batch {d['batch_number']}) in the {d['location']} "
           f"{'expired on' if d['days_remaining'] < 0 else 'expire on'} {when} ({days_text(d['days_remaining'])}). {value}")
    return title[:200], msg[:500]


def recipients(db: Session) -> list[int]:
    return staff_with(db, RECIPIENT_ROLES, "products")


def scan(db: Session, today: date | None = None) -> dict:
    """Check every batch with stock and raise the alerts that are due. The caller commits (one transaction).
    Returns counts and the ids of the new alerts (for emailing)."""
    started = time.monotonic()
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})   # concurrent scans wait, then find nothing new
    today = today or finance.today_ist()
    horizon = today + timedelta(days=WINDOW_DAYS)
    rows = (db.query(B, P).join(P, P.id == B.product_id)
            .filter(B.remaining_quantity > 0, B.expires_on.isnot(None), B.expires_on <= horizon)
            .order_by(B.expires_on, B.location_id, B.id).all())
    who = recipients(db)
    created, refreshed, superseded = [], 0, 0
    by_level = {k: 0 for k in LEVEL_LABEL}
    by_location = {"Store": 0, "Godown": 0}
    for b, p in rows:
        days = (b.expires_on - today).days
        level = level_for(days)
        if level is None:
            continue
        d = details(b, p, today)
        title, msg = _text(d, level)
        key = dedupe_key(b, level)
        new_id = db.execute(
            insert(A).values(alert_type="expiry", title=title, message=msg, priority=LEVEL_PRIORITY[level], status="pending_action",
                             entity_type="stock_batch", entity_id=b.id, dedupe_key=key, location_id=b.location_id,
                             alert_level=level, details=d, created_at=models.utcnow())
            .on_conflict_do_nothing(index_elements=["dedupe_key"]).returning(A.id)).scalar()
        by_location[d["location"]] = by_location.get(d["location"], 0) + 1
        if new_id is None:
            # already raised: keep its figures current (quantity left, value), without telling anyone again
            db.query(A).filter(A.dedupe_key == key).update({A.details: d, A.message: msg}, synchronize_session=False)
            refreshed += 1
            continue
        by_level[level] += 1
        created.append(new_id)
        superseded += (db.query(A).filter(A.alert_type == "expiry", A.entity_id == b.id, A.status != "resolved", A.id != new_id)
                       .update({A.status: "resolved", A.resolution: "superseded", A.resolved_at: models.utcnow()}, synchronize_session=False))
        for uid in who:
            db.add(R(alert_id=new_id, user_id=uid))
        notify(db, who, kind="expiry_alert", title=title, body=msg, link=batch_link(b), priority=LEVEL_PRIORITY[level], alert_id=new_id)
    # alerts whose batch has no stock left any more (sold, written off, moved): close them, keep the history
    empty = [i for (i,) in db.query(A.id).join(B, B.id == A.entity_id)
             .filter(A.alert_type == "expiry", A.status != "resolved", B.remaining_quantity <= 0)]
    if empty:
        db.query(A).filter(A.id.in_(empty)).update({A.status: "resolved", A.resolution: "stock_cleared", A.resolved_at: models.utcnow()},
                                                   synchronize_session=False)
    queued = queue_emails(db, created)
    out = {"date": today.isoformat(), "batches_checked": len(rows), "alerts_created": len(created), "alerts_refreshed": refreshed,
           "superseded": superseded, "cleared": len(empty), "created_by_level": by_level, "batches_by_location": by_location,
           "recipients": len(who), "emails_queued": queued, "alert_ids": created,
           "duration_ms": round((time.monotonic() - started) * 1000)}
    log.info("expiry scan %s: %d batch(es) in the window, %d new alert(s) %s, %d refreshed, %d superseded, %d cleared, "
             "%d email(s) queued, %d ms", out["date"], len(rows), len(created), by_level, refreshed, superseded, len(empty), queued,
             out["duration_ms"])
    return out


def queue_emails(db: Session, alert_ids: list[int]) -> int:
    """One email row per new alert and opted-in recipient (never twice: unique per alert and user)."""
    if not alert_ids:
        return 0
    U = models.User
    db.flush()   # the session does not autoflush: the recipient rows just added must be visible to this query
    rows = (db.query(R.alert_id, U.id, U.email).join(U, U.id == R.user_id)
            .filter(R.alert_id.in_(alert_ids), U.is_active.is_(True), U.email_expiry_alerts.is_(True)).all())
    n = 0
    for aid, uid, email in rows:
        n += db.execute(insert(AE).values(alert_id=aid, user_id=uid, recipient=email, status="queued")
                        .on_conflict_do_nothing(index_elements=["alert_id", "user_id"]).returning(AE.id)).scalar() is not None
    return n


def deliver_emails(db: Session) -> dict:
    """Send the queued expiry emails: one message per recipient listing their alerts. Rows are claimed with
    SKIP LOCKED and marked 'sending' (committed) before the SMTP call, so two workers or a retry never send the same
    alert to the same person twice. Delivery is reported only when the SMTP server accepted the message."""
    from app.services import email as mailer
    claim = (db.query(AE).filter(AE.status.in_(("queued", "failed")), AE.attempts < MAX_EMAIL_ATTEMPTS)
             .order_by(AE.user_id, AE.id).with_for_update(skip_locked=True).all())
    if not claim:
        return {"sent": 0, "failed": 0, "skipped": 0}
    if mailer.missing_settings(mailer.smtp_config()):
        for e in claim:
            e.status, e.last_error = "skipped", "Email is not set up on the server (SMTP settings missing)"
        db.commit()
        return {"sent": 0, "failed": 0, "skipped": len(claim)}
    for e in claim:
        e.status, e.attempts = "sending", e.attempts + 1
    db.commit()
    groups: dict[tuple[int, str], list[models.AlertEmail]] = {}
    for e in claim:
        groups.setdefault((e.user_id, e.recipient), []).append(e)
    sent = failed = 0
    for (_, to), items in groups.items():
        alerts = db.query(A).filter(A.id.in_([e.alert_id for e in items])).order_by(A.alert_level, A.id).all()
        subject, html_body, text_body = _email(alerts)
        try:
            mid = mailer.send_email(to, subject, html_body, text_body)
            for e in items:
                e.status, e.message_id, e.sent_at, e.last_error = "sent", mid[:255], models.utcnow(), None
            sent += len(items)
        except Exception as exc:  # noqa: BLE001 - recorded on the row, retried on the next run (up to MAX_EMAIL_ATTEMPTS)
            err = str(getattr(exc, "message", exc))[:500]
            for e in items:
                e.status, e.last_error = "failed", err
            failed += len(items)
            log.warning("expiry email to user %s failed: %s", items[0].user_id, err)
        db.commit()
    return {"sent": sent, "failed": failed, "skipped": 0}


def _email(alerts: list[models.Alert]) -> tuple[str, str, str]:
    n = len(alerts)
    worst = alerts[0].alert_level if alerts else "expiry_2_days"
    subject = f"GROZIA expiry alert: {n} batch{'es' if n != 1 else ''} ({LEVEL_LABEL.get(worst, 'Expiry')})"
    lines, rows = [], []
    for a in alerts:
        d = a.details or {}
        value = f"₹{d['stock_value']:,.2f}" if d.get("stock_value") is not None else "cost not recorded"
        lines.append(f"- {LEVEL_LABEL[a.alert_level]}: {d.get('product_name')} batch {d.get('batch_number')}, {d.get('location')}, "
                     f"{d.get('quantity')} {d.get('unit')}(s), expiry {d.get('expires_on')} ({days_text(d.get('days_remaining', 0))}), {value}")
        rows.append("<tr>" + "".join(f"<td style='padding:4px 8px;border-bottom:1px solid #ddd'>{escape(str(x))}</td>" for x in (
            LEVEL_LABEL[a.alert_level], d.get("product_name"), d.get("batch_number"), d.get("location"), f"{d.get('quantity')} {d.get('unit')}",
            d.get("expires_on"), days_text(d.get("days_remaining", 0)), value)) + "</tr>")
    head = "".join(f"<th style='text-align:left;padding:4px 8px'>{h}</th>" for h in
                   ("Alert", "Product", "Batch", "Location", "Quantity", "Expiry", "Days", "Value at cost"))
    html_body = (f"<p>These batches need attention in GROZIA:</p><table style='border-collapse:collapse;font-family:sans-serif;font-size:14px'>"
                 f"<tr>{head}</tr>{''.join(rows)}</table><p>Open GROZIA → Alerts → Product expiry to act on them.</p>")
    return subject, html_body, "These batches need attention in GROZIA:\n" + "\n".join(lines) + "\n\nOpen GROZIA → Alerts → Product expiry."


def run_job(db: Session, trigger: str, task_id: str | None = None, actor_id: int | None = None, today: date | None = None) -> dict:
    """The full job (used by the Celery task and by the manual button): logged in job_runs, scan in one transaction,
    then the emails. Raises after logging the failure, so Celery can retry."""
    run = models.JobRun(job=JOB, trigger=trigger, task_id=task_id, status="running", started_by=actor_id, started_at=models.utcnow())
    db.add(run)
    db.commit()
    run_id = run.id
    t0 = time.monotonic()
    try:
        result = scan(db, today=today)
        db.commit()
        result["emails"] = deliver_emails(db)
        result["duration_ms"] = round((time.monotonic() - t0) * 1000)
        db.query(models.JobRun).filter(models.JobRun.id == run_id).update(
            {"status": "succeeded", "finished_at": models.utcnow(), "result": {k: v for k, v in result.items() if k != "alert_ids"}})
        db.commit()
        log.info("job %s #%d (%s) succeeded in %d ms", JOB, run_id, trigger, result["duration_ms"])
        return {**result, "run_id": run_id}
    except Exception as exc:
        db.rollback()
        db.query(models.JobRun).filter(models.JobRun.id == run_id).update(
            {"status": "failed", "finished_at": models.utcnow(), "error": f"{type(exc).__name__}: {exc}"[:1000]})
        db.commit()
        log.exception("job %s #%d (%s) failed", JOB, run_id, trigger)
        raise


def recent_runs(db: Session, limit: int = 10) -> list[dict]:
    J = models.JobRun
    return [{"id": r.id, "trigger": r.trigger, "status": r.status, "started_at": r.started_at.isoformat(),
             "finished_at": r.finished_at.isoformat() if r.finished_at else None, "result": r.result, "error": r.error}
            for r in db.query(J).filter(J.job == JOB).order_by(J.started_at.desc(), J.id.desc()).limit(limit)]


def open_counts(db: Session, uid: int) -> dict:
    """Open expiry alerts this user receives, by level and location (for the Alerts page)."""
    q = (db.query(A.alert_level, A.location_id, func.count(A.id)).join(R, (R.alert_id == A.id) & (R.user_id == uid))
         .filter(A.alert_type == "expiry", A.status != "resolved").group_by(A.alert_level, A.location_id))
    out = {"total": 0, "by_level": {k: 0 for k in LEVEL_LABEL}, "by_location": {"store": 0, "godown": 0}}
    for level, loc, n in q:
        out["total"] += n
        out["by_level"][level] += n
        out["by_location"]["store" if loc == models.STORE_ID else "godown"] += n
    return out
