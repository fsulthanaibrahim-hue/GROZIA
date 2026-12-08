"""Owner-only administration: business settings and the audit log (read-only; there is no edit or delete route, and a
database trigger refuses UPDATE / DELETE on audit_log for everyone)."""
import csv
import io
from datetime import date, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from html import escape
from pydantic import BaseModel, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_any_page, require_role
from app.db.session import get_db
from app.services import audit, finance, settings
from app.services import email as mailer
from app.services.audit import MODULES, module_for
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()


class EmailTestIn(BaseModel):
    to: str

    @field_validator("to")
    @classmethod
    def _to(cls, v: str) -> str:
        v = v.strip().lower()
        if len(v) > 254 or not mailer.EMAIL_RE.match(v):
            raise ValueError("Enter a valid email address to send the test to")
        return v


OWNER = require_role(["Owner"])
A = models.AuditLog


# ---------------------------------------------------------------------------- settings

@router.get("/api/settings")
def get_settings(db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    return settings.load(db)


# ---------------------------------------------------------------------------- email (SMTP) setup: Owner only
# The settings live only in the API environment (services/api/.env); these endpoints report and test them and never
# return or log the password.

def _last(db: Session, action: str) -> dict | None:
    """The last connection check / test email (kept in the audit log, so it survives restarts)."""
    a = db.query(A).filter(A.action == action).order_by(A.id.desc()).first()
    if a is None:
        return None
    return {**(a.new_value or {}), "at": a.created_at.isoformat() if a.created_at else None, "by": a.user_email}


def _status(db: Session) -> dict:
    s = mailer.admin_status()
    s["state"] = "not_configured" if not s["configured"] or s["problems"] else "complete"
    s["state_label"] = mailer.STATUS[s["state"]]
    s["last_check"], s["last_test"] = _last(db, "EMAIL_SMTP_CHECK"), _last(db, "EMAIL_TEST_SEND")
    return s


@router.get("/api/settings/email")
def email_status(db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    return _status(db)


@router.post("/api/settings/email/check")
async def email_check(db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    """Connect, encrypt and log in to the mail server as configured; nothing is sent."""
    result = await run_in_threadpool(mailer.check_connection)
    audit.record(db, user["sub"], "EMAIL_SMTP_CHECK", module="settings",
                 details="SMTP connection check: " + ("passed" if result["ok"] else f"{result['label']}: {result['error']}"),
                 new={"ok": result["ok"], "result": result["result"], "label": result["label"], "error": result["error"]})
    db.commit()
    return {**result, "status": _status(db)}


@router.post("/api/settings/email/test")
async def email_test(body: EmailTestIn, db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    """Send one real test message to an address the Owner types. "Test Email Sent" only when the mail server accepted
    it (whether it then reaches the inbox is up to the receiving mail system)."""
    shop = settings.shop_profile(db)
    name = shop.get("name") or "GROZIA"
    body_text = "If you are reading it, GROZIA can send customer emails (return updates and refunds) through your mail server."
    text = f"This is a test email from {name}.\n\n{body_text}"
    html = f"<p>This is a test email from <b>{escape(name)}</b>.</p><p>{body_text}</p>"
    try:
        message_id = await run_in_threadpool(mailer.send_email, body.to, f"{name}: test email", html, text)
    except mailer.EmailError as e:
        kind = e.kind if e.kind in ("connection", "tls", "auth") else "not_configured" if e.kind == "config" else "delivery"
        out = {"sent": False, "to": body.to, "result": kind, "label": mailer.STATUS[kind], "error": str(e), "message_id": None}
    else:
        out = {"sent": True, "to": body.to, "result": "sent", "label": mailer.STATUS["sent"], "error": None, "message_id": message_id}
    audit.record(db, user["sub"], "EMAIL_TEST_SEND", module="settings",
                 details=f"Test email to {body.to}: " + ("accepted by the mail server" if out["sent"] else f"{out['label']}: {out['error']}"),
                 new={k: out[k] for k in ("sent", "to", "result", "label", "error")})
    db.commit()
    out["message"] = (f"The mail server accepted the test email for {body.to}. Check that inbox (and its spam folder)."
                      if out["sent"] else f"Not sent ({out['label']}): {out['error']}")
    return {**out, "status": _status(db)}


@router.get("/api/settings/email/history")
def email_history(status: str | None = Query(default=None, pattern="^(pending|sending|sent|failed|skipped)$"),
                  p: PageParams | None = Depends(page_params), db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    """Every customer email GROZIA has recorded (newest first), with its return, so failed ones can be found and retried."""
    from app.services import return_emails
    from app.services.returns import return_number
    E, R = models.ReturnEmail, models.ReturnRequest
    q = db.query(E, R).join(R, R.id == E.return_request_id).order_by(E.id.desc())
    if status:
        q = q.filter(E.status == status)
    p = p or PageParams(page=1, page_size=25)
    rows, total, p = paginate(q, p)
    items = []
    for e, r in rows:
        items.append({"id": e.id, "kind": e.kind, "label": return_emails.KIND_LABEL[e.kind], "recipient": e.recipient,
                      "status": e.status, "status_label": return_emails.STATUS_LABEL[e.status], "attempts": e.attempts,
                      "retry_count": e.retry_count, "error": e.last_error, "created_at": e.created_at.isoformat(),
                      "last_attempt_at": e.last_attempt_at.isoformat() if e.last_attempt_at else None,
                      "sent_at": e.sent_at.isoformat() if e.sent_at else None,
                      "return_id": r.id, "return_number": return_number(r.id), "product": r.product_name,
                      **return_emails.recipient_info(r, e),
                      "can_retry": e.status in ("failed", "skipped") or return_emails.is_stuck(e)})
    counts = dict(db.query(E.status, func.count(E.id)).group_by(E.status).all())
    return envelope(items, total, p, counts=counts)


@router.put("/api/settings/{section}")
def put_settings(section: str, body: dict = Body(...), db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    return settings.save(db, section, body, user["sub"], user.get("uid"))


@router.get("/api/settings/product-defaults")
def product_defaults(db: Session = Depends(get_db), user: dict = Depends(require_any_page(["products"]))):
    """The GST slab suggested for a new product (Settings > Tax); the product form can change it."""
    return {"default_gst_rate": settings.load(db)["tax"].get("default_gst_rate")}


# ---------------------------------------------------------------------------- audit log

def _naive_utc(d):
    return d.astimezone(timezone.utc).replace(tzinfo=None)


def _filtered(db: Session, user: str, module: str | None, action: str | None, search: str,
              date_from: date | None, date_to: date | None, entity_type: str | None, entity_id: str | None):
    q = db.query(A)
    if user.strip():
        q = q.filter(A.user_email.ilike(f"%{user.strip()}%"))
    if module:
        q = q.filter(A.module == module)
    if action:
        q = q.filter(A.action == action)
    if search.strip():
        q = q.filter(or_(A.details.ilike(f"%{search.strip()}%"), A.reason.ilike(f"%{search.strip()}%")))
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="The start date is after the end date")
    if date_from:
        q = q.filter(A.created_at >= _naive_utc(finance.day_start(date_from)))  # shop days (IST); stored as UTC
    if date_to:
        q = q.filter(A.created_at < _naive_utc(finance.bounds(date_to, date_to)[1]))
    if entity_type:
        q = q.filter(A.entity_type == entity_type)
    if entity_id:
        q = q.filter(A.entity_id == entity_id)
    return q.order_by(A.id.desc())


def _row(a: models.AuditLog) -> dict:
    return {"id": a.id, "at": a.created_at.isoformat() + "Z" if a.created_at else None, "user_id": a.user_id,
            "user": a.user_email, "role": a.role, "module": a.module or module_for(a.action), "action": a.action,
            "details": a.details, "entity_type": a.entity_type, "entity_id": a.entity_id, "old": a.old_value,
            "new": a.new_value, "reason": a.reason}


def _params(user: str = "", module: str | None = Query(default=None, max_length=30), action: str | None = Query(default=None, max_length=60),
            search: str = Query(default="", max_length=100), date_from: date | None = None, date_to: date | None = None,
            entity_type: str | None = Query(default=None, max_length=40), entity_id: str | None = Query(default=None, max_length=40)):
    return dict(user=user, module=module, action=action, search=search, date_from=date_from, date_to=date_to,
                entity_type=entity_type, entity_id=entity_id)


@router.get("/api/audit-logs")
def audit_logs(f: dict = Depends(_params), p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
               user: dict = Depends(OWNER)):
    q = _filtered(db, **f)
    if p is None:
        return [_row(a) for a in q.limit(100).all()]
    rows, total, p = paginate(q, p)
    return envelope([_row(a) for a in rows], total, p)


@router.get("/api/audit-logs/facets")
def audit_facets(db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    actions = [a for (a,) in db.query(A.action).distinct().order_by(A.action).all()]
    users = [u for (u,) in db.query(A.user_email).distinct().order_by(A.user_email).all()]
    used = {m for (m,) in db.query(A.module).distinct().all() if m}
    return {"modules": sorted(used | set(MODULES)), "actions": actions, "users": users,
            "total": db.query(func.count(A.id)).scalar()}


@router.get("/api/audit-logs/export")
def audit_export(f: dict = Depends(_params), db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    """CSV of the filtered entries (newest first, at most 20,000). The export itself is recorded."""
    rows = _filtered(db, **f).limit(20000).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "time (UTC)", "user", "role", "module", "action", "record", "details", "reason", "old value", "new value"])
    for a in rows:
        r = _row(a)
        w.writerow([r["id"], r["at"], r["user"], r["role"] or "", r["module"], r["action"],
                    f"{r['entity_type']} {r['entity_id']}" if r["entity_type"] else "", r["details"] or "", r["reason"] or "",
                    "" if r["old"] is None else r["old"], "" if r["new"] is None else r["new"]])
    db.add(models.AuditLog(user_email=user["sub"], action="EXPORT_AUDIT_LOG", module="audit",
                           details=f"{len(rows)} entries; filters: {({k: str(v) for k, v in f.items() if v})}"[:1000]))
    db.commit()
    return Response(content="﻿" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="grozia-audit-log-{finance.today_ist()}.csv"',
                             "Cache-Control": "no-store"})
