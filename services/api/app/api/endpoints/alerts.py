"""HTTP routes for alerts; the logic they call lives in app.services.alerts."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_role
from app.db.session import get_db
from app.schemas import AlertRuleIn
from app.services import expiry_alerts, finance
from app.services.alerts import ALERTS_PAGE, TRIGGERS, _apply_rule, my_alerts_query, serialize_alert, serialize_rule
from app.services.notifications import current_user_id
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()


@router.get("/api/alerts/summary")
def alerts_summary(db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE)):
    uid = current_user_id(db, user)
    A, R = models.Alert, models.AlertRecipient
    base = db.query(A).join(R, (R.alert_id == A.id) & (R.user_id == uid))
    return {
        "total": base.count(),
        "unread": base.filter(R.read_at.is_(None)).count(),
        "pending_action": base.filter(A.status != "resolved").count(),
        "approved": base.filter(A.resolution == "approved").count(),
        "rejected": base.filter(A.resolution == "rejected").count(),
        "urgent_open": base.filter(A.status != "resolved", A.priority.in_(["high", "urgent"])).count(),
        "expiry": expiry_alerts.open_counts(db, uid),
    }


@router.get("/api/alerts")
def list_alerts(
    search: str = "", alert_type: str | None = None,
    priority: str | None = Query(default=None, pattern="^(low|normal|high|urgent)$"),
    status: str | None = Query(default=None, pattern="^(pending_action|awaiting_information|resolved)$"),
    unread: bool = False, date_from: date | None = None, date_to: date | None = None,
    location: str | None = Query(default=None, pattern="^(store|godown)$"),
    level: str | None = Query(default=None, pattern="^(expiry_2_days|expiry_1_day|expires_today|expired)$"),
    limit: int = Query(default=100, ge=1, le=500),
    p: PageParams | None = Depends(page_params),
    db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE),
):
    uid = current_user_id(db, user)
    A, R = models.Alert, models.AlertRecipient
    q = my_alerts_query(db, uid).outerjoin(models.User, models.User.id == A.created_by)
    if alert_type:
        q = q.filter(A.alert_type == alert_type)
    if priority:
        q = q.filter(A.priority == priority)
    if status:
        q = q.filter(A.status == status)
    if unread:
        q = q.filter(R.read_at.is_(None))
    if location:
        q = q.filter(A.location_id == (models.STORE_ID if location == "store" else models.GODOWN_ID))
    if level:
        q = q.filter(A.alert_level == level)
    if date_from:
        q = q.filter(A.created_at >= finance.day_start(date_from))
    if date_to:
        q = q.filter(A.created_at < finance.day_start(date_to + timedelta(days=1)))
    term = search.strip()
    if term:
        import re
        num = re.fullmatch(r"(?i)(?:gz-?|#)?0*(\d{1,9})", term)
        conds = [A.title.ilike(f"%{term}%"), models.User.email.ilike(f"%{term}%")]
        if num:
            conds += [A.id == int(num.group(1)), A.bill_id == int(num.group(1)), A.entity_id == int(num.group(1))]
        q = q.filter(or_(*conds))
    q = q.order_by(A.created_at.desc(), A.id.desc())
    if p is None:
        rows, total = q.limit(limit).all(), None
    else:
        rows, total, p = paginate(q, p)
    alerts = [a for a, _ in rows]
    cashiers = dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_({a.created_by for a in alerts if a.created_by})).all()) if alerts else {}
    req_ids = [a.entity_id for a in alerts if a.entity_type == "return_request"]
    statuses = dict(db.query(models.ReturnRequest.id, models.ReturnRequest.status).filter(models.ReturnRequest.id.in_(req_ids)).all()) if req_ids else {}
    out = [serialize_alert(a, read_at, cashiers.get(a.created_by), statuses.get(a.entity_id)) for a, read_at in rows]
    return out if p is None else envelope(out, total, p)


# ---------------------------------------------------------------------------- expiry monitoring (Celery Beat)

EXPIRY_ADMIN = require_role(["Owner", "Store Manager"])


@router.get("/api/alerts/expiry-scan")
def expiry_scan_status(db: Session = Depends(get_db), user: dict = Depends(EXPIRY_ADMIN)):
    """The schedule and the last runs (Celery Beat / manual), so anyone responsible can see that it really ran."""
    from app.worker.celery_app import TIMEZONE, expiry_schedule, scan_time
    sched = expiry_schedule()
    h, m = scan_time()
    runs = expiry_alerts.recent_runs(db)
    last_beat = next((r for r in runs if r["trigger"] == "beat"), None)
    return {"timezone": TIMEZONE, "daily_at": f"{h:02d}:{m:02d}", "testing_interval_seconds": sched if isinstance(sched, float) else None,
            "window_days": expiry_alerts.WINDOW_DAYS, "last_scheduled_run": last_beat, "runs": runs}


@router.post("/api/alerts/expiry-scan")
def run_expiry_scan(db: Session = Depends(get_db), user: dict = Depends(EXPIRY_ADMIN)):
    """Run the expiry scan now (the same job Celery Beat runs every day). Safe to repeat: nothing is raised twice."""
    uid = current_user_id(db, user)
    out = expiry_alerts.run_job(db, "manual", actor_id=uid)
    out.pop("alert_ids", None)
    db.add(models.AuditLog(user_email=user["sub"], action="EXPIRY_SCAN_MANUAL",
                           details=f"{out['batches_checked']} batch(es) checked, {out['alerts_created']} new alert(s)"))
    db.commit()
    return out


@router.get("/api/alerts/{alert_id}")
def get_alert(alert_id: int, db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE)):
    uid = current_user_id(db, user)
    row = my_alerts_query(db, uid).filter(models.Alert.id == alert_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    a, read_at = row
    cashier = db.query(models.User.email).filter(models.User.id == a.created_by).scalar() if a.created_by else None
    status = db.query(models.ReturnRequest.status).filter(models.ReturnRequest.id == a.entity_id).scalar() if a.entity_type == "return_request" else None
    recipients = (db.query(models.User.email, models.User.role, models.AlertRecipient.read_at)
                  .join(models.AlertRecipient, models.AlertRecipient.user_id == models.User.id)
                  .filter(models.AlertRecipient.alert_id == a.id).all())
    rule = db.get(models.AlertRule, a.rule_id) if a.rule_id else None
    return {**serialize_alert(a, read_at, cashier, status),
            "rule": {"id": rule.id, "name": rule.name} if rule else None,
            "recipients": [{"email": e, "role": r, "read": ra is not None} for e, r, ra in recipients]}


@router.post("/api/alerts/{alert_id}/read")
def mark_alert_read(alert_id: int, db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE)):
    uid = current_user_id(db, user)
    rec = db.get(models.AlertRecipient, (alert_id, uid))
    if rec is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    if rec.read_at is None:
        rec.read_at = models.utcnow()
        # Reading the alert also clears its notification for this user.
        db.query(models.Notification).filter(models.Notification.user_id == uid, models.Notification.alert_id == alert_id,
                                             models.Notification.read_at.is_(None)).update({models.Notification.read_at: rec.read_at},
                                                                                         synchronize_session=False)
        db.commit()
    return {"id": alert_id, "read": True}


@router.post("/api/alerts/read-all")
def mark_all_alerts_read(db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE)):
    uid = current_user_id(db, user)
    now = models.utcnow()
    n = (db.query(models.AlertRecipient).filter(models.AlertRecipient.user_id == uid, models.AlertRecipient.read_at.is_(None))
         .update({models.AlertRecipient.read_at: now}, synchronize_session=False))
    db.query(models.Notification).filter(models.Notification.user_id == uid, models.Notification.kind.in_(("alert", "expiry_alert")),
                                         models.Notification.read_at.is_(None)).update({models.Notification.read_at: now},
                                                                                     synchronize_session=False)
    db.commit()
    return {"marked": n}


@router.get("/api/alert-rules/triggers")
def list_triggers(user: dict = Depends(ALERTS_PAGE)):
    return [{"event": k, "label": v["label"], "alert_type": v["alert_type"], "conditions": v["conditions"],
             "roles": v.get("roles")} for k, v in TRIGGERS.items()]


@router.get("/api/alert-rules")
def list_rules(p: PageParams | None = Depends(page_params), db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE)):
    q = db.query(models.AlertRule).order_by(models.AlertRule.id)
    if p is None:
        rows, total = q.all(), None
    else:
        rows, total, p = paginate(q, p)
    usage = dict(db.query(models.Alert.rule_id, func.count(models.Alert.id))
                 .filter(models.Alert.rule_id.in_([r.id for r in rows])).group_by(models.Alert.rule_id).all()) if rows else {}
    out = [serialize_rule(r, usage.get(r.id, 0)) for r in rows]
    return out if p is None else envelope(out, total, p)


@router.post("/api/alert-rules", status_code=201)
def create_rule(body: AlertRuleIn, db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE),
                _o: dict = Depends(require_role(["Owner"]))):
    r = models.AlertRule()
    _apply_rule(r, body)
    r.updated_by = current_user_id(db, user)
    db.add(r)
    db.flush()
    db.add(models.AuditLog(user_email=user["sub"], action="CREATE_ALERT_RULE", details=f"#{r.id} {r.name} ({r.trigger_event}, {r.priority})"))
    db.commit()
    return serialize_rule(r)


@router.put("/api/alert-rules/{rule_id}")
def update_rule(rule_id: int, body: AlertRuleIn, db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE),
                _o: dict = Depends(require_role(["Owner"]))):
    r = db.get(models.AlertRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    if r.is_system and body.trigger_event != r.trigger_event:
        raise HTTPException(status_code=422, detail="The trigger of the default rule cannot be changed")
    before = f"{r.priority}, active={r.is_active}, roles={r.recipient_roles}, conditions={r.conditions}"
    _apply_rule(r, body)
    r.updated_at, r.updated_by = models.utcnow(), current_user_id(db, user)
    db.add(models.AuditLog(user_email=user["sub"], action="UPDATE_ALERT_RULE",
                           details=f"#{r.id} {r.name}: {before} -> {r.priority}, active={r.is_active}, roles={r.recipient_roles}, conditions={r.conditions}"))
    db.commit()
    return serialize_rule(r)


@router.delete("/api/alert-rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: dict = Depends(ALERTS_PAGE),
                _o: dict = Depends(require_role(["Owner"]))):
    r = db.get(models.AlertRule, rule_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    if r.is_system:
        raise HTTPException(status_code=409, detail="The default rule cannot be deleted; turn it off instead")
    if db.query(models.Alert).filter(models.Alert.rule_id == r.id).first():
        raise HTTPException(status_code=409, detail="This rule has raised alerts, so it is kept for the history; turn it off instead")
    db.delete(r)
    db.add(models.AuditLog(user_email=user["sub"], action="DELETE_ALERT_RULE", details=f"#{rule_id} {r.name}"))
    db.commit()
    return {"message": "Rule deleted"}
