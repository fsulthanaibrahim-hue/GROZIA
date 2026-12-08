"""Product return requests: cashier submits, Manager/Owner decide, cashier pays the refund.

Status flow
  pending_approval --approve--> approved --refund paid--> completed
  pending_approval --reject--> rejected
  pending_approval --request info--> awaiting_information --cashier responds--> pending_approval
  awaiting_information --approve/reject--> approved / rejected
  pending_approval / awaiting_information / approved --cancel (reason required)--> cancelled
      (customer changed their mind; by the cashier who asked, or the Manager/Owner)
  completed --> cannot be cancelled: the refund was paid and the stock returned; nothing is reversed silently

Approval is the only step that changes billing data (bill_items.returned_quantity) and it runs
in one transaction with row locks, so two approvers can never process the same request twice
and a bill line can never be over-returned (also guarded by a CHECK constraint). The refund
counts in the Accountant module on the date it is paid (refunded_at).

Stock: when the refund is paid (completed), resellable units go back into the stock of a counted
product (stock.return_movement); damaged units are not restocked.

Cancelling never touches money or stock (neither has moved before completion). Cancelling an approved return
gives its units back to the bill line (bill_items.returned_quantity) in the same locked transaction.
"""

from decimal import Decimal

from fastapi import Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.services.alerts import APPROVER_ROLES, alert_recipients
from app.services.billing import allocate_bill_discount, bill_number, money
from app.services.customers import contact
from app.services.notifications import current_user_id, notify
from app.services import email as mailer
from app.services import return_emails

OPEN = ("pending_approval", "awaiting_information")


CANCELLABLE = OPEN + ("approved",)  # the refund has not been paid yet


DONE_REFUND = ("approved", "completed")


CONDITION_LABEL = {"unopened": "Unopened", "opened": "Opened", "damaged": "Damaged", "defective": "Defective",
                   "resellable": "Unopened (resellable)"}


REASON_LABEL = {"damaged": "Damaged", "defective": "Defective", "expired": "Expired", "wrong_item": "Wrong item",
                "quality": "Quality issue", "not_needed": "Customer changed mind", "other": "Other"}


def return_number(rid: int) -> str:
    return f"RR-{rid:06d}"


def user_pages(db: Session, uid: int) -> set[str]:
    return {p for (p,) in db.query(models.UserPage.page).filter(models.UserPage.user_id == uid).all()}


def is_approver(db: Session, user: dict, uid: int) -> bool:
    return user.get("role") in APPROVER_ROLES and "alerts" in user_pages(db, uid)


def can_edit_return_customer(db: Session, user: dict, uid: int) -> bool:
    """Contact details of a bill's customer can be edited from the returns workflow by whoever handles returns:
    users with the returns page (cashiers) and the Manager/Owner who review them. The credit limit is not editable here."""
    return "returns" in user_pages(db, uid) or is_approver(db, user, uid)


def require_approver(db: Session = Depends(get_db), user: dict = Depends(get_current_user)) -> dict:
    uid = current_user_id(db, user)
    if not is_approver(db, user, uid):
        raise HTTPException(status_code=403, detail="Only the Manager or Owner can review return requests")
    return user


# ---------------------------------------------------------------------------- amounts

def line_figures(db: Session, item: models.BillItem, exclude_request_id: int | None = None) -> dict:
    """What was paid for a bill line, how much is already refunded/returned and how much is still returnable."""
    bill = item.bill
    items = sorted(bill.items, key=lambda i: i.id)
    shares = allocate_bill_discount([i.line_total for i in items], bill.bill_discount)
    share = shares[[i.id for i in items].index(item.id)]
    R = models.ReturnRequest
    refunded, refunded_tax = (db.query(func.coalesce(func.sum(R.refund_amount), 0), func.coalesce(func.sum(R.refund_tax), 0))
                              .filter(R.bill_item_id == item.id, R.status.in_(DONE_REFUND)).one())
    pending_q = db.query(func.coalesce(func.sum(R.quantity), 0)).filter(R.bill_item_id == item.id, R.status.in_(OPEN))
    if exclude_request_id:
        pending_q = pending_q.filter(R.id != exclude_request_id)
    pending = int(pending_q.scalar())
    return {
        "net_paid": money(item.line_total - share),  # after item and bill discounts, incl. GST
        "tax": money(item.tax_amount or 0),
        "refunded": money(refunded),
        "refunded_tax": money(refunded_tax),
        "returned": item.returned_quantity,
        "pending": pending,
        "returnable": item.quantity - item.returned_quantity - pending,
    }


