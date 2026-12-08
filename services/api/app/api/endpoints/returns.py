"""HTTP routes for returns; the logic they call lives in app.services.returns."""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import get_current_user, require_page
from app.db.session import get_db
from app.schemas import (CancelReturnIn, CompleteReturnIn, CustomerContactUpdate, EmailRetryIn, RemarksIn, RequiredTextIn, ReturnBatchIn,
                         ReturnRequestIn)
from app.services import customer_accounts, postings, return_emails, stock
from app.services.alerts import alert_recipients, raise_alert
from app.services.billing import bill_number, money
from app.services.customers import apply_changes, contact, describe_changes
from app.services.notifications import current_user_id, notify
from app.services.shifts import require_shift
from app.services.returns import (
    CANCELLABLE,
    OPEN,
    REASON_LABEL,
    _decide,
    can_edit_return_customer,
    is_approver,
    line_figures,
    locked_request,
    log_action,
    refund_for,
    require_approver,
    return_number,
    serialize,
    update_alert,
    user_pages,
)
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter(prefix="/api/returns")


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
                     "payments": [{"method": x.method, "amount": float(x.amount)} for x in bill.payments],
                     "customer": contact(bill.customer)},
            "lines": lines, "can_edit_customer": can_edit_return_customer(db, user, current_user_id(db, user))}


@router.patch("/bills/{bill_id}/customer")
def edit_bill_customer(bill_id: int, body: CustomerContactUpdate, db: Session = Depends(get_db),
                       user: dict = Depends(get_current_user)):
    """Update the contact details of the customer on this bill without leaving the return (e.g. add a missing
    email). Edits the existing customer record (never creates another one); only the fields sent change.
    The bill keeps pointing at the same customer, so no bill or refund is rewritten."""
    uid = current_user_id(db, user)
    if not can_edit_return_customer(db, user, uid):
        raise HTTPException(status_code=403, detail="Only staff who handle returns can update customer details here")
    bill = db.get(models.Bill, bill_id)
    if bill is None or bill.payment_status != "paid":
        raise HTTPException(status_code=404, detail="Bill not found")
    c = db.query(models.Customer).filter(models.Customer.id == bill.customer_id).with_for_update().one()
    changed = apply_changes(db, c, body.model_dump(exclude_unset=True))
    if changed:
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="A customer with this mobile number already exists")
        db.add(models.AuditLog(user_email=user["sub"], action="UPDATE_CUSTOMER",
                               details=f"#{c.id} {c.name} (from return of {bill_number(bill.id)}): {describe_changes(changed)}"))
        db.commit()
        db.refresh(c)
    return {"customer": contact(c), "changed": changed}


# ---------------------------------------------------------------------------- cashier: submit

@router.post("", status_code=201)
def create_return(body: ReturnRequestIn, background: BackgroundTasks, db: Session = Depends(get_db),
                  user: dict = Depends(require_page("returns"))):
    uid = current_user_id(db, user)
    R = models.ReturnRequest
    if body.client_request_id:
        existing = db.query(R).filter(R.client_request_id == body.client_request_id).first()
        if existing:
            return {**serialize(db, existing, user, uid), "replayed": True}

    bill = _returnable_bill(db, body.bill_id)
    r = _new_request(db, user, uid, bill, body.bill_item_id, body.quantity, body.reason, body.description, body.item_condition,
                     body.refund_method, body.client_request_id)
    try:
        db.flush()
    except IntegrityError:  # the same client_request_id raced in
        db.rollback()
        existing = db.query(R).filter(R.client_request_id == body.client_request_id).first()
        if existing is None:
            raise
        return {**serialize(db, existing, user, uid), "replayed": True}
    _save_customer_email(db, user, bill, [r], body.customer_email)
    _announce(db, user, uid, bill, r)
    db.commit()
    background.add_task(return_emails.deliver_pending, [r.id])  # after the response: the return is already saved
    return {**serialize(db, r, user, uid), "replayed": False}


