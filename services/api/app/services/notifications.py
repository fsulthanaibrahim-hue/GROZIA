"""Stored, per-user notifications (polled by the header bell)."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import models


def user_pages(db: Session, uid: int) -> set[str]:
    return {p for (p,) in db.query(models.UserPage.page).filter(models.UserPage.user_id == uid).all()}


def destination(db: Session, uid: int, pages: set[str], alert_id: int | None, return_request_id: int | None) -> str | None:
    """The page THIS user can open for a notification about an alert / return request, or None if there is none.

    One event notifies people with different access (the cashier who asked, the managers who review), so the
    link is chosen per recipient with the same rules the pages and API enforce:
      /alerts/{id}   needs the 'alerts' page and being a recipient of that alert   (GET /api/alerts/{id})
      /returns/{id}  needs the 'returns' page and being the requester              (GET /api/returns/{id})
    """
    A, R = models.Alert, models.AlertRecipient
    if "alerts" in pages:
        q = db.query(A.id).join(R, (R.alert_id == A.id) & (R.user_id == uid))
        if alert_id is not None:
            q = q.filter(A.id == alert_id)
        elif return_request_id is not None:
            q = q.filter(A.entity_type == "return_request", A.entity_id == return_request_id)
        else:
            q = None
        found = q.order_by(A.id.desc()).limit(1).scalar() if q is not None else None
        if found:
            return f"/alerts/{found}"
    if return_request_id is not None and "returns" in pages:
        requester = db.query(models.ReturnRequest.requested_by).filter(models.ReturnRequest.id == return_request_id).scalar()
        if requester == uid:
            return f"/returns/{return_request_id}"
    return None


# Kinds that keep their own link even though they belong to an alert: an expiry alert opens the batch itself
# (product page, Inventory permission), which every recipient can open.
OWN_LINK = {"expiry_alert"}


def notify(db: Session, user_ids, *, kind: str, title: str, body: str | None = None, link: str | None = None,
           priority: str = "normal", alert_id: int | None = None, return_request_id: int | None = None) -> None:
    """Queue notifications in the caller's transaction (they commit together with the change they describe).

    For notifications about an alert or return request the link is worked out per recipient (see destination);
    `link` is only used for notifications that are not tied to one."""
    tied = (alert_id is not None or return_request_id is not None) and kind not in OWN_LINK
    for uid in sorted(set(user_ids)):
        target = destination(db, uid, user_pages(db, uid), alert_id, return_request_id) if tied else link
        db.add(models.Notification(user_id=uid, kind=kind, title=title[:200], body=(body or "")[:500] or None, link=target,
                                   priority=priority, alert_id=alert_id, return_request_id=return_request_id))


def staff_with(db: Session, roles, page: str) -> list[int]:
    """Active users with one of these roles who have this page assigned: the people responsible for an event
    (e.g. low stock -> Owner / Store Manager with Products). Deactivated users are never notified."""
    U, P = models.User, models.UserPage
    return [uid for (uid,) in db.query(U.id).join(P, P.user_id == U.id)
            .filter(U.role.in_(list(roles)), P.page == page, U.is_active.is_(True)).distinct().all()]


def current_user_id(db: Session, user: dict) -> int:
    row = db.query(models.User.id).filter(models.User.email == user["sub"]).first()
    if row is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    return row[0]


# Which part of GROZIA a notification is about (shown as its module in the notification centre).
MODULE = {"alert": "Returns", "alert_update": "Returns", "return_update": "Returns", "low_stock": "Stock",
          "stock_transfer": "Transfers", "bill_cancelled": "Billing", "shift_closed": "Shifts", "damage_report": "Damaged stock",
          "purchase_update": "Purchases", "complaint": "Complaints", "message": "Messages", "expiry_alert": "Expiry"}

RETURN_STATUS = {"pending_approval": "Pending Approval", "awaiting_information": "More information requested", "approved": "Approved",
                 "rejected": "Rejected", "completed": "Refund completed", "cancelled": "Cancelled"}


def return_statuses(db: Session, rows) -> dict[int, str]:
    """The CURRENT status of the returns these notifications are about (one query), so an old "new request"
    notification shows that the request was since approved, rejected or cancelled."""
    ids = {n.return_request_id for n in rows if n.return_request_id is not None}
    if not ids:
        return {}
    R = models.ReturnRequest
    return {i: s for i, s in db.query(R.id, R.status).filter(R.id.in_(ids)).all()}


def serialize(n: models.Notification, link: str | None = None, statuses: dict[int, str] | None = None) -> dict:
    rid = n.return_request_id
    status = (statuses or {}).get(rid) if rid is not None else None
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": link, "priority": n.priority,
            "alert_id": n.alert_id, "return_request_id": rid, "module": MODULE.get(n.kind, "General"),
            "reference": f"RR-{rid:06d}" if rid is not None else None,
            "status": status, "status_label": RETURN_STATUS.get(status, status.replace("_", " ").title()) if status else None,
            "created_at": n.created_at.isoformat(), "read": n.read_at is not None}
