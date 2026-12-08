"""Customer accounts: credit sales, receipts, outstanding balances, statements and receivables ageing.

Rules (every figure comes from bills, receipts and their allocations; nothing is stored twice):

  sold on account   bills.credit_amount: the part of a completed bill the customer did not pay at the till.
                    Allowed only for a customer with a credit limit, within that limit, and while nothing is overdue.
                    Due on bills.due_date (bill date + the customer's credit_days unless the till chose a date).
  receipt           money the customer paid later (RCP-00001), allocated to their open bills, oldest due first unless
                    the bills are named. A receipt is never larger than what is owed (no advance payments yet) and is
                    voided, never deleted; a void puts the amounts back on the bills.
  outstanding       per bill: credit_amount - allocations of posted receipts. A cancelled bill owes nothing.
  ledger            the sale posts Dr Customer Receivables for the part on account (postings.bill_sale); a receipt
                    posts Dr Cash / UPI / Card clearing / Bank  Cr Customer Receivables; a void reverses it.
"""
from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import case, func, literal, select
from sqlalchemy.orm import Session

from app import models
from app.services import ledger
from app.services.finance import today_ist

B, C = models.Bill, models.Customer
R, A = models.CustomerReceipt, models.CustomerReceiptAllocation
D0 = Decimal("0")
RECEIPT_METHODS = ("cash", "card", "upi", "bank")
RECEIPT_PAY_ACCOUNT = {"cash": "cash", "upi": "upi_clearing", "card": "card_clearing", "bank": "bank"}
AGE_BUCKETS = (("not_due", "Not yet due"), ("d1_30", "1-30 days overdue"), ("d31_60", "31-60 days overdue"),
               ("d61_90", "61-90 days overdue"), ("d90_plus", "Over 90 days overdue"))

# receipts allocated to a bill (posted receipts only), usable inside any query on bills
ALLOCATED = (select(func.coalesce(func.sum(A.amount), 0)).join(R, R.id == A.receipt_id)
             .where(A.bill_id == B.id, R.status == "posted").correlate(B).scalar_subquery())
OUTSTANDING = case((B.payment_status == "cancelled", literal(0)), else_=B.credit_amount - ALLOCATED)


def receipt_number(rid: int) -> str:
    return f"RCP-{rid:05d}"


def money(x) -> Decimal:
    return ledger.money(x)


def bill_allocated(db: Session, bill_id: int) -> Decimal:
    return money(db.query(func.coalesce(func.sum(A.amount), 0)).join(R, R.id == A.receipt_id)
                 .filter(A.bill_id == bill_id, R.status == "posted").scalar())


def bill_outstanding(db: Session, b: models.Bill) -> Decimal:
    if b.payment_status == "cancelled" or not b.credit_amount:
        return D0
    return money(b.credit_amount) - bill_allocated(db, b.id)


def open_bills(db: Session, customer_id: int, as_of: date | None = None) -> list[dict]:
    """The customer's bills that still owe money, oldest due first."""
    as_of = as_of or today_ist()
    rows = (db.query(B.id, B.created_at, B.total, B.credit_amount, B.due_date, ALLOCATED.label("allocated"))
            .filter(B.customer_id == customer_id, B.payment_status == "paid", B.credit_amount > 0)
            .order_by(B.due_date, B.id).all())
    out = []
    for r in rows:
        owed = money(r.credit_amount) - money(r.allocated)
        if owed <= 0:
            continue
        overdue = max((as_of - r.due_date).days, 0)
        out.append({"bill_id": r.id, "bill_number": f"GZ-{r.id}", "created_at": r.created_at.isoformat(), "total": float(r.total),
                    "credit_amount": float(r.credit_amount), "received": float(money(r.allocated)), "outstanding": float(owed),
                    "due_date": r.due_date.isoformat(), "days_overdue": overdue, "overdue": overdue > 0})
    return out


def totals(db: Session, c: models.Customer, as_of: date | None = None) -> dict:
    bills = open_bills(db, c.id, as_of)
    owed = money(sum((Decimal(str(b["outstanding"])) for b in bills), D0))
    overdue = money(sum((Decimal(str(b["outstanding"])) for b in bills if b["overdue"]), D0))
    limit = money(c.credit_limit or 0)
    return {"credit_limit": float(limit), "credit_days": c.credit_days, "outstanding": float(owed), "overdue": float(overdue),
            "available_credit": float(max(limit - owed, D0)), "open_bills": len(bills),
            "oldest_due": bills[0]["due_date"] if bills else None}


