"""Staff Management (Owner only): accounts, roles, page access, activation and password resets.

Rules (all checked here, whatever the browser sends):
  * Passwords are bcrypt-hashed; no response ever contains a password or hash.
  * One login per email address (case-insensitive unique index).
  * Accounts are deactivated, never deleted, so their history (bills, audit entries) stays linked.
  * At least one active Owner always remains: the last one cannot be deactivated or given another role.
  * Owners cannot deactivate themselves or change their own role.
  * A password reset, deactivation or role change ends that person's sessions at once (token_version / role check).
  * Every change is written to the audit log with the old and new values.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_role
from app.core.permissions import ALL_PAGES, ROLE_DEFAULT_PAGES
from app.core.security import hash_password
from app.db.session import get_db
from app.schemas.staff import PasswordReset, StaffCreate, StaffReason, StaffUpdate
from app.services.audit import module_for, record
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter(prefix="/api/staff")
OWNER = require_role(["Owner"])
U = models.User


def _pages(db: Session, ids: list[int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {i: [] for i in ids}
    for uid, page in db.query(models.UserPage.user_id, models.UserPage.page).filter(models.UserPage.user_id.in_(ids)).all():
        out[uid].append(page)
    return {k: sorted(v) for k, v in out.items()}


def serialize(u: models.User, pages: list[str], emails: dict[int, str] | None = None) -> dict:
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "is_active": u.is_active,
            "pages": pages, "created_at": u.created_at.isoformat() if u.created_at else None,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "deactivated_at": u.deactivated_at.isoformat() if u.deactivated_at else None,
            "deactivated_by": (emails or {}).get(u.deactivated_by), "deactivation_reason": u.deactivation_reason}


def _get(db: Session, user_id: int, lock: bool = False) -> models.User:
    q = db.query(U).filter(U.id == user_id)
    u = (q.with_for_update() if lock else q).first()
    if u is None:
        raise HTTPException(status_code=404, detail="Staff member not found")
    return u


def _other_active_owners(db: Session, user_id: int) -> int:
    """Active Owners other than this one, with their rows locked so two Owners cannot remove each other at once."""
    ids = [i for (i,) in db.query(U.id).filter(U.role == "Owner", U.is_active.is_(True)).order_by(U.id).with_for_update().all()]
    return len([i for i in ids if i != user_id])


def _set_pages(db: Session, user_id: int, pages: list[str]) -> list[str]:
    invalid = [p for p in pages if p not in ALL_PAGES]
    if invalid:
        raise HTTPException(status_code=422, detail=f"Unknown pages: {', '.join(invalid)}")
    pages = sorted(set(pages))
    db.query(models.UserPage).filter(models.UserPage.user_id == user_id).delete()
    db.add_all([models.UserPage(user_id=user_id, page=p) for p in pages])
    return pages


@router.get("")
def list_staff(search: str = "", role: str | None = Query(default=None, pattern="^(Owner|Store Manager|Accountant|Cashier)$"),
               status: str = Query(default="all", pattern="^(all|active|inactive)$"),
               p: PageParams | None = Depends(page_params), db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    q = db.query(U)
    term = search.strip()
    if term:
        q = q.filter(or_(U.email.ilike(f"%{term}%"), U.full_name.ilike(f"%{term}%")))
    if role:
        q = q.filter(U.role == role)
    if status != "all":
        q = q.filter(U.is_active.is_(status == "active"))
    q = q.order_by(U.is_active.desc(), U.role, U.email)
    if p is None:
        rows, total = q.limit(500).all(), None
    else:
        rows, total, p = paginate(q, p)
    pages = _pages(db, [u.id for u in rows])
    emails = dict(db.query(U.id, U.email).all())
    counts = dict(db.query(U.role, func.count(U.id)).filter(U.is_active.is_(True)).group_by(U.role).all())
    out = [serialize(u, pages[u.id], emails) for u in rows]
    return {"items": out, "active_by_role": counts} if p is None else envelope(out, total, p, active_by_role=counts)


@router.get("/roles")
def roles(user: dict = Depends(OWNER)):
    """The four roles and their usual pages (Settings > Permissions). Owner-only areas are decided by the role."""
    return {"roles": [{"role": r, "default_pages": pages} for r, pages in ROLE_DEFAULT_PAGES.items()], "pages": ALL_PAGES,
            "owner_only": ["Staff Management", "Audit Logs", "Business settings", "Page access"]}


@router.post("", status_code=201)
def create_staff(body: StaffCreate, db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    if db.query(U.id).filter(func.lower(U.email) == body.email).first():
        raise HTTPException(status_code=409, detail="Someone already signs in with this email")
    u = U(email=body.email, full_name=body.full_name, role=body.role, hashed_password=hash_password(body.password),
          is_active=True, created_at=models.utcnow())
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Someone already signs in with this email")
    pages = _set_pages(db, u.id, body.pages if body.pages is not None else ROLE_DEFAULT_PAGES[body.role])
    record(db, user["sub"], "STAFF_CREATE", details=f"{u.email} ({u.role})", entity_type="user", entity_id=u.id,
           new={"email": u.email, "full_name": u.full_name, "role": u.role, "pages": pages})
    db.commit()
    return serialize(u, pages)


@router.get("/{user_id}")
def staff_detail(user_id: int, db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    u = _get(db, user_id)
    A = models.AuditLog
    acted = db.query(A).filter(A.user_email == u.email).order_by(A.id.desc()).limit(25).all()
    changes = db.query(A).filter(A.entity_type == "user", A.entity_id == str(u.id)).order_by(A.id.desc()).limit(25).all()
    emails = dict(db.query(U.id, U.email).all())
    bills = db.query(func.count(models.Bill.id)).filter(models.Bill.cashier_email == u.email).scalar()
    shifts = db.query(func.count(models.CashierShift.id)).filter(models.CashierShift.user_id == u.id).scalar()
    row = lambda a: {"id": a.id, "action": a.action, "module": a.module or module_for(a.action), "details": a.details,
                     "by": a.user_email, "at": a.created_at.isoformat() + "Z" if a.created_at else None, "reason": a.reason}
    return {**serialize(u, _pages(db, [u.id])[u.id], emails), "bills": bills, "shifts": shifts,
            "can_change_email": not u.last_login_at and not bills,
            "activity": [row(a) for a in acted], "account_changes": [row(a) for a in changes]}


@router.patch("/{user_id}")
def update_staff(user_id: int, body: StaffUpdate, db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    u = _get(db, user_id, lock=True)
    changes = body.model_dump(exclude_unset=True)
    old, new = {}, {}
    if "full_name" in changes and changes["full_name"] != u.full_name:
        old["full_name"], new["full_name"] = u.full_name, changes["full_name"]
        u.full_name = changes["full_name"]
    if changes.get("email") and changes["email"] != u.email:
        # The email is the login and is stored on bills and shifts' history, so it changes only before first use.
        has_bills = db.query(models.Bill.id).filter(models.Bill.cashier_email == u.email).first()
        if u.last_login_at or has_bills:
            raise HTTPException(status_code=409, detail="This account has already been used, so its email cannot change. "
                                                        "Create a new account and deactivate this one instead.")
        if db.query(U.id).filter(func.lower(U.email) == changes["email"], U.id != u.id).first():
            raise HTTPException(status_code=409, detail="Someone already signs in with this email")
        old["email"], new["email"] = u.email, changes["email"]
        u.email = changes["email"]
        u.token_version += 1
    if changes.get("role") and changes["role"] != u.role:
        if u.email == user["sub"] or u.id == user.get("uid"):
            raise HTTPException(status_code=403, detail="You cannot change your own role")
        if u.role == "Owner" and u.is_active and _other_active_owners(db, u.id) == 0:
            raise HTTPException(status_code=409, detail="This is the only active Owner. Make someone else an Owner first.")
        old["role"], new["role"] = u.role, changes["role"]
        old["pages"] = _pages(db, [u.id])[u.id]
        u.role = changes["role"]
        new["pages"] = _set_pages(db, u.id, ROLE_DEFAULT_PAGES[u.role])  # a new role starts with its usual pages
    if new:
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="Someone already signs in with this email")
        record(db, user["sub"], "STAFF_ROLE_CHANGE" if "role" in new else "STAFF_UPDATE", details=u.email,
               entity_type="user", entity_id=u.id, old=old, new=new)
        db.commit()
    return serialize(u, _pages(db, [u.id])[u.id])


@router.post("/{user_id}/deactivate")
def deactivate(user_id: int, body: StaffReason, db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    u = _get(db, user_id, lock=True)
    if u.email == user["sub"]:
        raise HTTPException(status_code=403, detail="You cannot deactivate your own account")
    if not u.is_active:
        raise HTTPException(status_code=409, detail="This account is already deactivated")
    if u.role == "Owner" and _other_active_owners(db, u.id) == 0:
        raise HTTPException(status_code=409, detail="This is the only active Owner and cannot be deactivated")
    open_shift = db.query(models.CashierShift.id).filter(models.CashierShift.user_id == u.id, models.CashierShift.status == "open").first()
    if open_shift:
        raise HTTPException(status_code=409, detail="This person has an open shift. Close the shift (My Shift) first.")
    u.is_active, u.deactivated_at, u.deactivated_by, u.deactivation_reason = False, models.utcnow(), user.get("uid"), body.reason
    u.token_version += 1  # signs them out everywhere
    record(db, user["sub"], "STAFF_DEACTIVATE", details=u.email, entity_type="user", entity_id=u.id,
           old={"is_active": True}, new={"is_active": False}, reason=body.reason)
    db.commit()
    return serialize(u, _pages(db, [u.id])[u.id])


@router.post("/{user_id}/activate")
def activate(user_id: int, db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    u = _get(db, user_id, lock=True)
    if u.is_active:
        raise HTTPException(status_code=409, detail="This account is already active")
    u.is_active, u.deactivated_at, u.deactivated_by, u.deactivation_reason = True, None, None, None
    record(db, user["sub"], "STAFF_ACTIVATE", details=u.email, entity_type="user", entity_id=u.id,
           old={"is_active": False}, new={"is_active": True})
    db.commit()
    return serialize(u, _pages(db, [u.id])[u.id])


@router.post("/{user_id}/reset-password")
def reset_password(user_id: int, body: PasswordReset, db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    """The Owner sets a new password (give it to the person privately). Their current sessions end."""
    u = _get(db, user_id, lock=True)
    if body.new_password.lower() == u.email.lower():
        raise HTTPException(status_code=422, detail="The password cannot be the email address")
    u.hashed_password = hash_password(body.new_password)
    u.token_version += 1
    record(db, user["sub"], "STAFF_PASSWORD_RESET", details=u.email, entity_type="user", entity_id=u.id)  # never the password
    db.commit()
    return {"id": u.id, "message": f"Password reset for {u.email}. Their open sessions have been signed out."}
