"""Cashier shifts (My Shift): clock in with the opening cash, bill during the shift, clock out with a cash count.

Rules
  * One open shift per person (partial unique index uq_cashier_shifts_open_user, so two tabs cannot both open one).
  * Selling (checkout, holding a bill, completing a held bill) needs the seller's OWN open shift, for every role that
    sells: Owner, Store Manager and Cashier (require_sale_shift; owner decision D1, 2026-12-08). Every bill is linked
    to that shift. An Accountant never sells and cannot open a shift (403).
  * Paying out a refund keeps the earlier rule: a Cashier needs an open shift, other roles may pay out without one
    (require_shift); D1 deliberately did not change refunds.
  * The shift's figures are computed from the records, never typed in:
        cash sales     cash part of the shift's paid bills (bill_payments, what was kept: not the cash handed over)
        UPI / card     the shift's UPI / card parts (recorded separately, never counted as cash in the drawer)
        cash refunds   completed refunds paid in cash out of this shift's drawer (return_requests.refund_shift_id)
        cash receipts  cash customers paid towards their account at this till during the shift (customer_receipts)
        expected cash  opening cash + cash sales + cash receipts - cash refunds
    Every figure is read through the record's own link to the shift (bills.shift_id, refund_shift_id,
    customer_receipts.shift_id), never by time window, so nothing is counted twice or in the wrong drawer.
    Cancelled bills do not count (their cash went back to the customer); held bills are not sales; refunds count only
    once paid (status completed); UPI / card refunds never leave the drawer. GROZIA records no other cash pay-ins or
    pay-outs at the till, so there is nothing else to add or take away.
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


SELLING_ROLES = ("Owner", "Store Manager", "Cashier")
NO_SHIFT = "Start your shift first: open My Shift and clock in with the opening cash."
NOT_A_SELLER = "Your role cannot complete sales: only the Owner, Store Manager and Cashier sell at the till."


def can_sell(user: dict) -> bool:
    return user.get("role") in SELLING_ROLES


def require_seller(user: dict) -> None:
    """403 for a role that never sells (an Accountant), even if the Billing page was ticked for the account."""
    if not can_sell(user):
        raise HTTPException(status_code=403, detail=NOT_A_SELLER)


def require_sale_shift(db: Session, user: dict, uid: int) -> models.CashierShift:
    """The seller's own open shift, which every sale and held bill is linked to (D1). 403 for a role that never sells,
    409 when the seller has not clocked in. Only the user's own shift counts: another person's open shift does not."""
    require_seller(user)
    shift = open_shift(db, uid)
    if shift is None:
        raise HTTPException(status_code=409, detail=NO_SHIFT)
    return shift


def require_shift(db: Session, user: dict, uid: int) -> models.CashierShift | None:
    """Refund pay-outs only (unchanged by D1): Cashiers must have an open shift (409 otherwise); other roles may pay out
    without one, and if they have an open shift the refund is linked to it."""
    shift = open_shift(db, uid)
    if shift is None and user.get("role") == "Cashier":
        raise HTTPException(status_code=409, detail=NO_SHIFT)
    return shift


def figures(db: Session, s: models.CashierShift) -> dict:
    """What the shift took in and paid out, from the bills and refunds (live for an open shift)."""
    B, P, R = models.Bill, models.BillPayment, models.ReturnRequest
    bills, total = db.query(func.count(B.id), func.coalesce(func.sum(B.total), 0)).filter(B.shift_id == s.id, PAID).one()
    by_method = dict(db.query(P.method, func.coalesce(func.sum(P.amount), 0)).join(B, B.id == P.bill_id)
                     .filter(B.shift_id == s.id, PAID).group_by(P.method).all())
    cancelled = db.query(func.count(B.id)).filter(B.shift_id == s.id, B.payment_status == "cancelled").scalar()
    refunds = (db.query(R.refund_method, func.count(R.id), func.coalesce(func.sum(R.refund_amount), 0))
               .filter(R.status == "completed", R.refund_shift_id == s.id).group_by(R.refund_method).all())
    refund_by = {m: (int(n), money(a)) for m, n, a in refunds}
    cash_sales = money(by_method.get("cash", 0))
    cash_refunds = refund_by.get("cash", (0, ZERO))[1]
    CR = models.CustomerReceipt  # customers paying their account at the till during the shift
    receipts = dict(db.query(CR.method, func.coalesce(func.sum(CR.amount), 0))
                    .filter(CR.shift_id == s.id, CR.status == "posted").group_by(CR.method).all())
    cash_receipts = money(receipts.get("cash", 0))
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
        "cash_receipts": cash_receipts,
        "other_receipts": money(sum((v for m, v in receipts.items() if m != "cash"), ZERO)),
        "expected_cash": money(s.opening_cash + cash_sales + cash_receipts - cash_refunds),
    }


def _f(x) -> float | None:
    return None if x is None else float(x)


def serialize(db: Session, s: models.CashierShift, live: bool = True) -> dict:
    """opened_at / closed_at are ISO times with their offset (stored in UTC); the page shows them in IST. duration_minutes
    is clock-in to clock-out (closed) or to server_time (open): the page keeps an open shift's duration running from
    opened_at against server_time, so a wrong device clock cannot change it."""
    users = dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_({s.user_id, s.closed_by or s.user_id})).all())
    now = models.utcnow()
    duration = int(((s.closed_at or now) - s.opened_at).total_seconds() // 60)
    out = {"server_time": now.isoformat(),
        "id": s.id, "status": s.status, "cashier": users.get(s.user_id), "user_id": s.user_id,
        "opened_at": s.opened_at.isoformat(), "opening_cash": float(s.opening_cash), "opening_note": s.opening_note,
        "closed_at": s.closed_at.isoformat() if s.closed_at else None, "closed_by": users.get(s.closed_by) if s.closed_by else None,
        "closing_cash": _f(s.closing_cash), "closing_note": s.closing_note, "duration_minutes": duration,
    }
    if s.status == "closed":  # the snapshot taken at clock-out
        out["summary"] = {"bills": s.bills_count, "cash_sales": _f(s.cash_sales), "upi_sales": _f(s.upi_sales),
                          "card_sales": _f(s.card_sales), "cash_refunds": _f(s.cash_refunds), "cash_receipts": _f(s.cash_receipts),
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


def recent_bills(db: Session, s: models.CashierShift, limit: int = 200) -> list[dict]:
    """The shift's bills, newest first (completed and cancelled; held bills are not bills, see held_bills)."""
    B = models.Bill
    rows = db.query(B).filter(B.shift_id == s.id).order_by(B.id.desc()).limit(limit).all()
    return [{"id": b.id, "bill_number": bill_number(b.id), "created_at": b.created_at.isoformat(), "total": float(b.total),
             "payment_method": b.payment_method, "payment_status": b.payment_status,
             "customer": b.customer.name if b.customer else None} for b in rows]