@router.post("/batch", status_code=201)
def create_returns(body: ReturnBatchIn, background: BackgroundTasks, db: Session = Depends(get_db),
                   user: dict = Depends(require_page("returns"))):
    """Several products of one bill in one go: one request (with its own RR number) per product, all saved together or
    none. Each line is checked against what is still returnable, exactly like a single request."""
    uid = current_user_id(db, user)
    R = models.ReturnRequest
    ids = [ln.client_request_id for ln in body.lines if ln.client_request_id]
    if ids:  # a retried submission: return what was saved the first time
        existing = db.query(R).filter(R.client_request_id.in_(ids)).order_by(R.id).all()
        if existing:
            return {"requests": [serialize(db, r, user, uid) for r in existing], "replayed": True}
    if len({ln.bill_item_id for ln in body.lines}) != len(body.lines):
        raise HTTPException(status_code=422, detail="Each product can be listed once; change its quantity instead")
    bill = _returnable_bill(db, body.bill_id)
    created = []
    for ln in sorted(body.lines, key=lambda x: x.bill_item_id):  # fixed lock order on the bill lines
        created.append(_new_request(db, user, uid, bill, ln.bill_item_id, ln.quantity, body.reason, body.description,
                                    ln.item_condition, body.refund_method, ln.client_request_id))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.query(R).filter(R.client_request_id.in_(ids or [None])).order_by(R.id).all()
        if not existing:
            raise
        return {"requests": [serialize(db, r, user, uid) for r in existing], "replayed": True}
    _save_customer_email(db, user, bill, created, body.customer_email)
    for r in created:
        _announce(db, user, uid, bill, r)
    db.commit()
    background.add_task(return_emails.deliver_pending, [r.id for r in created])
    return {"requests": [serialize(db, r, user, uid) for r in created], "replayed": False}


def _returnable_bill(db: Session, bill_id: int) -> models.Bill:
    bill = db.get(models.Bill, bill_id)
    if bill is None or bill.payment_status != "paid":  # cancelled bills cannot be returned against
        raise HTTPException(status_code=422, detail="Bill not found. Check the bill number.")
    _require_settled(db, bill)
    return bill


UNPAID_ON_ACCOUNT = ("{n} still has ₹{owed} unpaid on the customer's account. Record the customer's payment for it first "
                     "(Customers > the customer > Record payment): a refund gives back money that was paid.")


def _require_settled(db: Session, bill: models.Bill) -> None:
    owed = customer_accounts.bill_outstanding(db, bill)
    if owed > 0:
        raise HTTPException(status_code=409, detail=UNPAID_ON_ACCOUNT.format(n=bill_number(bill.id), owed=f"{owed:.2f}"))


def _new_request(db, user, uid, bill, bill_item_id, quantity, reason, description, condition, refund_method, client_request_id):
    """Validate one product line against what is still returnable and add its request (pending approval). Nothing about
    stock or money changes here: that happens only after the Manager / Owner approves and the refund is paid."""
    item = db.query(models.BillItem).filter(models.BillItem.id == bill_item_id).with_for_update().first()
    if item is None or item.bill_id != bill.id:
        raise HTTPException(status_code=422, detail="That product is not on this bill")
    f = line_figures(db, item)
    if f["returnable"] <= 0:
        raise HTTPException(status_code=422, detail=f"Nothing left to return for {item.product_name} "
                                                    f"(bought {item.quantity}, returned {f['returned']}, pending {f['pending']})")
    if quantity > f["returnable"]:
        raise HTTPException(status_code=422, detail=f"Only {f['returnable']} of {item.product_name} can be returned "
                                                    f"(bought {item.quantity}, returned {f['returned']}, pending {f['pending']})")
    refund, refund_tax = refund_for(item, quantity, f)
    proposed = refund_method or (bill.payment_method if bill.payment_method in ("cash", "card", "upi") else None)
    r = models.ReturnRequest(bill_id=bill.id, bill_item_id=item.id, product_id=item.product_id, product_name=item.product_name,
                             unit_price=item.unit_price, purchased_quantity=item.quantity, quantity=quantity, refund_amount=refund,
                             refund_tax=refund_tax, reason=reason, description=description or None, item_condition=condition,
                             requested_refund_method=proposed, status="pending_approval", requested_by=uid,
                             client_request_id=client_request_id)
    db.add(r)
    db.flush()
    return r