def refund_for(item: models.BillItem, qty: int, f: dict) -> tuple[Decimal, Decimal]:
    """Refund for qty units. Returning the last units refunds exactly what is left, so a line is never over-refunded."""
    if f["returned"] + qty >= item.quantity:
        return f["net_paid"] - f["refunded"], f["tax"] - f["refunded_tax"]
    return money(f["net_paid"] * qty / item.quantity), money(f["tax"] * qty / item.quantity)


# ---------------------------------------------------------------------------- serialization

def serialize(db: Session, r: models.ReturnRequest, viewer: dict | None = None, viewer_id: int | None = None) -> dict:
    bill = r.bill
    item = r.bill_item
    users = dict(db.query(models.User.id, models.User.email).filter(
        models.User.id.in_({x for x in (r.requested_by, r.decided_by, r.refunded_by, r.cancelled_by) if x})).all())
    requester_role = db.query(models.User.role).filter(models.User.id == r.requested_by).scalar()
    alert = (db.query(models.Alert).filter(models.Alert.entity_type == "return_request", models.Alert.entity_id == r.id)
             .order_by(models.Alert.id.desc()).first())
    actions = (db.query(models.AlertAction, models.User.email)
               .join(models.User, models.User.id == models.AlertAction.actor_id)
               .filter(models.AlertAction.return_request_id == r.id).order_by(models.AlertAction.id).all())
    returned_before = item.returned_quantity - (r.quantity if r.status in DONE_REFUND else 0)
    data = {
        "id": r.id, "number": return_number(r.id), "status": r.status,
        "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        "reason": r.reason, "reason_label": REASON_LABEL.get(r.reason, r.reason), "description": r.description,
        "item_condition": r.item_condition, "condition_label": CONDITION_LABEL.get(r.item_condition, r.item_condition),
        "restock": r.item_condition in models.RESTOCKABLE_CONDITIONS, "requested_refund_method": r.requested_refund_method,
        "cashier": {"id": r.requested_by, "email": users.get(r.requested_by), "role": requester_role},
        "customer": contact(bill.customer),
        "bill": {"id": bill.id, "number": bill_number(bill.id), "created_at": bill.created_at.isoformat(),
                 "payment_method": bill.payment_method, "total": float(bill.total)},
        "product": {"id": r.product_id, "name": r.product_name, "unit_price": float(r.unit_price),
                    "purchased_quantity": r.purchased_quantity, "previously_returned": max(0, returned_before),
                    "requested_quantity": r.quantity},
        "refund_amount": float(r.refund_amount), "refund_tax": float(r.refund_tax),
        "decision": {"by": users.get(r.decided_by), "at": r.decided_at.isoformat() if r.decided_at else None,
                     "remarks": r.decision_remarks} if r.decided_by else None,
        "refund": {"method": r.refund_method, "reference": r.refund_reference, "by": users.get(r.refunded_by),
                   "at": r.refunded_at.isoformat() if r.refunded_at else None} if r.refunded_at else None,
        "cancellation": {"by": users.get(r.cancelled_by), "at": r.cancelled_at.isoformat() if r.cancelled_at else None,
                         "reason": r.cancel_reason} if r.cancelled_at else None,
        "alert": {"id": alert.id, "priority": alert.priority, "status": alert.status} if alert else None,
        "actions": [{"id": a.id, "action_type": a.action_type, "by": email, "role": a.actor_role, "remarks": a.remarks,
                     "previous_status": a.previous_status, "new_status": a.new_status, "at": a.created_at.isoformat(),
                     "alert_id": a.alert_id} for a, email in actions],
    }
    if viewer is not None and viewer_id is not None:
        approver = is_approver(db, viewer, viewer_id)
        mine = r.requested_by == viewer_id
        data["can"] = {
            "decide": approver and not mine and r.status in OPEN,
            "request_info": approver and not mine and r.status == "pending_approval",
            "respond": mine and r.status == "awaiting_information",
            "complete": (mine or approver) and r.status == "approved",
            "cancel": (approver and r.status in CANCELLABLE) or (mine and r.status in OPEN),  # cashiers: before a decision
            "edit_customer": can_edit_return_customer(db, viewer, viewer_id),
        }
        # the customer's emails about this return: what was sent, when, and why not (staff who handle returns retry)
        data["customer_email"] = return_emails.recipient_for(r)
        data["emails"] = return_emails.serialize(db, r, can_retry=data["can"]["edit_customer"])
        data["email_setup"] = mailer.public_status()
    return data


def log_action(db: Session, r: models.ReturnRequest, user: dict, uid: int, action: str, prev: str | None, remarks: str | None) -> None:
    alert_id = (db.query(models.Alert.id).filter(models.Alert.entity_type == "return_request", models.Alert.entity_id == r.id)
                .order_by(models.Alert.id.desc()).limit(1).scalar())
    db.add(models.AlertAction(alert_id=alert_id, return_request_id=r.id, action_type=action, actor_id=uid,
                              actor_role=user.get("role", ""), remarks=remarks, previous_status=prev, new_status=r.status))


