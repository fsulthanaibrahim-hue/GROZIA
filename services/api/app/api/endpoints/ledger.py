"""Double-entry ledger (logic: app.services.ledger and app.services.postings). Everyone here has the Accounts page
(Owner, Accountant); Store Managers and Cashiers get 403.

  GET  /api/ledger/accounts                 chart of accounts with balances
  POST /api/ledger/accounts                 add an account under a heading             (Owner, Accountant)
  PATCH /api/ledger/accounts/{id}           rename / describe / (de)activate           (Owner, Accountant; system accounts stay active)
  GET  /api/ledger/journals                 journal entries (search, source, dates)
  GET  /api/ledger/journals/{id}            one entry with its lines
  POST /api/ledger/journals                 a manual entry (balanced, posted at once)  (Owner, Accountant)
  POST /api/ledger/journals/{id}/reverse    reverse a posted entry                     (Owner, Accountant)
  GET  /api/ledger/trial-balance | general-ledger | pnl | balance-sheet
  GET  /api/ledger/periods                  months and their status
  POST /api/ledger/periods/{YYYY-MM}/close | reopen                                    (Owner only)
  GET  /api/ledger/history                  preview: what posting the older records would create (nothing is saved)
  POST /api/ledger/history                  post them                                  (Owner only)
Posted entries are never edited or deleted (the database refuses it); corrections are reversals."""
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app import models
from app.db.session import get_db
from app.services import costing, finance, ledger, postings
from app.services.accounts import ACCOUNTS
from app.services.audit import record
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter(prefix="/api/ledger")
A, E = models.LedgerAccount, models.JournalEntry


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AccountIn(_In):
    code: str = Field(pattern=r"^\d{4,6}$")
    name: str = Field(min_length=2, max_length=80)
    parent_code: str = Field(pattern=r"^\d{4}$")
    description: Optional[str] = Field(default=None, max_length=300)


class AccountEditIn(_In):
    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    description: Optional[str] = Field(default=None, max_length=300)
    is_active: Optional[bool] = None


class LineIn(_In):
    account_id: int
    debit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    credit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    description: Optional[str] = Field(default=None, max_length=300)


class JournalIn(_In):
    entry_date: date
    description: str = Field(min_length=3, max_length=300)
    lines: list[LineIn] = Field(min_length=2, max_length=50)


class ReasonIn(_In):
    reason: str = Field(min_length=3, max_length=300)


def _uid(db: Session, user: dict) -> int:
    return db.query(models.User.id).filter(models.User.email == user["sub"]).scalar()


def _owner(user: dict, what: str) -> None:
    if user.get("role") != "Owner":
        raise HTTPException(status_code=403, detail=f"Only the Owner can {what}")


def _staff(user: dict) -> None:
    if user.get("role") not in ("Owner", "Accountant"):
        raise HTTPException(status_code=403, detail="Only the Owner or the Accountant can change the ledger")


def _range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    t = finance.today_ist()
    start, end = date_from or t.replace(day=1), date_to or t
    if start > end:
        raise HTTPException(status_code=422, detail="The start date is after the end date")
    return start, end


