"""Customer emails about returns: the record, the send, the retry.

1. queue() runs inside the same transaction as the status change it reports (the return saved, approved, rejected, or
   the refund paid). It writes one return_emails row per (return, kind); the unique constraint makes a repeat a no-op,
   so a second submission, approval call, refund or a page refresh can never send another email.
2. After that transaction commits, deliver_pending() sends what is pending (as a background task after the response),
   so the email reflects saved data and a mail failure can never roll back the return, the decision or the refund.
3. Each send first claims its row (pending/failed/skipped -> sending, in one UPDATE), so two workers or two Retry
   clicks cannot send the same email twice. "sent" is recorded only after the SMTP server accepted the message.
4. A failure is stored with its reason; staff can fix the address and press Retry (retry()).
"""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import or_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import models
from app.db.session import SessionLocal
from app.services import email as mailer
from app.services.billing import bill_number
from app.services.email_templates import build
from app.services.settings import shop_profile

KIND_LABEL = {"submitted": "Return request submitted", "approved": "Return approved", "rejected": "Return rejected",
              "refund_completed": "Refund completed", "cancelled": "Return cancelled"}

STATUS_LABEL = {"pending": "Waiting to send", "sending": "Sending", "sent": "Sent", "failed": "Failed",
                "skipped": "Not sent: no email address"}

NO_ADDRESS = "Not sent: the customer has no email address. Add one, then retry."

STALE = timedelta(minutes=5)  # a "sending" row older than this was interrupted (e.g. the API restarted) and may be retried


def is_stuck(e: models.ReturnEmail) -> bool:
    """An attempt that never finished, or a pending email whose background send never ran (e.g. the API restarted)."""
    cutoff = models.utcnow() - STALE
    return ((e.status == "sending" and e.last_attempt_at is not None and e.last_attempt_at < cutoff)
            or (e.status == "pending" and e.created_at < cutoff))


def recipient_for(r: models.ReturnRequest) -> str | None:
    """The address given on the return, else the customer record's email."""
    return r.customer_email or (r.bill.customer.email if r.bill and r.bill.customer else None)


def recipient_info(r: models.ReturnRequest, e: models.ReturnEmail) -> dict:
    """Whose email this is, for the history: the customer on the return's bill. Flags an address that is also the
    shop's own sending account (allowed only because it is saved as that customer's email; worth a second look)."""
    c = r.bill.customer if r.bill else None
    cfg = mailer.smtp_config()
    own = {a.lower() for a in (cfg.from_email, cfg.username) if a}
    return {"customer_id": c.id if c else None, "customer_name": c.name if c else None,
            "recipient_is_shop_account": bool(e.recipient and e.recipient.lower() in own)}


def queue(db: Session, r: models.ReturnRequest, kind: str) -> None:
    """Record that this email is due (call before the transaction commits). Idempotent per (return, kind)."""
    to = recipient_for(r)
    db.execute(insert(models.ReturnEmail).values(
        return_request_id=r.id, kind=kind, recipient=to, status="pending" if to else "skipped",
        last_error=None if to else NO_ADDRESS, attempts=0, retry_count=0, created_at=models.utcnow(),
    ).on_conflict_do_nothing(constraint="uq_return_emails_request_kind"))


def facts(r: models.ReturnRequest) -> dict:
    """The saved facts an email reports."""
    from app.services.returns import REASON_LABEL, return_number  # late import: returns imports this module
    c = r.bill.customer if r.bill else None
    return {"number": return_number(r.id), "bill_number": bill_number(r.bill_id), "customer_name": (c.name if c else None) or "Customer",
            "product": r.product_name, "quantity": r.quantity, "reason": REASON_LABEL.get(r.reason, r.reason),
            "description": r.description, "created_at": r.created_at, "status": r.status, "decided_at": r.decided_at,
            "remarks": r.decision_remarks, "refund_amount": r.refund_amount, "refund_method": r.refund_method,
            "refund_reference": r.refund_reference, "refunded_at": r.refunded_at,
            "cancelled_at": r.cancelled_at, "cancel_reason": r.cancel_reason}


def _claim(db: Session, email_id: int, allow: tuple[str, ...]) -> bool:
    """Atomically take the row for one send attempt. False if another worker has it or it was already sent."""
    E = models.ReturnEmail
    now = models.utcnow()
    res = db.execute(update(E).where(E.id == email_id, or_(E.status.in_(allow),
                                                         (E.status == "sending") & (E.last_attempt_at < now - STALE)))
                     .values(status="sending", attempts=E.attempts + 1, last_attempt_at=now).returning(E.id))
    claimed = res.first() is not None
    db.commit()
    return claimed


