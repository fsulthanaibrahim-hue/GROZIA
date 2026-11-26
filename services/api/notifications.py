"""Stored, per-user notifications (polled by the header bell)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import models
from auth_guard import get_current_user
from pagination import PageParams, page_params, paginate, envelope
from database import get_db

router = APIRouter(prefix="/api/notifications")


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


def notify(db: Session, user_ids, *, kind: str, title: str, body: str | None = None, link: str | None = None,
           priority: str = "normal", alert_id: int | None = None, return_request_id: int | None = None) -> None:
    """Queue notifications in the caller's transaction (they commit together with the change they describe).

    For notifications about an alert or return request the link is worked out per recipient (see destination);
    `link` is only used for notifications that are not tied to one."""
    tied = alert_id is not None or return_request_id is not None
    for uid in sorted(set(user_ids)):
        target = destination(db, uid, user_pages(db, uid), alert_id, return_request_id) if tied else link
        db.add(models.Notification(user_id=uid, kind=kind, title=title[:200], body=(body or "")[:500] or None, link=target,
                                   priority=priority, alert_id=alert_id, return_request_id=return_request_id))


def current_user_id(db: Session, user: dict) -> int:
    row = db.query(models.User.id).filter(models.User.email == user["sub"]).first()
    if row is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    return row[0]


def serialize(n: models.Notification, link: str | None = None) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": link, "priority": n.priority,
            "alert_id": n.alert_id, "return_request_id": n.return_request_id,
            "created_at": n.created_at.isoformat(), "read": n.read_at is not None}


@router.get("")
def list_notifications(unread_only: bool = False, limit: int = Query(default=30, ge=1, le=200),
                       p: PageParams | None = Depends(page_params),
                       db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    uid = current_user_id(db, user)
    q = db.query(models.Notification).filter(models.Notification.user_id == uid)
    if unread_only:
        q = q.filter(models.Notification.read_at.is_(None))
    q = q.order_by(models.Notification.created_at.desc(), models.Notification.id.desc())
    if p is None:
        rows, total = q.limit(limit).all(), None
    else:
        rows, total, p = paginate(q, p)
    # Re-check the destination when listing: access can change after a notification was stored, and rows
    # written before per-user links existed may point at a page this user cannot open.
    pages = user_pages(db, uid)
    out = [serialize(n, destination(db, uid, pages, n.alert_id, n.return_request_id)
                     if n.alert_id is not None or n.return_request_id is not None else n.link) for n in rows]
    return out if p is None else envelope(out, total, p)


@router.get("/unread-count")
def unread_count(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    uid = current_user_id(db, user)
    q = db.query(models.Notification).filter(models.Notification.user_id == uid, models.Notification.read_at.is_(None))
    return {"count": q.count(), "urgent": q.filter(models.Notification.priority.in_(["high", "urgent"])).count()}


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    uid = current_user_id(db, user)
    n = db.get(models.Notification, notification_id)
    if n is None or n.user_id != uid:  # never reveal other users' notifications
        raise HTTPException(status_code=404, detail="Notification not found")
    if n.read_at is None:
        n.read_at = models.utcnow()
        db.commit()
    tied = n.alert_id is not None or n.return_request_id is not None
    return serialize(n, destination(db, uid, user_pages(db, uid), n.alert_id, n.return_request_id) if tied else n.link)


@router.post("/read-all")
def mark_all_read(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    uid = current_user_id(db, user)
    n = (db.query(models.Notification)
         .filter(models.Notification.user_id == uid, models.Notification.read_at.is_(None))
         .update({models.Notification.read_at: models.utcnow()}, synchronize_session=False))
    db.commit()
    return {"marked": n}