@router.get("/accounts")
def chart(as_of: date | None = None, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    ledger.ensure_chart(db)
    db.commit()
    bal = ledger.balances(db, end=as_of or finance.today_ist())
    used = {aid for (aid,) in db.query(models.JournalLine.account_id).distinct()}
    return [{"id": a.id, "code": a.code, "name": a.name, "type": a.account_type, "type_label": ledger.TYPE_LABEL[a.account_type],
             "parent_id": a.parent_id, "is_group": a.is_group, "is_active": a.is_active, "system": a.system_key is not None,
             "description": a.description, "has_entries": a.id in used,
             "balance": None if a.is_group else float(ledger.signed(a, *bal.get(a.id, (ledger.ZERO, ledger.ZERO))))}
            for a in db.query(A).order_by(A.code)]


@router.post("/accounts", status_code=201)
def add_account(body: AccountIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    _staff(user)
    ledger.ensure_chart(db)
    parent = db.query(A).filter(A.code == body.parent_code, A.is_group.is_(True)).first()
    if parent is None:
        raise HTTPException(status_code=422, detail="Choose a heading (1000 Assets, 2000 Liabilities, ...) as the parent")
    if db.query(A.id).filter(A.code == body.code).first():
        raise HTTPException(status_code=409, detail=f"Account code {body.code} is already used")
    acc = A(code=body.code, name=body.name, account_type=parent.account_type, parent_id=parent.id, description=body.description,
            created_by=_uid(db, user))
    db.add(acc)
    db.flush()
    record(db, user["sub"], "LEDGER_ACCOUNT_ADD", details=f"{acc.code} {acc.name} ({acc.account_type})", entity_type="ledger_account",
           entity_id=acc.id, new={"code": acc.code, "name": acc.name, "type": acc.account_type})
    db.commit()
    return {"id": acc.id, "code": acc.code, "name": acc.name, "type": acc.account_type}


@router.patch("/accounts/{account_id}")
def edit_account(account_id: int, body: AccountEditIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    _staff(user)
    acc = db.get(A, account_id)
    if acc is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if body.is_active is False and acc.system_key:
        raise HTTPException(status_code=409, detail="This account is used by automatic postings and stays active")
    old = {"name": acc.name, "description": acc.description, "is_active": acc.is_active}
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(acc, k, v)
    record(db, user["sub"], "LEDGER_ACCOUNT_EDIT", details=f"{acc.code} {acc.name}", entity_type="ledger_account", entity_id=acc.id,
           old=old, new={"name": acc.name, "description": acc.description, "is_active": acc.is_active})
    db.commit()
    return {"id": acc.id, "code": acc.code, "name": acc.name, "is_active": acc.is_active}


@router.get("/journals")
def journals(search: str = Query(default="", max_length=80), source_type: Optional[str] = Query(default=None, max_length=30),
             date_from: date | None = None, date_to: date | None = None, account_id: Optional[int] = None,
             p: PageParams | None = Depends(page_params), db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    q = db.query(E).filter(E.status == "posted")
    if date_from:
        q = q.filter(E.entry_date >= date_from)
    if date_to:
        q = q.filter(E.entry_date <= date_to)
    if source_type:
        q = q.filter(E.source_type == source_type)
    if account_id:
        q = q.filter(E.id.in_(db.query(models.JournalLine.entry_id).filter(models.JournalLine.account_id == account_id)))
    term = search.strip()
    if term:
        num = term.upper().removeprefix("JE-").lstrip("0")
        conds = [E.description.ilike(f"%{term}%")]
        if num.isdigit():
            conds.append(E.id == int(num))
        q = q.filter(or_(*conds))
    rows, total, p = paginate(q.order_by(E.entry_date.desc(), E.id.desc()), p or PageParams(1, 20))
    accounts = {a.id: a for a in db.query(A)}
    return envelope([ledger.serialize_entry(db, e, accounts) for e in rows], total, p)


@router.get("/journals/{entry_id}")
def journal(entry_id: int, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    e = db.get(E, entry_id)
    if e is None:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    return ledger.serialize_entry(db, e)


@router.post("/journals", status_code=201)
def manual_journal(body: JournalIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    _staff(user)
    if body.entry_date > finance.today_ist():
        raise HTTPException(status_code=422, detail="A journal entry cannot be dated in the future")
    uid = _uid(db, user)
    e = ledger.post(db, entry_date=body.entry_date, description=body.description, source_type="manual", source_id=None,
                    lines=[(ln.account_id, ln.debit, ln.credit, ln.description) for ln in body.lines], actor_id=uid)
    record(db, user["sub"], "JOURNAL_MANUAL", details=f"{ledger.ref(e)} {body.description}", entity_type="journal_entry", entity_id=e.id,
           new={"lines": [ln.model_dump(mode="json") for ln in body.lines], "date": body.entry_date.isoformat()})
    db.commit()
    return ledger.serialize_entry(db, e)


@router.post("/journals/{entry_id}/reverse", status_code=201)
def reverse_journal(entry_id: int, body: ReasonIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    _staff(user)
    e = db.query(E).filter(E.id == entry_id).with_for_update().first()
    if e is None:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    if e.reverses_id is not None:
        raise HTTPException(status_code=409, detail="This entry is itself a reversal")
    if e.source_type != "manual":
        raise HTTPException(status_code=409, detail="Automatic entries follow their business record: cancel the bill, void the "
                                                    "expense or cash entry instead (that reverses the entry)")
    rev = ledger.reverse(db, e, on=finance.today_ist(), reason=body.reason, actor_id=_uid(db, user))
    record(db, user["sub"], "JOURNAL_REVERSE", details=f"{ledger.ref(e)} reversed by {ledger.ref(rev)}", entity_type="journal_entry",
           entity_id=e.id, reason=body.reason)
    db.commit()
    return ledger.serialize_entry(db, rev)


@router.get("/trial-balance")
def trial_balance(as_of: date | None = None, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    return ledger.trial_balance(db, as_of or finance.today_ist())


@router.get("/general-ledger")
def general_ledger(account_id: int, date_from: date | None = None, date_to: date | None = None, page: int = Query(default=1, ge=1),
                   page_size: int = Query(default=50), db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    if page_size not in (10, 20, 50, 100):
        raise HTTPException(status_code=422, detail="page_size must be 10, 20, 50 or 100")
    start, end = _range(date_from, date_to)
    return ledger.general_ledger(db, account_id, start, end, page, page_size)


@router.get("/pnl")
def pnl(date_from: date | None = None, date_to: date | None = None, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    start, end = _range(date_from, date_to)
    return {**ledger.profit_and_loss(db, start, end), "completeness": completeness(db)}


@router.get("/balance-sheet")
def balance_sheet(as_of: date | None = None, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    return {**ledger.balance_sheet(db, as_of or finance.today_ist()), "completeness": completeness(db)}


def completeness(db: Session) -> dict:
    """Is everything in the ledger? Records without their entry (posted before the ledger existed) make statements partial."""
    B, R, X, C = models.Bill, models.ReturnRequest, models.Expense, models.CashMovement
    posted = lambda t: db.query(E.source_id).filter(E.source_type == t)  # noqa: E731
    missing = {"bills": db.query(B.id).filter(B.payment_status.in_(("paid", "cancelled")), ~B.id.in_(posted("bill"))).count(),
               "refunds": db.query(R.id).filter(R.status == "completed", ~R.id.in_(posted("refund"))).count(),
               "expenses": db.query(X.id).filter(~X.id.in_(posted("expense"))).count(),
               "cash_movements": db.query(C.id).filter(~C.id.in_(posted("cash_movement"))).count()}
    I = models.BillItem
    no_cost = db.query(I.id).join(B, B.id == I.bill_id).filter(B.payment_status == "paid", costing.LINE_COST.is_(None)).count()
    return {"unposted": missing, "complete": not any(missing.values()), "bill_lines_without_cost": no_cost}


@router.get("/periods")
def periods(db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    return ledger.period_status(db)


@router.post("/periods/{period}/{action}")
def set_period(period: str, action: Literal["close", "reopen"], db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    _owner(user, f"{action} an accounting period")
    try:
        y, m = (int(x) for x in period.split("-"))
        first = date(y, m, 1)
    except ValueError:
        raise HTTPException(status_code=422, detail="Give the period as YYYY-MM")
    t = finance.today_ist()
    if action == "close" and (first.year, first.month) >= (t.year, t.month):
        raise HTTPException(status_code=409, detail="Only a month that has ended can be closed")
    row = db.get(models.AccountingPeriod, ledger.period_of(first)) or models.AccountingPeriod(period=ledger.period_of(first), status="open")
    db.add(row)
    want = "closed" if action == "close" else "open"
    if row.status == want:
        raise HTTPException(status_code=409, detail=f"{row.period} is already {want}")
    row.status = want
    row.closed_by, row.closed_at = (_uid(db, user), models.utcnow()) if want == "closed" else (None, None)
    record(db, user["sub"], f"PERIOD_{action.upper()}", details=row.period, entity_type="accounting_period", entity_id=row.period)
    db.commit()
    return {"period": row.period, "status": row.status}


@router.get("/reconciliation")
def reconciliation(db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    """Books vs records: each ledger balance next to the same figure from the business records, with what explains any
    difference (app.services.reconciliation). Read only."""
    from app.services import reconciliation as rec
    ledger.ensure_chart(db)
    return rec.run(db)


@router.get("/history")
def history_preview(db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    """What posting the older records would create. Runs the real posting code, then rolls it back: nothing is saved."""
    ledger.ensure_chart(db)
    db.commit()
    try:
        out = postings.post_history(db, _uid(db, user))
        bal = ledger.trial_balance(db, finance.today_ist())
    finally:
        db.rollback()
    return {**out, "trial_balance_after": {"total_debit": bal["total_debit"], "total_credit": bal["total_credit"], "balanced": bal["balanced"]},
            "can_post": user.get("role") == "Owner"}


@router.post("/history")
def history_post(db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    _owner(user, "post the older records to the ledger")
    out = postings.post_history(db, _uid(db, user))
    record(db, user["sub"], "LEDGER_HISTORY_POST", details=f"{out['entries']} historical journal entries posted from their records",
           new=out["stats"])
    db.commit()
    return out