def _save_customer_email(db, user, bill, requests, email: str | None) -> None:
    """The email given on the return form: kept on each request (where its emails go) and on the bill's own customer
    record (updated in place, never a new customer), so the next return is pre-filled. Changes are audited."""
    if not email:
        return
    for r in requests:
        r.customer_email = email
    c = db.query(models.Customer).filter(models.Customer.id == bill.customer_id).with_for_update().one()
    if c.email != email:
        before = c.email
        c.email = email
        db.add(models.AuditLog(user_email=user["sub"], action="UPDATE_CUSTOMER",
                               details=f"#{c.id} {c.name} (from return of {bill_number(bill.id)}): email {before or '(none)'} -> {email}"))


def _announce(db, user, uid, bill, r):
    title = f"Return request {return_number(r.id)}: {r.quantity} × {r.product_name}"
    who = bill.customer.name if bill.customer else "the customer"
    message = (f"{user['sub']} requests a refund of ₹{r.refund_amount} for {who} on bill {bill_number(bill.id)}. "
               f"Reason: {REASON_LABEL[r.reason]}. Status: Pending Approval.")
    raise_alert(db, "return_request.created", {"refund_amount": r.refund_amount, "reason": r.reason}, title=title, message=message,
                entity_type="return_request", entity_id=r.id, bill_id=bill.id, created_by=uid)
    log_action(db, r, user, uid, "submitted", None, r.description)
    return_emails.queue(db, r, "submitted")  # saved with the request; sent once the request is committed
    db.add(models.AuditLog(user_email=user["sub"], action="CREATE_RETURN_REQUEST",
                           details=f"{return_number(r.id)} {r.quantity} x {r.product_name} on {bill_number(bill.id)}: Rs.{r.refund_amount}"))


# ---------------------------------------------------------------------------- read

