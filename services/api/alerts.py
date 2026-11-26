"""Alert rules, the rule engine and the Alerts API.

Rules are matched by trigger event. Every matching active rule for an event contributes to ONE
alert per occurrence: the highest priority wins and recipients are the union of the rules'
roles. New alert types only need a TRIGGERS entry and a raise_alert(...) call where the
event happens.
"""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

import finance
import models
from auth_guard import require_page, require_role
from billing import bill_number
from database import get_db
from pagination import PageParams, page_params, paginate, envelope
from notifications import current_user_id, notify
from schemas import AlertRuleIn

router = APIRouter()
ALERTS_PAGE = require_page("alerts")
APPROVER_ROLES = ["Owner", "Store Manager"]
PRIORITY_RANK = {"low": 0, "normal": 1, "high": 2, "urgent": 3}

# Trigger registry. Only triggers wired into the code are offered, so a rule can never be
# configured for an event that is not raised anywhere.
TRIGGERS: dict[str, dict] = {
    "return_request.created": {
        "label": "Cashier submits a product return request",
        "alert_type": "return_request",
        "conditions": {
            "min_refund_amount": {"label": "Only when the refund is at least (₹)", "type": "amount"},
            "reasons": {"label": "Only for these return reasons", "type": "reasons", "options": list(models.RETURN_REASONS)},
        },
    },
}


def validate_conditions(trigger: str, conditions: dict) -> dict:
    spec = TRIGGERS[trigger]["conditions"]
    clean: dict = {}
    for key, value in conditions.items():
        if key not in spec:
            raise HTTPException(status_code=422, detail=f"Condition '{key}' is not supported for this trigger")
        if value in (None, "", []):
            continue
        if spec[key]["type"] == "amount":
            try:
                amount = Decimal(str(value))
            except InvalidOperation:
                raise HTTPException(status_code=422, detail="Minimum refund must be a number")
            if amount < 0 or amount != amount.quantize(Decimal("0.01")):
                raise HTTPException(status_code=422, detail="Minimum refund must be 0 or more with up to 2 decimals")
            clean[key] = float(amount)
        elif spec[key]["type"] == "reasons":
            if not isinstance(value, list) or any(v not in spec[key]["options"] for v in value):
                raise HTTPException(status_code=422, detail="Unknown return reason in the rule")
            clean[key] = sorted(set(value))
    return clean


def conditions_match(conditions: dict, ctx: dict) -> bool:
    if "min_refund_amount" in conditions and Decimal(str(ctx.get("refund_amount", 0))) < Decimal(str(conditions["min_refund_amount"])):
        return False
    if "reasons" in conditions and ctx.get("reason") not in conditions["reasons"]:
        return False
    return True


def raise_alert(db: Session, event: str, ctx: dict, *, title: str, message: str, entity_type: str, entity_id: int,
                bill_id: int | None, created_by: int) -> models.Alert | None:
    """Evaluate the rules for an event and create the alert + recipients + notifications (caller commits)."""
    if event not in TRIGGERS:
        raise ValueError(f"Unknown trigger {event}")
    rules = (db.query(models.AlertRule)
             .filter(models.AlertRule.trigger_event == event, models.AlertRule.is_active.is_(True))
             .order_by(models.AlertRule.id).all())
    matched = [r for r in rules if conditions_match(r.conditions or {}, ctx)]
    if not matched:
        return None
    top = max(matched, key=lambda r: PRIORITY_RANK[r.priority])
    roles = sorted({role for r in matched for role in r.recipient_roles})
    recipients = [uid for (uid,) in db.query(models.User.id).filter(models.User.role.in_(roles), models.User.id != created_by).all()]
    alert = models.Alert(rule_id=top.id, alert_type=TRIGGERS[event]["alert_type"], title=title, message=message,
                         priority=top.priority, status="pending_action", entity_type=entity_type, entity_id=entity_id,
                         bill_id=bill_id, created_by=created_by)
    db.add(alert)
    db.flush()
    for uid in recipients:
        db.add(models.AlertRecipient(alert_id=alert.id, user_id=uid))
    notify(db, recipients, kind="alert", title=title, body=message, priority=top.priority,
           alert_id=alert.id, return_request_id=entity_id if entity_type == "return_request" else None)
    return alert


def alert_recipients(db: Session, alert_id: int) -> list[int]:
    return [uid for (uid,) in db.query(models.AlertRecipient.user_id).filter(models.AlertRecipient.alert_id == alert_id).all()]


# ============================================================================ alerts API

def serialize_alert(a: models.Alert, read_at, cashier: str | None, request_status: str | None) -> dict:
    return {
        "id": a.id, "title": a.title, "message": a.message, "alert_type": a.alert_type, "priority": a.priority,
        "status": a.status, "resolution": a.resolution, "created_at": a.created_at.isoformat(),
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
        "read": read_at is not None, "entity_type": a.entity_type, "entity_id": a.entity_id,
        "bill_id": a.bill_id, "bill_number": bill_number(a.bill_id) if a.bill_id else None,
        "cashier": cashier, "request_status": request_status,
    }


def my_alerts_query(db: Session, uid: int):
    A, R = models.Alert, models.AlertRecipient
    return (db.query(A, R.read_at)
            .join(R, (R.alert_id == A.id) & (R.user_id == uid)))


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
    }


@router.get("/api/alerts")
def list_alerts(
    search: str = "", alert_type: str | None = None,
    priority: str | None = Query(default=None, pattern="^(low|normal|high|urgent)$"),
    status: str | None = Query(default=None, pattern="^(pending_action|awaiting_information|resolved)$"),
    unread: bool = False, date_from: date | None = None, date_to: date | None = None,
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
    db.query(models.Notification).filter(models.Notification.user_id == uid, models.Notification.kind == "alert",
                                         models.Notification.read_at.is_(None)).update({models.Notification.read_at: now},
                                                                                     synchronize_session=False)
    db.commit()
    return {"marked": n}


# ============================================================================ rules API

def serialize_rule(r: models.AlertRule, usage: int = 0) -> dict:
    return {
        "id": r.id, "name": r.name, "description": r.description, "trigger_event": r.trigger_event,
        "trigger_label": TRIGGERS.get(r.trigger_event, {}).get("label", r.trigger_event), "alert_type": r.alert_type,
        "conditions": r.conditions or {}, "priority": r.priority, "recipient_roles": r.recipient_roles,
        "is_active": r.is_active, "is_system": r.is_system, "alerts_raised": usage,
        "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


@router.get("/api/alert-rules/triggers")
def list_triggers(user: dict = Depends(ALERTS_PAGE)):
    return [{"event": k, "label": v["label"], "alert_type": v["alert_type"], "conditions": v["conditions"]} for k, v in TRIGGERS.items()]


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


def _apply_rule(r: models.AlertRule, body: AlertRuleIn) -> None:
    if body.trigger_event not in TRIGGERS:
        raise HTTPException(status_code=422, detail="Unknown trigger event")
    r.name, r.description, r.trigger_event = body.name, body.description or None, body.trigger_event
    r.alert_type = TRIGGERS[body.trigger_event]["alert_type"]
    r.conditions = validate_conditions(body.trigger_event, body.conditions)
    r.priority, r.recipient_roles, r.is_active = body.priority, sorted(set(body.recipient_roles)), body.is_active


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
