"""Double-entry ledger: chart of accounts, posting, reversal, periods and the statements built from posted entries.

Rules (checked here and again by the database, models.ledger):
  * an entry has at least two lines; every line is a positive debit OR a positive credit; debits = credits;
  * amounts are Decimal, rounded to paise (ROUND_HALF_UP); no floating point anywhere;
  * an automatic entry has a unique source_key, so one business event is posted once (a repeat is refused / skipped);
  * posted entries are never edited or deleted: reverse() posts the mirror entry and links the two;
  * entries cannot be dated in a closed accounting period (closing a month is Owner-only and only for past months).

Normal balances: assets and expenses are debit balances, liabilities, equity and revenue credit balances. "Sales
Returns" is a revenue account with a debit balance (it reduces revenue)."""
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import finance

A, E, L = models.LedgerAccount, models.JournalEntry, models.JournalLine
ZERO = Decimal("0.00")
DEBIT_NORMAL = ("asset", "expense")

# code, name, type, parent code, system key (None = heading)
CHART = [
    ("1000", "Assets", "asset", None, None),
    ("1010", "Cash in Hand", "asset", "1000", "cash"),
    ("1020", "Bank Account", "asset", "1000", "bank"),
    ("1030", "UPI Clearing", "asset", "1000", "upi_clearing"),
    ("1040", "Card Clearing", "asset", "1000", "card_clearing"),
    ("1100", "Customer Receivables", "asset", "1000", "receivables"),
    ("1200", "Inventory", "asset", "1000", "inventory"),
    ("1300", "Input GST", "asset", "1000", "input_gst"),
    ("1900", "Other Current Assets", "asset", "1000", "other_assets"),
    ("2000", "Liabilities", "liability", None, None),
    ("2010", "Supplier Payables", "liability", "2000", "payables"),
    ("2020", "Goods Received Not Invoiced", "liability", "2000", "grni"),
    ("2100", "GST Payable", "liability", "2000", "gst_payable"),
    ("2200", "Outstanding Expenses", "liability", "2000", "outstanding_expenses"),
    ("2900", "Other Current Liabilities", "liability", "2000", "other_liabilities"),
    ("3000", "Equity", "equity", None, None),
    ("3010", "Owner Capital", "equity", "3000", "capital"),
    ("3020", "Owner Drawings", "equity", "3000", "drawings"),
    ("3100", "Retained Earnings", "equity", "3000", "retained_earnings"),
    ("3200", "Opening Balance Equity", "equity", "3000", "opening_balance"),
    ("4000", "Revenue", "revenue", None, None),
    ("4010", "Sales Revenue", "revenue", "4000", "sales"),
    ("4020", "Sales Returns", "revenue", "4000", "sales_returns"),
    ("4100", "Other Operating Income", "revenue", "4000", "other_operating_income"),
    ("4200", "Other Income", "revenue", "4000", "other_income"),
    ("5000", "Cost of Sales", "expense", None, None),
    ("5010", "Cost of Goods Sold", "expense", "5000", "cogs"),
    ("5020", "Inventory Write-offs", "expense", "5000", "write_off"),
    ("6000", "Operating Expenses", "expense", None, None),
    ("6010", "Rent", "expense", "6000", "exp_rent"),
    ("6020", "Staff Salaries", "expense", "6000", "exp_salaries"),
    ("6030", "Electricity & Utilities", "expense", "6000", "exp_utilities"),
    ("6040", "Transportation", "expense", "6000", "exp_transport"),
    ("6050", "Maintenance", "expense", "6000", "exp_maintenance"),
    ("6060", "Marketing", "expense", "6000", "exp_marketing"),
    ("6070", "Supplies & Packaging", "expense", "6000", "exp_supplies"),
    ("6080", "Bank Charges", "expense", "6000", "exp_bank_charges"),
    ("6090", "Taxes & Fees", "expense", "6000", "exp_taxes_fees"),
    ("6900", "Other Operating Expenses", "expense", "6000", "exp_other"),
]
TYPE_LABEL = {"asset": "Assets", "liability": "Liabilities", "equity": "Equity", "revenue": "Revenue", "expense": "Expenses"}