@router.get("")
def list_returns(status: str | None = Query(default=None, pattern="^(pending_approval|awaiting_information|approved|rejected|completed|cancelled)$"),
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


@router.post("/{request_id}/approve")
def approve(request_id: int, body: RemarksIn, background: BackgroundTasks, db: Session = Depends(get_db),
            user: dict = Depends(require_approver)):
    out = _decide(db, user, request_id, "approved", body.remarks)   # raises (and emails nobody) unless it was approved now
    background.add_task(return_emails.deliver_pending, [request_id])
    return out


@router.post("/{request_id}/reject")
def reject(request_id: int, body: RequiredTextIn, background: BackgroundTasks, db: Session = Depends(get_db),
           user: dict = Depends(require_approver)):
    out = _decide(db, user, request_id, "rejected", body.text)
    background.add_task(return_emails.deliver_pending, [request_id])
    return out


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
def complete(request_id: int, body: CompleteReturnIn, background: BackgroundTasks, db: Session = Depends(get_db),
             user: dict = Depends(get_current_user)):
    """Record that the refund was handed to the customer. Counts in the accounts on this date."""
    uid = current_user_id(db, user)
    r = locked_request(db, request_id)
    if r.requested_by != uid and not is_approver(db, user, uid):
        raise HTTPException(status_code=404, detail="Return request not found")
    if r.status != "approved":
        raise HTTPException(status_code=409, detail="Only an approved return can be refunded" if r.status != "completed"
                            else "The refund for this return was already paid")
    shift = require_shift(db, user, uid)  # a cashier pays refunds out of the drawer of their open shift
    _require_settled(db, db.get(models.Bill, r.bill_id))
    prev = r.status
    now = models.utcnow()
    r.status, r.updated_at = "completed", now
    r.refund_method, r.refund_reference = body.refund_method, body.refund_reference or None
    r.refunded_by, r.refunded_at = uid, now
    r.refund_shift_id = shift.id if shift else None  # the drawer it came out of
    stock.return_movement(db, r, uid)  # resellable units are back on the shelf
    db.flush()
    postings.refund_paid(db, r, uid)   # the refund in the ledger (same transaction)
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
    return_emails.queue(db, r, "refund_completed")  # only here: the refund is recorded as paid in this transaction
    db.commit()
    background.add_task(return_emails.deliver_pending, [r.id])
    return serialize(db, r, user, uid)


# ---------------------------------------------------------------------------- customer emails

@router.post("/{request_id}/emails/{email_id}/retry")
def retry_email(request_id: int, email_id: int, body: EmailRetryIn, db: Session = Depends(get_db),
                user: dict = Depends(get_current_user)):
    """Send a failed (or unsent, no-address) customer email again, now. With an address, it is saved first, on this
    return and on the customer's record. An email that was sent is never sent twice."""
    uid = current_user_id(db, user)
    r = db.get(models.ReturnRequest, request_id)
    if r is None or (r.requested_by != uid and not is_approver(db, user, uid)):
        raise HTTPException(status_code=404, detail="Return request not found")
    if not can_edit_return_customer(db, user, uid):
        raise HTTPException(status_code=403, detail="Only staff who handle returns can resend customer emails")
    if body.email:
        _save_customer_email(db, user, r.bill, [r], body.email)
        db.flush()
    db.add(models.AuditLog(user_email=user["sub"], action="RETURN_EMAIL_RETRY",
                           details=f"{return_number(r.id)}: email #{email_id}" + (f" to {body.email}" if body.email else "")))
    return_emails.retry(db, r, email_id, body.email)  # commits, then sends and records the outcome
    db.refresh(r)
    return serialize(db, r, user, uid)


# ---------------------------------------------------------------------------- cancel (customer changed their mind)

@router.post("/{request_id}/cancel")
def cancel(request_id: int, body: CancelReturnIn, background: BackgroundTasks, db: Session = Depends(get_db),
           user: dict = Depends(get_current_user)):
    """Cancel a return whose refund has not been paid. The bill and the request's history are kept; no refund is
    recorded and stock does not change. A completed (refunded) return cannot be cancelled."""
    uid = current_user_id(db, user)
    r = locked_request(db, request_id)  # same lock order as approve/complete: request first, then the bill line
    mine = r.requested_by == uid
    if not mine and not is_approver(db, user, uid):
        raise HTTPException(status_code=404, detail="Return request not found")
    if mine and not is_approver(db, user, uid) and "returns" not in user_pages(db, uid):
        raise HTTPException(status_code=403, detail="You do not have access to returns")
    if r.status == "completed":
        raise HTTPException(status_code=409, detail="This return cannot be cancelled: the refund was already paid and the "
                                                    "item was taken back. If the customer wants the item again, make a new bill.")
    if r.status not in CANCELLABLE:
        raise HTTPException(status_code=409, detail=f"This return is already {r.status.replace('_', ' ')}, so it cannot be cancelled")
    if r.status not in OPEN and not is_approver(db, user, uid):  # cashiers withdraw only requests still waiting for a decision
        raise HTTPException(status_code=409, detail="This return was already approved. Only the Manager or Owner can cancel it now.")
    prev = r.status
    now = models.utcnow()
    if prev == "approved":  # give the units back to the bill line, so they can be returned again later if needed
        item = db.query(models.BillItem).filter(models.BillItem.id == r.bill_item_id).with_for_update().first()
        item.returned_quantity -= r.quantity  # CHECK keeps it >= 0
    r.status, r.updated_at = "cancelled", now
    r.cancelled_by, r.cancelled_at, r.cancel_reason = uid, now, body.reason
    alert = update_alert(db, r, status="resolved", resolution="cancelled")
    log_action(db, r, user, uid, "cancelled", prev, body.reason)
    targets = set(alert_recipients(db, alert.id)) if alert else set()
    targets.add(r.requested_by)
    targets.discard(uid)
    notify(db, targets, kind="return_update", title=f"Return {return_number(r.id)} cancelled",
           body=f"By {user['sub']}: {body.reason}"[:500], alert_id=alert.id if alert else None, return_request_id=r.id)
    db.add(models.AuditLog(user_email=user["sub"], action="RETURN_CANCELLED",
                           details=f"{return_number(r.id)}: {prev} -> cancelled. {body.reason}"[:1000]))
    return_emails.queue(db, r, "cancelled")  # the customer is told; sent after the cancellation is committed
    db.commit()
    background.add_task(return_emails.deliver_pending, [r.id])
    return serialize(db, r, user, uid)
