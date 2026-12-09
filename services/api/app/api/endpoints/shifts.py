"""HTTP routes for cashier shifts (My Shift); the rules live in app.services.shifts."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_any_page, require_page
from app.db.session import get_db
from app.schemas import ShiftCloseIn, ShiftOpenIn
from app.services import shifts
from app.services.billing import money
from app.services.notifications import current_user_id, notify, staff_with, user_pages
from app.services.returns import is_approver
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter(prefix="/api/shifts")


def _sees_all(db: Session, user: dict, uid: int) -> bool:
    """The Owner / Store Manager (who review the tills) and the Accounts page see every shift; others only their own."""
    return is_approver(db, user, uid) or "accounts" in user_pages(db, uid)


@router.get("/current")
def current_shift(db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    uid = current_user_id(db, user)
    s = shifts.open_shift(db, uid)
    last = None
    if s is None:
        prev = (db.query(models.CashierShift).filter(models.CashierShift.user_id == uid, models.CashierShift.status == "closed")
                .order_by(models.CashierShift.closed_at.desc()).first())
        last = shifts.serialize(db, prev, live=False) if prev else None
    held = db.query(models.HeldBill.id).filter(models.HeldBill.held_by == uid, models.HeldBill.status == "held").count()
    return {"shift": shifts.serialize(db, s) if s else None, "recent_bills": shifts.recent_bills(db, s) if s else [],
            "held": shifts.held_bills(db, s) if s else [], "last_closed": last, "held_bills": held,
            "required": shifts.can_sell(user), "can_sell": shifts.can_sell(user)}   # D1: every seller clocks in


@router.post("/open", status_code=201)
def open_shift(body: ShiftOpenIn, db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    shifts.require_seller(user)  # D1: a role that never sells (an Accountant) cannot open a shift (403)
    uid = current_user_id(db, user)
    if shifts.open_shift(db, uid):
        raise HTTPException(status_code=409, detail="Your shift is already open. Close it before starting a new one.")
    s = models.CashierShift(user_id=uid, status="open", opening_cash=money(body.opening_cash), opening_note=body.note or None)
    db.add(s)
    try:
        db.flush()
    except IntegrityError:  # another tab opened one at the same moment (unique open shift per user)
        db.rollback()
        raise HTTPException(status_code=409, detail="Your shift is already open. Close it before starting a new one.")
    db.add(models.AuditLog(user_email=user["sub"], action="SHIFT_OPEN", details=f"Shift #{s.id}: opening cash ₹{s.opening_cash}"))
    db.commit()
    return shifts.serialize(db, s)


@router.post("/{shift_id}/close")
def close_shift(shift_id: int, body: ShiftCloseIn, db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    """Clock out: the counted cash is compared with the expected cash; the figures are stored and never edited."""
    uid = current_user_id(db, user)
    s = db.query(models.CashierShift).filter(models.CashierShift.id == shift_id).with_for_update().first()
    if s is None or (s.user_id != uid and not is_approver(db, user, uid)):
        raise HTTPException(status_code=404, detail="Shift not found")
    if s.status != "open":
        raise HTTPException(status_code=409, detail="This shift is already closed. Closed shifts cannot be changed.")
    f = shifts.close(db, s, body.closing_cash, body.note or None, uid, body.expected_cash)
    who = db.query(models.User.email).filter(models.User.id == s.user_id).scalar()
    diff = s.cash_difference
    result = shifts.cash_result(diff)
    db.add(models.AuditLog(user_email=user["sub"], action="SHIFT_CLOSE",
                           details=f"Shift #{s.id} of {who}: expected ₹{s.expected_cash}, counted ₹{s.closing_cash}, "
                                   f"difference ₹{diff}" + (f" (closed by {user['sub']})" if s.user_id != uid else "")))
    text = "cash matched" if result == "matched" else f"₹{abs(diff)} {'short' if diff < 0 else 'excess'}"
    notify(db, set(staff_with(db, ("Owner", "Store Manager"), "billing")) - {uid}, kind="shift_closed",
           title=f"Shift closed: {who}", link="/shift",
           body=f"{f['bills']} bill(s). Expected ₹{s.expected_cash}, counted ₹{s.closing_cash}: {text}.",
           priority="normal" if result == "matched" else "high")
    if s.user_id != uid:  # tell the cashier someone else closed their shift
        notify(db, [s.user_id], kind="shift_closed", title="Your shift was closed", link="/shift",
               body=f"By {user['sub']}. Counted ₹{s.closing_cash}: {text}.")
    db.commit()
    return shifts.serialize(db, s)


@router.get("")
def list_shifts(scope: str = Query(default="mine", pattern="^(mine|all)$"), status: str | None = Query(default=None, pattern="^(open|closed)$"),
                p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                user: dict = Depends(require_any_page(["billing", "accounts"]))):
    uid = current_user_id(db, user)
    S = models.CashierShift
    q = db.query(S)
    if scope == "mine" or not _sees_all(db, user, uid):
        q = q.filter(S.user_id == uid)
    if status:
        q = q.filter(S.status == status)
    q = q.order_by(S.opened_at.desc(), S.id.desc())
    if p is None:
        return [shifts.serialize(db, s, live=False) for s in q.limit(50).all()]
    rows, total, p = paginate(q, p)
    return envelope([shifts.serialize(db, s, live=False) for s in rows], total, p)


@router.get("/{shift_id}")
def get_shift(shift_id: int, db: Session = Depends(get_db), user: dict = Depends(require_any_page(["billing", "accounts"]))):
    uid = current_user_id(db, user)
    s = db.get(models.CashierShift, shift_id)
    if s is None or (s.user_id != uid and not _sees_all(db, user, uid)):
        raise HTTPException(status_code=404, detail="Shift not found")
    return {**shifts.serialize(db, s), "bills": shifts.recent_bills(db, s), "held": shifts.held_bills(db, s)}