def money(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ensure_chart(db: Session) -> None:
    """Create the standard accounts that are missing (by code). Idempotent; existing accounts are never changed."""
    have = {c for (c,) in db.query(A.code).all()}
    if all(row[0] in have for row in CHART):
        return
    ids = dict(db.query(A.code, A.id).all())
    for code, name, typ, parent, key in CHART:
        if code in have:
            continue
        acc = A(code=code, name=name, account_type=typ, parent_id=ids.get(parent), is_group=key is None, system_key=key)
        db.add(acc)
        db.flush()
        ids[code] = acc.id


def account(db: Session, key: str) -> models.LedgerAccount:
    ensure_chart(db)
    acc = db.query(A).filter(A.system_key == key).first()
    if acc is None:
        raise HTTPException(status_code=500, detail=f"Ledger account '{key}' is missing")
    return acc


def period_of(d: date) -> str:
    return f"{d:%Y-%m}"


def check_open(db: Session, d: date) -> None:
    p = db.get(models.AccountingPeriod, period_of(d))
    if p is not None and p.status == "closed":
        raise HTTPException(status_code=409, detail=f"The accounting period {period_of(d)} is closed: nothing can be recorded on "
                                                    f"{d:%d %b %Y}. The Owner can reopen it.")


def _validate(lines: list[tuple[int, Decimal, Decimal, str | None]]) -> None:
    if len(lines) < 2:
        raise HTTPException(status_code=422, detail="A journal entry needs at least two lines")
    for _acc, dr, cr, _d in lines:
        if dr < 0 or cr < 0:
            raise HTTPException(status_code=422, detail="Amounts cannot be negative")
        if (dr > 0) == (cr > 0):
            raise HTTPException(status_code=422, detail="Each line is either a debit or a credit (not both, not zero)")
    d, c = sum(x[1] for x in lines), sum(x[2] for x in lines)
    if d != c:
        raise HTTPException(status_code=422, detail=f"The entry does not balance: debit ₹{d} ≠ credit ₹{c}")


def post(db: Session, *, entry_date: date, description: str, source_type: str, source_id: int | None,
         lines: list[tuple[str | int, Decimal, Decimal] | tuple[str | int, Decimal, Decimal, str | None]],
         source_key: str | None = None, actor_id: int | None = None, historical: bool = False,
         reverses: models.JournalEntry | None = None) -> models.JournalEntry | None:
    """Post a balanced entry in the caller's transaction. Lines: (account system key or account id, debit, credit[, note]).
    Zero lines are dropped. Returns None when source_key was already posted (the event is never posted twice)."""
    if source_key and db.query(E.id).filter(E.source_key == source_key).first():
        return None
    check_open(db, entry_date)
    resolved: list[tuple[int, Decimal, Decimal, str | None]] = []
    for ln in lines:
        key, dr, cr = ln[0], money(ln[1]), money(ln[2])
        note = ln[3] if len(ln) > 3 else None
        if dr == 0 and cr == 0:
            continue
        acc = account(db, key) if isinstance(key, str) else db.get(A, key)
        if acc is None or acc.is_group:
            raise HTTPException(status_code=422, detail="Post to a ledger account, not a heading")
        if not acc.is_active and not reverses:
            raise HTTPException(status_code=422, detail=f"Account {acc.code} {acc.name} is inactive")
        if dr < 0 or cr < 0:
            raise HTTPException(status_code=422, detail="Amounts cannot be negative")
        resolved.append((acc.id, dr, cr, note))
    _validate(resolved)
    e = E(entry_date=entry_date, period=period_of(entry_date), description=description[:300], source_type=source_type,
          source_id=source_id, source_key=source_key, status="draft", created_by=actor_id, is_historical=historical,
          reverses_id=reverses.id if reverses is not None else None)
    db.add(e)
    db.flush()
    for acc_id, dr, cr, note in resolved:
        db.add(L(entry_id=e.id, account_id=acc_id, debit=dr, credit=cr, description=(note or None) and note[:300]))
    db.flush()
    e.status, e.posted_by, e.posted_at = "posted", actor_id, models.utcnow()
    db.flush()   # the database trigger checks the balance again here
    return e


def reverse(db: Session, entry: models.JournalEntry, *, on: date, reason: str, actor_id: int | None,
            source_key: str | None = None) -> models.JournalEntry | None:
    """Post the mirror of a posted entry (debits become credits) dated `on`, and link the two. Once only."""
    if entry.status != "posted":
        raise HTTPException(status_code=409, detail="Only a posted entry can be reversed")
    if entry.reversed_by_id is not None:
        if source_key:
            return None
        raise HTTPException(status_code=409, detail=f"JE-{entry.id:06d} has already been reversed")
    lines = [(ln.account_id, ln.credit, ln.debit, ln.description) for ln in db.query(L).filter(L.entry_id == entry.id).order_by(L.id)]
    rev = post(db, entry_date=on, description=f"Reversal of JE-{entry.id:06d}: {reason}"[:300], source_type=entry.source_type,
               source_id=entry.source_id, lines=lines, source_key=source_key or f"reversal:{entry.id}", actor_id=actor_id,
               reverses=entry)
    if rev is not None:
        entry.reversed_by_id = rev.id
        db.flush()
    return rev


def active_entry(db: Session, source_type: str, source_id: int, event: str) -> models.JournalEntry | None:
    """The latest posted, not reversed entry of a business record's event (e.g. an expense's current posting)."""
    return (db.query(E).filter(E.source_type == source_type, E.source_id == source_id, E.status == "posted",
                               E.reversed_by_id.is_(None), E.reverses_id.is_(None), E.source_key.like(f"{source_type}:{source_id}:{event}%"))
            .order_by(E.id.desc()).first())


# ------------------------------------------------------------------------------------------------------- reading

def ref(e: models.JournalEntry) -> str:
    return f"JE-{e.id:06d}"


def serialize_entry(db: Session, e: models.JournalEntry, accounts: dict[int, models.LedgerAccount] | None = None) -> dict:
    lines = db.query(L).filter(L.entry_id == e.id).order_by(L.id).all()
    accounts = accounts or {a.id: a for a in db.query(A).filter(A.id.in_([x.account_id for x in lines] or [-1]))}
    return {"id": e.id, "ref": ref(e), "date": e.entry_date.isoformat(), "period": e.period, "description": e.description,
            "source_type": e.source_type, "source_id": e.source_id, "status": e.status, "is_historical": e.is_historical,
            "reverses": f"JE-{e.reverses_id:06d}" if e.reverses_id else None,
            "reversed_by": f"JE-{e.reversed_by_id:06d}" if e.reversed_by_id else None,
            "posted_at": e.posted_at.isoformat() if e.posted_at else None,
            "total": float(sum((x.debit for x in lines), ZERO)),
            "lines": [{"account_id": x.account_id, "code": accounts[x.account_id].code, "account": accounts[x.account_id].name,
                       "debit": float(x.debit), "credit": float(x.credit), "description": x.description} for x in lines]}


def balances(db: Session, *, start: date | None = None, end: date | None = None) -> dict[int, tuple[Decimal, Decimal]]:
    """Per account: (total debit, total credit) of posted lines dated in [start, end] (open ends allowed)."""
    q = (db.query(L.account_id, func.coalesce(func.sum(L.debit), 0), func.coalesce(func.sum(L.credit), 0))
         .join(E, E.id == L.entry_id).filter(E.status == "posted"))
    if start:
        q = q.filter(E.entry_date >= start)
    if end:
        q = q.filter(E.entry_date <= end)
    return {aid: (money(d), money(c)) for aid, d, c in q.group_by(L.account_id).all()}


def signed(acc: models.LedgerAccount, dr: Decimal, cr: Decimal) -> Decimal:
    """Balance in the account's normal direction (positive = normal)."""
    return dr - cr if acc.account_type in DEBIT_NORMAL else cr - dr


def trial_balance(db: Session, as_of: date) -> dict:
    ensure_chart(db)
    bal = balances(db, end=as_of)
    rows, td, tc = [], ZERO, ZERO
    for acc in db.query(A).filter(A.is_group.is_(False)).order_by(A.code):
        dr, cr = bal.get(acc.id, (ZERO, ZERO))
        net = dr - cr
        if net == 0 and dr == 0:
            continue
        d, c = (net, ZERO) if net > 0 else (ZERO, -net)
        td, tc = td + d, tc + c
        rows.append({"account_id": acc.id, "code": acc.code, "name": acc.name, "type": acc.account_type, "debit": float(d), "credit": float(c)})
    return {"as_of": as_of.isoformat(), "rows": rows, "total_debit": float(td), "total_credit": float(tc), "balanced": td == tc}


def general_ledger(db: Session, account_id: int, start: date, end: date, page: int, page_size: int) -> dict:
    acc = db.get(A, account_id)
    if acc is None or acc.is_group:
        raise HTTPException(status_code=404, detail="Ledger account not found")
    before = balances(db, end=date.fromordinal(start.toordinal() - 1)).get(acc.id, (ZERO, ZERO))
    opening = signed(acc, *before)
    q = (db.query(L, E).join(E, E.id == L.entry_id).filter(E.status == "posted", L.account_id == acc.id,
                                                          E.entry_date >= start, E.entry_date <= end)
         .order_by(E.entry_date, E.id, L.id))
    total = q.count()
    rows = q.all()
    running = opening
    out = []
    for ln, e in rows:
        running += signed(acc, ln.debit, ln.credit)
        out.append({"date": e.entry_date.isoformat(), "entry_id": e.id, "ref": ref(e), "description": ln.description or e.description,
                    "source_type": e.source_type, "source_id": e.source_id, "debit": float(ln.debit), "credit": float(ln.credit),
                    "balance": float(running)})
    pages = max(1, -(-total // page_size))
    page = min(page, pages)
    return {"account": {"id": acc.id, "code": acc.code, "name": acc.name, "type": acc.account_type},
            "date_from": start.isoformat(), "date_to": end.isoformat(), "opening_balance": float(opening),
            "closing_balance": float(running), "items": out[(page - 1) * page_size: page * page_size], "total": total,
            "page": page, "page_size": page_size, "pages": pages}


def _sum(db: Session, bal, keys_or_type, accounts) -> Decimal:
    return sum((signed(a, *bal.get(a.id, (ZERO, ZERO))) for a in accounts if keys_or_type(a)), ZERO)


def profit_and_loss(db: Session, start: date, end: date) -> dict:
    ensure_chart(db)
    bal = balances(db, start=start, end=end)
    accounts = db.query(A).filter(A.is_group.is_(False)).order_by(A.code).all()

    def lines(pred):
        out = []
        for a in accounts:
            if pred(a):
                v = signed(a, *bal.get(a.id, (ZERO, ZERO)))
                if v != 0:
                    out.append({"code": a.code, "name": a.name, "amount": float(v)})
        return out
    sales = _sum(db, bal, lambda a: a.system_key == "sales", accounts)
    returns = -_sum(db, bal, lambda a: a.system_key == "sales_returns", accounts)   # debit balance: reduces revenue
    other_income = _sum(db, bal, lambda a: a.account_type == "revenue" and a.system_key not in ("sales", "sales_returns"), accounts)
    net_revenue = sales - returns
    cost = _sum(db, bal, lambda a: a.account_type == "expense" and a.system_key in ("cogs", "write_off"), accounts)
    gross = net_revenue - cost
    opex = _sum(db, bal, lambda a: a.account_type == "expense" and a.system_key not in ("cogs", "write_off"), accounts)
    net = gross + other_income - opex
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "basis": "accrual, from posted journal entries",
            "sales_revenue": float(sales), "sales_returns": float(returns), "net_revenue": float(net_revenue),
            "cost_of_sales": float(cost), "cost_lines": lines(lambda a: a.system_key in ("cogs", "write_off")),
            "gross_profit": float(gross), "other_income": float(other_income),
            "other_income_lines": lines(lambda a: a.account_type == "revenue" and a.system_key not in ("sales", "sales_returns")),
            "operating_expenses": float(opex),
            "expense_lines": lines(lambda a: a.account_type == "expense" and a.system_key not in ("cogs", "write_off")),
            "net_profit": float(net)}


def balance_sheet(db: Session, as_of: date) -> dict:
    ensure_chart(db)
    bal = balances(db, end=as_of)
    accounts = db.query(A).filter(A.is_group.is_(False)).order_by(A.code).all()
    section = {}
    for typ in ("asset", "liability", "equity"):
        rows = [{"code": a.code, "name": a.name, "amount": float(signed(a, *bal.get(a.id, (ZERO, ZERO))))}
                for a in accounts if a.account_type == typ and bal.get(a.id)]
        section[typ] = rows
    earnings = _sum(db, bal, lambda a: a.account_type == "revenue", accounts) - _sum(db, bal, lambda a: a.account_type == "expense", accounts)
    assets = sum((Decimal(str(r["amount"])) for r in section["asset"]), ZERO)
    liabilities = sum((Decimal(str(r["amount"])) for r in section["liability"]), ZERO)
    equity = sum((Decimal(str(r["amount"])) for r in section["equity"]), ZERO) + earnings
    warnings = []
    inv = next((r for r in section["asset"] if r["code"] == "1200"), None)
    if inv and inv["amount"] < 0:
        warnings.append("Inventory is negative: goods sold earlier than their purchase cost was recorded (stock counted before "
                        "the ledger, without a value). Record the opening stock value with an opening-balance entry.")
    return {"as_of": as_of.isoformat(), "assets": section["asset"], "liabilities": section["liability"], "equity": section["equity"],
            "current_earnings": float(earnings), "total_assets": float(assets), "total_liabilities": float(liabilities),
            "total_equity": float(equity), "balanced": assets == liabilities + equity, "warnings": warnings}


def period_status(db: Session, months: int = 12) -> list[dict]:
    t = finance.today_ist()
    rows = {p.period: p for p in db.query(models.AccountingPeriod).all()}
    used = defaultdict(int)
    for per, n in db.query(E.period, func.count(E.id)).filter(E.status == "posted").group_by(E.period).all():
        used[per] = n
    out = []
    y, m = t.year, t.month
    for _ in range(months):
        key = f"{y:04d}-{m:02d}"
        p = rows.get(key)
        out.append({"period": key, "status": p.status if p else "open", "entries": used.get(key, 0),
                    "closed_at": p.closed_at.isoformat() if p and p.closed_at else None, "current": key == period_of(t)})
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out