def held_bills(db: Session, s: models.CashierShift) -> list[dict]:
    """Carts parked during this shift and still waiting (not sales: no money, stock or bill number yet)."""
    H = models.HeldBill
    rows = db.query(H).filter(H.shift_id == s.id, H.status == "held").order_by(H.created_at.desc(), H.id.desc()).limit(100).all()
    out = []
    for h in rows:
        out.append({"id": h.id, "reference": f"HB-{h.id:05d}", "created_at": h.created_at.isoformat(),
                    "customer_name": h.customer_name, "customer_phone": h.customer_phone,
                    "items": sum(int(i["quantity"]) for i in h.items)})
    return out


def close(db: Session, s: models.CashierShift, closing_cash: Decimal, note: str | None, actor_id: int,
          seen_expected: Decimal | None = None) -> dict:
    """Snapshot the figures, store the count and close (caller holds the row lock and commits).
    seen_expected: the expected cash the person was shown while counting. If a bill or refund landed since, the figures
    differ and nothing is closed: they must look at the new figures first (409)."""
    f = figures(db, s)
    if seen_expected is not None and money(seen_expected) != f["expected_cash"]:
        raise HTTPException(status_code=409, detail=f"The shift's figures changed while you were counting (a bill or refund was recorded). "
                                                    f"Expected cash is now ₹{f['expected_cash']}. Check the count again before closing.")
    diff = money(closing_cash - f["expected_cash"])
    if diff != 0 and len(note or "") < 3:
        raise HTTPException(status_code=422, detail=f"The counted cash is {'short' if diff < 0 else 'over'} by ₹{abs(diff)}. "
                                                    "Add a note explaining the difference before closing the shift.")
    s.status, s.closed_at, s.closed_by = "closed", models.utcnow(), actor_id
    s.closing_cash, s.closing_note = money(closing_cash), note
    s.bills_count, s.cash_sales, s.upi_sales, s.card_sales = f["bills"], f["cash_sales"], f["upi_sales"], f["card_sales"]
    s.cash_refunds, s.expected_cash, s.cash_difference = f["cash_refunds"], f["expected_cash"], diff
    s.cash_receipts = f["cash_receipts"]
    return f


def ist_time(dt: datetime) -> str:
    from app.core.config import IST
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p")
