"""HTTP routes for notifications; the logic they call lives in app.services.notifications."""

from typing import Literal, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.services.notifications import OWN_LINK, current_user_id, destination, notify, return_statuses, serialize, user_pages
from app.services.returns import require_approver
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter(prefix="/api/notifications")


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
    statuses = return_statuses(db, rows)
    out = [serialize(n, destination(db, uid, pages, n.alert_id, n.return_request_id)
                     if (n.alert_id is not None or n.return_request_id is not None) and n.kind not in OWN_LINK else n.link, statuses)
           for n in rows]
    return out if p is None else envelope(out, total, p)


class PreferencesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email_expiry_alerts: bool


def _prefs(db: Session, u: models.User) -> dict:
    from app.services import email as mailer
    from app.services.expiry_alerts import RECIPIENT_ROLES
    eligible = u.role in RECIPIENT_ROLES and "products" in user_pages(db, u.id)
    return {"email_expiry_alerts": bool(u.email_expiry_alerts) and eligible, "eligible_for_expiry_alerts": eligible,
            "email": u.email, "smtp_configured": not mailer.missing_settings(mailer.smtp_config())}


@router.get("/preferences")
def get_preferences(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    """The signed-in user's own notification settings (nobody can see or change another user's)."""
    return _prefs(db, db.get(models.User, current_user_id(db, user)))


@router.put("/preferences")
def set_preferences(body: PreferencesIn, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    u = db.get(models.User, current_user_id(db, user))
    if body.email_expiry_alerts and not _prefs(db, u)["eligible_for_expiry_alerts"]:
        raise HTTPException(status_code=403, detail="Expiry alerts go to Owners and Store Managers with the Inventory page")
    if bool(u.email_expiry_alerts) != body.email_expiry_alerts:
        u.email_expiry_alerts = body.email_expiry_alerts
        db.add(models.AuditLog(user_email=u.email, action="NOTIFICATION_PREFERENCES",
                               details=f"Expiry alerts by email {'on' if body.email_expiry_alerts else 'off'}"))
        db.commit()
    return _prefs(db, u)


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
    tied = (n.alert_id is not None or n.return_request_id is not None) and n.kind not in OWN_LINK
    return serialize(n, destination(db, uid, user_pages(db, uid), n.alert_id, n.return_request_id) if tied else n.link,
                     return_statuses(db, [n]))


@router.post("/read-all")
def mark_all_read(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    uid = current_user_id(db, user)
    n = (db.query(models.Notification)
         .filter(models.Notification.user_id == uid, models.Notification.read_at.is_(None))
         .update({models.Notification.read_at: models.utcnow()}, synchronize_session=False))
    db.commit()
    return {"marked": n}


# ---------------------------------------------------------------------------- messages from the Owner / Store Manager

class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    to: Union[Literal["cashiers"], int]  # every Cashier, or one staff member's user id
    title: str = Field(min_length=3, max_length=120)
    body: Optional[str] = Field(default=None, max_length=500)
    important: bool = False


@router.get("/recipients")
def message_recipients(db: Session = Depends(get_db), user: dict = Depends(require_approver)):
    uid = current_user_id(db, user)
    rows = db.query(models.User.id, models.User.email, models.User.role).filter(models.User.id != uid).order_by(models.User.role, models.User.email).all()
    return [{"id": i, "email": e, "role": r} for i, e, r in rows]


@router.post("/messages", status_code=201)
def send_message(body: MessageIn, db: Session = Depends(get_db), user: dict = Depends(require_approver)):
    """A short message to the cashiers (or one person), shown in their notifications. One notification per recipient."""
    uid = current_user_id(db, user)
    if body.to == "cashiers":
        targets = [i for (i,) in db.query(models.User.id).filter(models.User.role == "Cashier").all()]
    else:
        targets = [i for (i,) in db.query(models.User.id).filter(models.User.id == body.to).all()]
        if not targets:
            raise HTTPException(status_code=404, detail="That staff member was not found")
    targets = [t for t in targets if t != uid]
    if not targets:
        raise HTTPException(status_code=422, detail="There is nobody to send this message to")
    notify(db, targets, kind="message", title=body.title, body=f"{body.body or ''}\n— {user['sub']}".strip()[:500],
           priority="high" if body.important else "normal", link="/notifications")
    db.add(models.AuditLog(user_email=user["sub"], action="SEND_MESSAGE", details=f"To {body.to} ({len(targets)}): {body.title}"))
    db.commit()
    return {"sent": len(targets)}
