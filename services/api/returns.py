"""Product return requests: cashier submits, Manager/Owner decide, cashier pays the refund.

Status flow
  pending_approval --approve--> approved --refund paid--> completed
  pending_approval --reject--> rejected
  pending_approval --request info--> awaiting_information --cashier responds--> pending_approval
  awaiting_information --approve/reject--> approved / rejected

Approval is the only step that changes billing data (bill_items.returned_quantity) and it runs
in one transaction with row locks, so two approvers can never process the same request twice
and a bill line can never be over-returned (also guarded by a CHECK constraint). The refund
counts in the Accountant module on the date it is paid (refunded_at).

Stock: when the refund is paid (completed), resellable units go back into the stock of a counted
product (stock.return_movement); damaged units are not restocked.
"""
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import models
import stock
from alerts import APPROVER_ROLES, alert_recipients, raise_alert
from auth_guard import get_current_user, require_page
from billing import allocate_bill_discount, bill_number, money
from database import get_db
from pagination import PageParams, page_params, paginate, envelope
from notifications import current_user_id, notify
from schemas import CompleteReturnIn, RemarksIn, RequiredTextIn, ReturnRequestIn

router = APIRouter(prefix="/api/returns")
OPEN = ("pending_approval", "awaiting_information")
DONE_REFUND = ("approved", "completed")
REASON_LABEL = {"damaged": "Damaged", "defective": "Defective", "expired": "Expired", "wrong_item": "Wrong item",
                "quality": "Quality issue", "not_needed": "Customer changed mind", "other": "Other"}


def return_number(rid: int) -> str:
    return f"RR-{rid:06d}"


def user_pages(db: Session, uid: int) -> set[str]:
    return {p for (p,) in db.query(models.UserPage.page).filter(models.UserPage.user_id == uid).all()}


def is_approver(db: Session, user: dict, uid: int) -> bool:
    return user.get("role") in APPROVER_ROLES and "alerts" in user_pages(db, uid)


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
        models.User.id.in_({x for x in (r.requested_by, r.decided_by, r.refunded_by) if x})).all())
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
        "item_condition": r.item_condition,
        "cashier": {"id": r.requested_by, "email": users.get(r.requested_by), "role": requester_role},
        "customer": {"name": bill.customer.name, "phone": bill.customer.phone} if bill.customer else None,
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
        }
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


# ---------------------------------------------------------------------------- cashier: look up a bill

@router.get("/bills/{bill_id}")
def returnable_lines(bill_id: int, db: Session = Depends(get_db), user: dict = Depends(require_page("returns"))):
    bill = db.get(models.Bill, bill_id)
    if bill is None or bill.payment_status != "paid":
        raise HTTPException(status_code=404, detail="Bill not found")
    lines = []
    for item in sorted(bill.items, key=lambda i: i.id):
        f = line_figures(db, item)
        per_unit = money(f["net_paid"] / item.quantity)
        lines.append({"bill_item_id": item.id, "product_id": item.product_id, "name": item.product_name,
                      "unit_price": float(item.unit_price), "quantity": item.quantity, "returned": f["returned"],
                      "pending": f["pending"], "returnable": max(0, f["returnable"]), "net_paid": float(f["net_paid"]),
                      "refund_per_unit": float(per_unit)})
    return {"bill": {"id": bill.id, "number": bill_number(bill.id), "created_at": bill.created_at.isoformat(),
                     "payment_method": bill.payment_method, "total": float(bill.total),
                     "customer": {"name": bill.customer.name, "phone": bill.customer.phone} if bill.customer else None},
            "lines": lines}


# ---------------------------------------------------------------------------- cashier: submit