def check_credit_sale(db: Session, c: models.Customer, amount: Decimal, due: date | None) -> date:
    """Validate a sale on account for this (locked) customer; returns the due date to store. Raises 409/422 with what
    to do. Called with the customer row locked FOR UPDATE, so two tills cannot both use the same available credit."""
    limit = money(c.credit_limit or 0)
    if limit <= 0:
        raise HTTPException(status_code=409, detail=f"{c.name} has no credit limit, so nothing can be sold on account. "
                                                    "The Owner, Manager or Accountant can set one on the customer's profile.")
    t = totals(db, c)
    if t["overdue"] > 0:
        raise HTTPException(status_code=409, detail=f"{c.name} has ₹{t['overdue']:.2f} overdue (oldest due {t['oldest_due']}). "
                                                    "Record their payment first, then sell on account again.")
    owed = Decimal(str(t["outstanding"]))
    if owed + amount > limit:
        raise HTTPException(status_code=409, detail=f"Over the credit limit: {c.name} owes ₹{owed:.2f} of a ₹{limit:.2f} limit, "
                                                    f"so at most ₹{max(limit - owed, D0):.2f} can go on account (this bill puts ₹{amount:.2f}).")
    today = today_ist()
    if due is None:
        return today + timedelta(days=c.credit_days if c.credit_days is not None else 30)
    if due < today or due > today + timedelta(days=365):
        raise HTTPException(status_code=422, detail="The due date must be between today and one year from today")
    return due


def plan_allocations(db: Session, customer_id: int, amount: Decimal, wanted: list | None) -> list[tuple[int, Decimal]]:
    """Which bills a receipt pays. Named bills: each amount must fit what that bill owes and they must add up to the
    receipt. Otherwise the oldest due bills first. A receipt larger than everything owed is refused."""
    owing = {b["bill_id"]: money(Decimal(str(b["outstanding"]))) for b in open_bills(db, customer_id)}
    total_owed = money(sum(owing.values(), D0))
    if total_owed <= 0:
        raise HTTPException(status_code=409, detail="This customer owes nothing, so there is nothing to receive.")
    if amount > total_owed:
        raise HTTPException(status_code=422, detail=f"The customer owes ₹{total_owed:.2f} in all; the receipt cannot be more "
                                                    f"than that (₹{amount:.2f} entered).")
    if wanted:
        plan, seen = [], set()
        for w in wanted:
            amt = money(w.amount)
            if w.bill_id in seen:
                raise HTTPException(status_code=422, detail=f"GZ-{w.bill_id} is listed twice")
            seen.add(w.bill_id)
            if w.bill_id not in owing:
                raise HTTPException(status_code=422, detail=f"GZ-{w.bill_id} is not an open bill of this customer")
            if amt > owing[w.bill_id]:
                raise HTTPException(status_code=422, detail=f"GZ-{w.bill_id} owes ₹{owing[w.bill_id]:.2f}; ₹{amt:.2f} cannot be applied to it")
            plan.append((w.bill_id, amt))
        applied = money(sum((a for _, a in plan), D0))
        if applied != amount:
            raise HTTPException(status_code=422, detail=f"The amounts applied to bills add up to ₹{applied:.2f}, "
                                                        f"but the receipt is ₹{amount:.2f}.")
        return plan
    plan, left = [], amount
    for bid, owed in owing.items():  # already oldest due first
        if left <= 0:
            break
        take = min(owed, left)
        plan.append((bid, take))
        left -= take
    return plan


def serialize_receipt(db: Session, r: models.CustomerReceipt) -> dict:
    emails = dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_({r.created_by, r.voided_by or r.created_by})).all())
    c = db.get(C, r.customer_id)
    allocs = db.query(A).filter(A.receipt_id == r.id).order_by(A.bill_id).all()
    return {"id": r.id, "number": receipt_number(r.id), "receipt_date": r.receipt_date.isoformat(), "amount": float(r.amount),
            "method": r.method, "reference": r.reference, "notes": r.notes, "status": r.status,
            "customer": {"id": c.id, "name": c.name, "phone": c.phone, "email": c.email},
            "allocations": [{"bill_id": a.bill_id, "bill_number": f"GZ-{a.bill_id}", "amount": float(a.amount)} for a in allocs],
            "created_by": emails.get(r.created_by), "created_at": r.created_at.isoformat(),
            "void": {"at": r.voided_at.isoformat(), "by": emails.get(r.voided_by), "reason": r.void_reason} if r.status == "voided" else None}