def locked_request(db: Session, request_id: int) -> models.ReturnRequest:
    r = db.query(models.ReturnRequest).filter(models.ReturnRequest.id == request_id).with_for_update().first()
    if r is None:
        raise HTTPException(status_code=404, detail="Return request not found")
    return r


def update_alert(db: Session, r: models.ReturnRequest, *, status: str, resolution: str | None = None,
                 mark_unread_for_recipients: bool = False) -> models.Alert | None:
    alert = (db.query(models.Alert).filter(models.Alert.entity_type == "return_request", models.Alert.entity_id == r.id)
             .order_by(models.Alert.id.desc()).with_for_update().first())
    if alert is None:
        return None
    alert.status = status
    if resolution:
        alert.resolution, alert.resolved_at = resolution, models.utcnow()
    if mark_unread_for_recipients:
        db.query(models.AlertRecipient).filter(models.AlertRecipient.alert_id == alert.id).update(
            {models.AlertRecipient.read_at: None}, synchronize_session=False)
    return alert


# ---------------------------------------------------------------------------- Manager / Owner decisions

def _decide(db: Session, user: dict, request_id: int, action: str, remarks: str | None) -> dict:
    uid = current_user_id(db, user)
    r = locked_request(db, request_id)
    if r.requested_by == uid:
        raise HTTPException(status_code=403, detail="You cannot decide on your own return request")
    allowed = {"approved": OPEN, "rejected": OPEN, "info_requested": ("pending_approval",)}[action]
    if r.status not in allowed:
        who = db.query(models.User.email).filter(models.User.id == r.decided_by).scalar() if r.decided_by else None
        raise HTTPException(status_code=409, detail=f"This request is already {r.status.replace('_', ' ')}"
                                                    + (f" (by {who})" if who and r.status in ("approved", "rejected") else ""))
    prev = r.status
    now = models.utcnow()
    if action == "approved":
        item = db.query(models.BillItem).filter(models.BillItem.id == r.bill_item_id).with_for_update().first()
        f = line_figures(db, item, exclude_request_id=r.id)
        if item.returned_quantity + r.quantity > item.quantity:
            raise HTTPException(status_code=409, detail=f"Only {item.quantity - item.returned_quantity} unit(s) can still be returned on this line")
        r.refund_amount, r.refund_tax = refund_for(item, r.quantity, f)
        item.returned_quantity += r.quantity  # the billing record of the return; CHECK guards against over-returns
        # the method the cashier proposed; else the bill's own (a split bill is refunded in cash unless proposed otherwise)
        r.refund_method = r.requested_refund_method or (r.bill.payment_method if r.bill.payment_method in ("cash", "card", "upi") else "cash")
        r.status = "approved"
        update_alert(db, r, status="resolved", resolution="approved")
    elif action == "rejected":
        r.status = "rejected"
        update_alert(db, r, status="resolved", resolution="rejected")
    else:
        r.status = "awaiting_information"
        update_alert(db, r, status="awaiting_information")
    if action in ("approved", "rejected"):
        r.decided_by, r.decided_at = uid, now
    r.decision_remarks = remarks or r.decision_remarks
    r.updated_at = now
    if action in ("approved", "rejected"):  # the customer's email, recorded with the decision; sent after the commit
        return_emails.queue(db, r, action)
    log_action(db, r, user, uid, action, prev, remarks)

    label = {"approved": "approved", "rejected": "rejected", "info_requested": "needs more information"}[action]
    notify(db, [r.requested_by], kind="return_update", title=f"Return {return_number(r.id)} {label}",
           body=(remarks or "")[:500] or None,
           priority="high" if action == "info_requested" else "normal", return_request_id=r.id)
    alert_id = (db.query(models.Alert.id).filter(models.Alert.entity_type == "return_request", models.Alert.entity_id == r.id)
                .order_by(models.Alert.id.desc()).limit(1).scalar())
    if alert_id:  # tell the other reviewers so nobody processes it again
        others = [u for u in alert_recipients(db, alert_id) if u != uid]
        notify(db, others, kind="alert_update", title=f"{return_number(r.id)} {label} by {user['sub']}",
               alert_id=alert_id, return_request_id=r.id)
    db.add(models.AuditLog(user_email=user["sub"], action=f"RETURN_{action.upper()}",
                           details=f"{return_number(r.id)}: {prev} -> {r.status}. {remarks or ''}".strip()))
    db.commit()
    return serialize(db, r, user, uid)
