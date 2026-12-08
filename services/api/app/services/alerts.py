"""Alert rules, the rule engine and the Alerts API.

Rules are matched by trigger event. Every matching active rule for an event contributes to ONE
alert per occurrence: the highest priority wins and recipients are the union of the rules'
roles. New alert types only need a TRIGGERS entry and a raise_alert(...) call where the
event happens.
"""

from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_page
from app.schemas import AlertRuleIn
from app.services.billing import bill_number
from app.services.notifications import notify, staff_with

ALERTS_PAGE = require_page("alerts")


APPROVER_ROLES = ["Owner", "Store Manager"]


PRIORITY_RANK = {"low": 0, "normal": 1, "high": 2, "urgent": 3}


# Trigger registry. Only triggers wired into the code are offered, so a rule can never be
# configured for an event that is not raised anywhere.
TRIGGERS: dict[str, dict] = {
    "return_request.created": {
        "label": "Cashier submits a product return request",
        "alert_type": "return_request",
        # who may be told: the roles that approve returns (an Accountant or Cashier cannot act on the request)
        "roles": ["Owner", "Store Manager"],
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
    # Only people who can act on it: active, with the role, and with the Alerts page (where returns are approved).
    allowed = TRIGGERS[event].get("roles")
    roles = [r for r in roles if allowed is None or r in allowed]
    recipients = [uid for uid in staff_with(db, roles, "alerts") if uid != created_by]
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
        # expiry alerts (raised by the scheduled scan): the batch, its location and figures
        "alert_level": a.alert_level, "location": ("Store" if a.location_id == models.STORE_ID else "Godown") if a.location_id else None,
        "details": a.details, "link": (f"/products/{a.details['product_id']}?batch={a.details['batch_id']}"
                                       if a.alert_type == "expiry" and a.details else None),
    }


def my_alerts_query(db: Session, uid: int):
    A, R = models.Alert, models.AlertRecipient
    return (db.query(A, R.read_at)
            .join(R, (R.alert_id == A.id) & (R.user_id == uid)))


# ============================================================================ rules API

def serialize_rule(r: models.AlertRule, usage: int = 0) -> dict:
    return {
        "id": r.id, "name": r.name, "description": r.description, "trigger_event": r.trigger_event,
        "trigger_label": TRIGGERS.get(r.trigger_event, {}).get("label", r.trigger_event), "alert_type": r.alert_type,
        "conditions": r.conditions or {}, "priority": r.priority, "recipient_roles": r.recipient_roles,
        "is_active": r.is_active, "is_system": r.is_system, "alerts_raised": usage,
        "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


def _apply_rule(r: models.AlertRule, body: AlertRuleIn) -> None:
    if body.trigger_event not in TRIGGERS:
        raise HTTPException(status_code=422, detail="Unknown trigger event")
    r.name, r.description, r.trigger_event = body.name, body.description or None, body.trigger_event
    r.alert_type = TRIGGERS[body.trigger_event]["alert_type"]
    r.conditions = validate_conditions(body.trigger_event, body.conditions)
    allowed = TRIGGERS[body.trigger_event].get("roles")
    extra = sorted(set(body.recipient_roles) - set(allowed or body.recipient_roles))
    if extra:
        raise HTTPException(status_code=422, detail=f"{', '.join(extra)} cannot receive this alert: only {' and '.join(allowed)} "
                                                    "users can act on it.")
    r.priority, r.recipient_roles, r.is_active = body.priority, sorted(set(body.recipient_roles)), body.is_active