def statement(db: Session, c: models.Customer, date_from: date | None, date_to: date | None) -> dict:
    """Account statement: every sale on account (debit), cancellation of one (credit), receipt (credit) and receipt void
    (debit), dated, with an opening balance and a running balance. Dates are shop dates (IST)."""
    from app.services.postings import ist_date
    date_to = date_to or today_ist()
    events = []  # (date, when it happened, kind, ref, description, debit, credit)
    for b in db.query(B).filter(B.customer_id == c.id, B.credit_amount > 0).order_by(B.id):
        events.append((ist_date(b.created_at), b.created_at, "sale", f"GZ-{b.id}", f"Bill GZ-{b.id} on account (due {b.due_date.isoformat()})",
                       money(b.credit_amount), D0))
        if b.payment_status == "cancelled" and b.cancelled_at:
            events.append((ist_date(b.cancelled_at), b.cancelled_at, "bill_cancelled", f"GZ-{b.id}", f"Bill GZ-{b.id} cancelled", D0, money(b.credit_amount)))
    for r in db.query(R).filter(R.customer_id == c.id).order_by(R.id):
        events.append((r.receipt_date, r.created_at, "receipt", receipt_number(r.id), f"Payment received ({r.method.upper()})"
                       + (f", ref {r.reference}" if r.reference else ""), D0, money(r.amount)))
        if r.status == "voided" and r.voided_at:
            events.append((ist_date(r.voided_at), r.voided_at, "receipt_voided", receipt_number(r.id), f"{receipt_number(r.id)} voided: {r.void_reason}",
                           money(r.amount), D0))
    events.sort(key=lambda e: (e[0], e[1]))
    opening = money(sum((e[5] - e[6] for e in events if date_from and e[0] < date_from), D0))
    bal, lines = opening, []
    for e in events:
        if (date_from and e[0] < date_from) or e[0] > date_to:
            continue
        bal += e[5] - e[6]
        lines.append({"date": e[0].isoformat(), "kind": e[2], "reference": e[3], "description": e[4],
                      "debit": float(e[5]), "credit": float(e[6]), "balance": float(bal)})
    return {"customer": {"id": c.id, "name": c.name, "phone": c.phone, "email": c.email},
            "date_from": date_from.isoformat() if date_from else None, "date_to": date_to.isoformat(),
            "opening_balance": float(opening), "closing_balance": float(bal),
            "total_debit": float(sum((Decimal(str(x["debit"])) for x in lines), D0)),
            "total_credit": float(sum((Decimal(str(x["credit"])) for x in lines), D0)), "lines": lines}


def receivables(db: Session, as_of: date | None = None, search: str = "") -> dict:
    """Who owes the shop money, with ageing by due date."""
    as_of = as_of or today_ist()
    q = db.query(C).join(B, B.customer_id == C.id).filter(B.credit_amount > 0, B.payment_status == "paid").distinct()
    if search.strip():
        q = q.filter(C.name.ilike(f"%{search.strip()}%") | C.phone.like(f"%{search.strip()}%"))
    rows, grand = [], {k: D0 for k, _ in AGE_BUCKETS}
    for c in q.order_by(C.name, C.id).all():
        buckets = {k: D0 for k, _ in AGE_BUCKETS}
        for b in open_bills(db, c.id, as_of):
            d, amt = b["days_overdue"], Decimal(str(b["outstanding"]))
            key = "not_due" if d <= 0 else "d1_30" if d <= 30 else "d31_60" if d <= 60 else "d61_90" if d <= 90 else "d90_plus"
            buckets[key] += amt
        total = sum(buckets.values(), D0)
        if total <= 0:
            continue
        for k in grand:
            grand[k] += buckets[k]
        rows.append({"customer": {"id": c.id, "name": c.name, "phone": c.phone}, "credit_limit": float(c.credit_limit or 0),
                     **{k: float(v) for k, v in buckets.items()}, "total": float(total)})
    rows.sort(key=lambda r: -r["total"])
    return {"as_of": as_of.isoformat(), "buckets": [{"key": k, "label": lbl} for k, lbl in AGE_BUCKETS], "rows": rows,
            "totals": {**{k: float(v) for k, v in grand.items()}, "total": float(sum(grand.values(), D0))}}