@router.post("", status_code=201)
def create_return(body: ReturnRequestIn, db: Session = Depends(get_db), user: dict = Depends(require_page("returns"))):
    uid = current_user_id(db, user)
    R = models.ReturnRequest
    if body.client_request_id:
        existing = db.query(R).filter(R.client_request_id == body.client_request_id).first()
        if existing:
            return {**serialize(db, existing, user, uid), "replayed": True}

    bill = db.get(models.Bill, body.bill_id)
    if bill is None or bill.payment_status != "paid":
        raise HTTPException(status_code=422, detail="Bill not found. Check the bill number.")
    item = (db.query(models.BillItem).filter(models.BillItem.id == body.bill_item_id).with_for_update().first())
    if item is None or item.bill_id != bill.id:
        raise HTTPException(status_code=422, detail="That product is not on this bill")
    f = line_figures(db, item)
    if f["returnable"] <= 0:
        raise HTTPException(status_code=422, detail=f"Nothing left to return for {item.product_name} "
                                                    f"(bought {item.quantity}, returned {f['returned']}, pending {f['pending']})")
    if body.quantity > f["returnable"]:
        raise HTTPException(status_code=422, detail=f"Only {f['returnable']} of {item.product_name} can be returned "
                                                    f"(bought {item.quantity}, returned {f['returned']}, pending {f['pending']})")
    refund, refund_tax = refund_for(item, body.quantity, f)
    r = R(bill_id=bill.id, bill_item_id=item.id, product_id=item.product_id, product_name=item.product_name,
          unit_price=item.unit_price, purchased_quantity=item.quantity, quantity=body.quantity, refund_amount=refund,
          refund_tax=refund_tax, reason=body.reason, description=body.description or None, item_condition=body.item_condition,
          status="pending_approval", requested_by=uid, client_request_id=body.client_request_id)
    db.add(r)
    try:
        db.flush()
    except IntegrityError:  # the same client_request_id raced in
        db.rollback()
        existing = db.query(R).filter(R.client_request_id == body.client_request_id).first()
        if existing is None:
            raise
        return {**serialize(db, existing, user, uid), "replayed": True}

    title = f"Return request {return_number(r.id)}: {r.quantity} × {r.product_name}"
    message = f"{user['sub']} requests a refund of ₹{refund} on bill {bill_number(bill.id)}. Reason: {REASON_LABEL[r.reason]}."
    raise_alert(db, "return_request.created", {"refund_amount": refund, "reason": r.reason}, title=title, message=message,
                entity_type="return_request", entity_id=r.id, bill_id=bill.id, created_by=uid)
    log_action(db, r, user, uid, "submitted", None, r.description)
    db.add(models.AuditLog(user_email=user["sub"], action="CREATE_RETURN_REQUEST",
                           details=f"{return_number(r.id)} {r.quantity} x {r.product_name} on {bill_number(bill.id)}: Rs.{refund}"))
    db.commit()
    return {**serialize(db, r, user, uid), "replayed": False}


# ---------------------------------------------------------------------------- read