def _send_one(db: Session, email_id: int, allow: tuple[str, ...] = ("pending",)) -> None:
    if not _claim(db, email_id, allow):
        return
    e = db.get(models.ReturnEmail, email_id)
    db.refresh(e)
    r = db.get(models.ReturnRequest, e.return_request_id)
    if not e.recipient:
        e.status, e.last_error = "skipped", NO_ADDRESS
        db.commit()
        return
    try:
        subject, html, text = build(e.kind, facts(r), shop_profile(db))
        message_id = mailer.send_email(e.recipient, subject, html, text)
    except mailer.EmailError as err:
        e.status, e.last_error = "failed", str(err)[:500]
    except Exception as err:  # noqa: BLE001 - whatever happens, the row must not stay "sending"
        e.status, e.last_error = "failed", f"Unexpected error while sending: {type(err).__name__}: {err}"[:500]
    else:
        e.status, e.sent_at, e.smtp_message_id, e.last_error = "sent", models.utcnow(), message_id[:250], None
    db.commit()


def deliver_pending(return_ids: list[int]) -> None:
    """Send every pending email of these returns. Runs after the response, in its own session; never raises."""
    db = SessionLocal()
    try:
        E = models.ReturnEmail
        ids = [i for (i,) in db.query(E.id).filter(E.return_request_id.in_(return_ids), E.status == "pending").order_by(E.id).all()]
        db.rollback()
        for i in ids:
            try:
                _send_one(db, i)
            except Exception:  # noqa: BLE001 - e.g. the database dropped; the row stays retryable
                db.rollback()
    finally:
        db.close()


def retry(db: Session, r: models.ReturnRequest, email_id: int, new_address: str | None) -> None:
    """Staff asked to send a failed or skipped email again (optionally to a corrected address). Sends now."""
    E = models.ReturnEmail
    e = db.query(E).filter(E.id == email_id, E.return_request_id == r.id).with_for_update().first()
    if e is None:
        raise HTTPException(status_code=404, detail="Email not found")
    if e.status == "sent":
        raise HTTPException(status_code=409, detail="This email was already sent; it is not sent twice.")
    if e.status in ("sending", "pending") and not is_stuck(e):
        raise HTTPException(status_code=409, detail="This email is being sent right now. Refresh in a moment.")
    missing = mailer.missing_settings()
    if missing:  # nothing could be delivered: say so, and keep the attempt count honest
        saved = ""
        if new_address and new_address != e.recipient:  # a corrected address is still kept for the retry later
            e.recipient = new_address
            if e.status == "skipped":
                e.status, e.last_error = "failed", "Not sent yet: email is not set up on the server."
            db.commit()
            saved = f"The address {new_address} was saved. "
        raise HTTPException(status_code=503, detail=f"{saved}Email is not set up on the server ({', '.join(missing)} missing), so "
                                                    "it cannot be sent yet. The Owner can see what is needed in Settings > Email.")
    if new_address:
        e.recipient = new_address
    elif not e.recipient:
        e.recipient = recipient_for(r)
    if not e.recipient:
        raise HTTPException(status_code=422, detail="Add the customer's email address first.")
    e.retry_count += 1
    if e.status == "skipped":
        e.status = "failed"  # claimable below
    db.commit()
    _send_one(db, e.id, allow=("failed", "skipped", "pending"))


def serialize(db: Session, r: models.ReturnRequest, can_retry: bool) -> list[dict]:
    E = models.ReturnEmail
    rows = db.query(E).filter(E.return_request_id == r.id).order_by(E.id).all()
    out = []
    for e in rows:
        stuck = is_stuck(e)
        out.append({"id": e.id, "kind": e.kind, "label": KIND_LABEL[e.kind], "recipient": e.recipient, "status": e.status,
                    "status_label": STATUS_LABEL[e.status], "attempts": e.attempts, "retry_count": e.retry_count,
                    "error": e.last_error, "created_at": e.created_at.isoformat(),
                    "last_attempt_at": e.last_attempt_at.isoformat() if e.last_attempt_at else None,
                    "sent_at": e.sent_at.isoformat() if e.sent_at else None,
                    "can_retry": can_retry and (e.status in ("failed", "skipped") or stuck), **recipient_info(r, e)})
    return out
