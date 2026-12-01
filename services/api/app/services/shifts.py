"""Cashier shifts (My Shift): clock in with the opening cash, bill during the shift, clock out with a cash count.

Rules
  * One open shift per person (partial unique index uq_cashier_shifts_open_user, so two tabs cannot both open one).
  * A Cashier can only bill, hold bills and pay out refunds during an open shift (require_shift). Other roles may bill
    without one, as before; if they have an open shift their bills are linked to it.
  * The shift's figures are computed from the records, never typed in:
        cash sales     cash part of the shift's paid bills (bill_payments, what was kept: not the cash handed over)
        UPI / card     the shift's UPI / card parts (recorded separately, never counted as cash in the drawer)
        cash refunds   refunds this cashier paid in cash while the shift was open (return requests, refunded_at)
        expected cash  opening cash + cash sales - cash refunds
    Cancelled bills do not count (their cash went back to the customer).
  * Clock-out stores those figures with the counted cash and the difference (counted - expected). A closed shift is
    never edited; the Owner or Store Manager can close a shift that was left open, with the cash they counted.
"""

from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services.billing import bill_number, money
from app.services.finance import PAID

ZERO = Decimal("0.00")


def open_shift(db: Session, uid: int, lock: bool = False) -> models.CashierShift | None:
    q = db.query(models.CashierShift).filter(models.CashierShift.user_id == uid, models.CashierShift.status == "open")
    return (q.with_for_update() if lock else q).first()


def require_shift(db: Session, user: dict, uid: int) -> models.CashierShift | None:
    """The open shift to link a bill to. Cashiers must have one (409 otherwise); other roles may bill without one."""
    shift = open_shift(db, uid)
    if shift is None and user.get("role") == "Cashier":
        raise HTTPException(status_code=409, detail="Start your shift first: open My Shift and clock in with the opening cash.")
    return shift


def figures(db: Session, s: models.CashierShift) -> dict:
    """What the shift took in and paid out, from the bills and refunds (live for an open shift)."""
    B, P, R = models.Bill, models.BillPayment, models.ReturnRequest
    bills, total = db.query(func.count(B.id), func.coalesce(func.sum(B.total), 0)).filter(B.shift_id == s.id, PAID).one()
    by_method = dict(db.query(P.method, func.coalesce(func.sum(P.amount), 0)).join(B, B.id == P.bill_id)
                     .filter(B.shift_id == s.id, PAID).group_by(P.method).all())
    cancelled = db.query(func.count(B.id)).filter(B.shift_id == s.id, B.payment_status == "cancelled").scalar()
    end = s.closed_at or models.utcnow()
    refunds = (db.query(R.refund_method, func.count(R.id), func.coalesce(func.sum(R.refund_amount), 0))
               .filter(R.status == "completed", R.refunded_by == s.user_id, R.refunded_at >= s.opened_at, R.refunded_at <= end)
               .group_by(R.refund_method).all())
    refund_by = {m: (int(n), money(a)) for m, n, a in refunds}
    cash_sales = money(by_method.get("cash", 0))
    cash_refunds = refund_by.get("cash", (0, ZERO))[1]
    return {
        "bills": int(bills),
        "sales": money(total),
        "cash_sales": cash_sales,
        "upi_sales": money(by_method.get("upi", 0)),
        "card_sales": money(by_method.get("card", 0)),
        "cancelled_bills": int(cancelled),
        "refunds": sum((a for _, a in refund_by.values()), ZERO),
        "refund_count": sum(n for n, _ in refund_by.values()),
        "cash_refunds": cash_refunds,
        "expected_cash": money(s.opening_cash + cash_sales - cash_refunds),
    }


def _f(x) -> float | None:
    return None if x is None else float(x)


def serialize(db: Session, s: models.CashierShift, live: bool = True) -> dict:
    users = dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_({s.user_id, s.closed_by or s.user_id})).all())
    duration = int(((s.closed_at or models.utcnow()) - s.opened_at).total_seconds() // 60)
    out = {
        "id": s.id, "status": s.status, "cashier": users.get(s.user_id), "user_id": s.user_id,
        "opened_at": s.opened_at.isoformat(), "opening_cash": float(s.opening_cash), "opening_note": s.opening_note,
        "closed_at": s.closed_at.isoformat() if s.closed_at else None, "closed_by": users.get(s.closed_by) if s.closed_by else None,
        "closing_cash": _f(s.closing_cash), "closing_note": s.closing_note, "duration_minutes": duration,
    }
    if s.status == "closed":  # the snapshot taken at clock-out
        out["summary"] = {"bills": s.bills_count, "cash_sales": _f(s.cash_sales), "upi_sales": _f(s.upi_sales),
                          "card_sales": _f(s.card_sales), "cash_refunds": _f(s.cash_refunds),
                          "expected_cash": _f(s.expected_cash), "cash_difference": _f(s.cash_difference),
                          "result": cash_result(s.cash_difference)}
    if live or s.status == "open":
        f = figures(db, s)
        out["live"] = {k: (float(v) if isinstance(v, Decimal) else v) for k, v in f.items()}
    return out


def cash_result(diff: Decimal | None) -> str | None:
    if diff is None:
        return None
    return "matched" if diff == 0 else "short" if diff < 0 else "excess"


def recent_bills(db: Session, s: models.CashierShift, limit: int = 10) -> list[dict]:
    B = models.Bill
    rows = db.query(B).filter(B.shift_id == s.id).order_by(B.id.desc()).limit(limit).all()
    return [{"id": b.id, "bill_number": bill_number(b.id), "created_at": b.created_at.isoformat(), "total": float(b.total),
             "payment_method": b.payment_method, "payment_status": b.payment_status,
             "customer": b.customer.name if b.customer else None} for b in rows]


def close(db: Session, s: models.CashierShift, closing_cash: Decimal, note: str | None, actor_id: int) -> dict:
    """Snapshot the figures, store the count and close (caller holds the row lock and commits)."""
    f = figures(db, s)
    diff = money(closing_cash - f["expected_cash"])
    if diff != 0 and not note:
        raise HTTPException(status_code=422, detail=f"The counted cash is {'short' if diff < 0 else 'over'} by ₹{abs(diff)}. "
                                                    "Add a note explaining the difference before closing the shift.")
    s.status, s.closed_at, s.closed_by = "closed", models.utcnow(), actor_id
    s.closing_cash, s.closing_note = money(closing_cash), note
    s.bills_count, s.cash_sales, s.upi_sales, s.card_sales = f["bills"], f["cash_sales"], f["upi_sales"], f["card_sales"]
    s.cash_refunds, s.expected_cash, s.cash_difference = f["cash_refunds"], f["expected_cash"], diff
    return f


def ist_time(dt: datetime) -> str:
    from app.core.config import IST
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p")