@router.get("")
def list_returns(status: str | None = Query(default=None, pattern="^(pending_approval|awaiting_information|approved|rejected|completed)$"),
                 scope: str = Query(default="auto", pattern="^(auto|mine|all)$"), limit: int = Query(default=100, ge=1, le=500),
                 p: PageParams | None = Depends(page_params),
                 db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    uid = current_user_id(db, user)
    pages = user_pages(db, uid)
    approver = is_approver(db, user, uid)
    if not approver and "returns" not in pages:
        raise HTTPException(status_code=403, detail="Forbidden")
    R = models.ReturnRequest
    q = db.query(R)
    if scope == "mine" or (scope == "auto" and not approver) or not approver:
        q = q.filter(R.requested_by == uid)  # cashiers only ever see their own requests
    if status:
        q = q.filter(R.status == status)
    q = q.order_by(R.created_at.desc(), R.id.desc())
    if p is None:
        rows, total = q.limit(limit).all(), None
    else:
        rows, total, p = paginate(q, p)
    out = [{k: v for k, v in serialize(db, r).items() if k != "actions"} for r in rows]
    return out if p is None else envelope(out, total, p)


@router.get("/actions")
def action_history(limit: int = Query(default=200, ge=1, le=1000), action_type: str | None = None,
                   p: PageParams | None = Depends(page_params),
                   db: Session = Depends(get_db), user: dict = Depends(require_approver)):
    A = models.AlertAction
    q = (db.query(A, models.User.email).join(models.User, models.User.id == A.actor_id))
    if action_type:
        q = q.filter(A.action_type == action_type)
    q = q.order_by(A.created_at.desc(), A.id.desc())
    if p is None:
        rows, total = q.limit(limit).all(), None
    else:
        rows, total, p = paginate(q, p)
    out = [{"id": a.id, "alert_id": a.alert_id, "return_request_id": a.return_request_id,
             "return_number": return_number(a.return_request_id), "action_type": a.action_type, "by": email,
             "role": a.actor_role, "remarks": a.remarks, "previous_status": a.previous_status, "new_status": a.new_status,
             "at": a.created_at.isoformat()} for a, email in rows]
    return out if p is None else envelope(out, total, p)


@router.get("/{request_id}")
def get_return(request_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    uid = current_user_id(db, user)
    r = db.get(models.ReturnRequest, request_id)
    if r is None or (r.requested_by != uid and not is_approver(db, user, uid)):
        raise HTTPException(status_code=404, detail="Return request not found")
    return serialize(db, r, user, uid)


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
        r.refund_method = r.bill.payment_method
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


@router.post("/{request_id}/approve")
def approve(request_id: int, body: RemarksIn, db: Session = Depends(get_db), user: dict = Depends(require_approver)):
    return _decide(db, user, request_id, "approved", body.remarks)


@router.post("/{request_id}/reject")
def reject(request_id: int, body: RequiredTextIn, db: Session = Depends(get_db), user: dict = Depends(require_approver)):
    return _decide(db, user, request_id, "rejected", body.text)


@router.post("/{request_id}/request-info")
def request_info(request_id: int, body: RequiredTextIn, db: Session = Depends(get_db), user: dict = Depends(require_approver)):
    return _decide(db, user, request_id, "info_requested", body.text)


# ---------------------------------------------------------------------------- cashier responses

@router.post("/{request_id}/respond")
def respond(request_id: int, body: RequiredTextIn, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    uid = current_user_id(db, user)
    r = locked_request(db, request_id)
    if r.requested_by != uid:
        raise HTTPException(status_code=404, detail="Return request not found")
    if r.status != "awaiting_information":
        raise HTTPException(status_code=409, detail="No information has been requested for this return")
    prev = r.status
    r.status, r.updated_at = "pending_approval", models.utcnow()
    alert = update_alert(db, r, status="pending_action", mark_unread_for_recipients=True)
    log_action(db, r, user, uid, "info_provided", prev, body.text)
    if alert:
        notify(db, alert_recipients(db, alert.id), kind="alert", title=f"{return_number(r.id)}: cashier replied",
               body=body.text[:500], priority=alert.priority, alert_id=alert.id, return_request_id=r.id)
    db.add(models.AuditLog(user_email=user["sub"], action="RETURN_INFO_PROVIDED", details=f"{return_number(r.id)}: {body.text[:200]}"))
    db.commit()
    return serialize(db, r, user, uid)


@router.post("/{request_id}/complete")
def complete(request_id: int, body: CompleteReturnIn, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    """Record that the refund was handed to the customer. Counts in the accounts on this date."""
    uid = current_user_id(db, user)
    r = locked_request(db, request_id)
    if r.requested_by != uid and not is_approver(db, user, uid):
        raise HTTPException(status_code=404, detail="Return request not found")
    if r.status != "approved":
        raise HTTPException(status_code=409, detail="Only an approved return can be refunded" if r.status != "completed"
                            else "The refund for this return was already paid")
    prev = r.status
    now = models.utcnow()
    r.status, r.updated_at = "completed", now
    r.refund_method, r.refund_reference = body.refund_method, body.refund_reference or None
    r.refunded_by, r.refunded_at = uid, now
    stock.return_movement(db, r, uid)  # resellable units are back on the shelf
    log_action(db, r, user, uid, "resolved", prev, f"Refund of ₹{r.refund_amount} paid by {body.refund_method}"
               + (f" (ref {body.refund_reference})" if body.refund_reference else ""))
    alert_id = (db.query(models.Alert.id).filter(models.Alert.entity_type == "return_request", models.Alert.entity_id == r.id)
                .order_by(models.Alert.id.desc()).limit(1).scalar())
    targets = set(alert_recipients(db, alert_id)) if alert_id else set()
    targets.add(r.requested_by)
    targets.discard(uid)
    notify(db, targets, kind="return_update", title=f"Refund paid for {return_number(r.id)}",
           body=f"₹{r.refund_amount} by {body.refund_method}",
           alert_id=alert_id, return_request_id=r.id)
    db.add(models.AuditLog(user_email=user["sub"], action="RETURN_REFUNDED",
                           details=f"{return_number(r.id)}: Rs.{r.refund_amount} by {body.refund_method}"))
    db.commit()
    return serialize(db, r, user, uid)
