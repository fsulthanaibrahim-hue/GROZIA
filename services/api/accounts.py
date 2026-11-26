"""Accountant module API: daily sales, profit & loss, expenses, cash verification and reports.

All endpoints need the "accounts" page. Figures come from finance.py, which reads the
existing billing tables - there is no second copy of sales data.
"""
import re
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

import finance
from pagination import PageParams, page_params, paginate, envelope, clamp
import finance_reports
import models
from auth_guard import require_page, require_role
from billing import bill_number
from database import get_db
from finance import money
from schemas import CashCorrectionIn, CashMovementIn, CashVerificationIn, ExpenseIn, VoidIn

router = APIRouter(prefix="/api/accounts")
ACCOUNTS = require_page("accounts")


def audit(db: Session, user: dict, action: str, details: str) -> None:
    db.add(models.AuditLog(user_email=user["sub"], action=action, details=details))


def user_id(db: Session, user: dict) -> int:
    u = db.query(models.User.id).filter(models.User.email == user["sub"]).first()
    if u is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    return u[0]


def date_range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    start = date_from or finance.today_ist()
    end = date_to or start
    finance.validate_range(start, end)
    return start, end


def emails(db: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_(ids)).all())


# ============================================================================ overview

@router.get("/overview")
def overview(db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    """Today at a glance, for the Accountant dashboard."""
    today = finance.today_ist()
    week_start = today - timedelta(days=today.weekday())
    days = finance.daily_totals(db, week_start, today)
    week, _ = finance.aggregate(days, "day", week_start, today)
    current = (db.query(models.CashVerification)
               .filter(models.CashVerification.business_date == today, models.CashVerification.is_current.is_(True))
               .first())
    return {
        "date": today.isoformat(),
        "today": finance.pnl(days[today]),
        "week_to_date": finance.pnl(week),
        "cash_verification": {"status": current.status, "difference": float(current.difference)} if current else None,
        "products_without_cost": db.query(models.Product).filter(models.Product.is_active.is_(True),
                                                                 models.Product.cost_price.is_(None)).count(),
    }


# ============================================================================ daily sales

@router.get("/sales")
def sales(
    date_from: date | None = None,
    date_to: date | None = None,
    payment_method: str | None = Query(default=None, pattern="^(cash|card|upi)$"),
    status: str | None = Query(default=None, max_length=20),
    search: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    p: PageParams | None = Depends(page_params),
    db: Session = Depends(get_db),
    user: dict = Depends(ACCOUNTS),
):
    start, end = date_range(date_from, date_to)
    lo, hi = finance.bounds(start, end)
    days = finance.daily_totals(db, start, end)
    total, _ = finance.aggregate(days, "day", start, end)

    B, I = models.Bill, models.BillItem
    q = db.query(B).outerjoin(models.Customer, B.customer_id == models.Customer.id).filter(B.created_at >= lo, B.created_at < hi)
    if payment_method:
        q = q.filter(B.payment_method == payment_method)
    if status:
        q = q.filter(B.payment_status == status)
    term = search.strip()
    if term:
        num = re.fullmatch(r"(?i)gz-?0*(\d{1,9})", term)
        digits = re.sub(r"\D", "", term)
        if num:
            q = q.filter(B.id == int(num.group(1)))
        elif digits and digits == term:
            conds = [models.Customer.phone.like(f"%{digits}%")]
            if len(digits) <= 9:
                conds.append(B.id == int(digits))
            q = q.filter(or_(*conds))
        else:
            q = q.filter(models.Customer.name.ilike(f"%{term}%"))
    count = q.count()
    if p is not None:
        p = clamp(p, count)
        offset, limit = p.offset, p.page_size
    bills = q.options(selectinload(B.customer)).order_by(B.created_at.desc()).offset(offset).limit(limit).all()
    tax = dict(db.query(I.bill_id, func.coalesce(func.sum(I.tax_amount), 0))
               .filter(I.bill_id.in_([b.id for b in bills])).group_by(I.bill_id).all()) if bills else {}
    statuses = [s for (s,) in db.query(B.payment_status).filter(B.created_at >= lo, B.created_at < hi).distinct().all()]

    verification = None
    if start == end:
        v = (db.query(models.CashVerification)
             .filter(models.CashVerification.business_date == start, models.CashVerification.is_current.is_(True)).first())
        if v:
            # Has anything cash-related been recorded or changed for this day since the count?
            now_expected = finance.expected_cash(money(v.opening_cash), finance.cash_figures(db, start))
            verification = {"id": v.id, "status": v.status, "difference": float(v.difference),
                            "expected_cash": float(v.expected_cash), "actual_cash": float(v.actual_cash),
                            "verified_at": v.verified_at.isoformat(),
                            "verified_by": emails(db, {v.verified_by}).get(v.verified_by),
                            "corrected": v.supersedes_id is not None,
                            "figures_changed": now_expected != money(v.expected_cash)}

    data = {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "summary": finance.pnl(total),
        "statuses": sorted(statuses),
        "verification": verification,
        "total_count": count,
        "transactions": [
            {
                "id": b.id,
                "bill_number": bill_number(b.id),
                "created_at": b.created_at.isoformat(),
                "customer_name": b.customer.name if b.customer else None,
                "customer_phone": b.customer.phone if b.customer else None,
                "payment_method": b.payment_method,
                "payment_status": b.payment_status,
                "payment_reference": b.payment_reference,
                "subtotal": float(b.subtotal),
                "discount": float(b.discount_total),
                "tax": float(money(tax.get(b.id, 0))),
                "total": float(b.total),
                "cashier": b.cashier_email,
            }
            for b in bills
        ],
    }
    if p is None:
        return data
    return envelope(data.pop("transactions"), count, p, **data)


# ============================================================================ profit & loss

@router.get("/pnl")
def profit_and_loss(
    date_from: date | None = None,
    date_to: date | None = None,
    group: str = Query(default="day", pattern="^(day|week|month)$"),
    db: Session = Depends(get_db),
    user: dict = Depends(ACCOUNTS),
):
    start, end = date_range(date_from, date_to)
    total, series = finance.aggregate(finance.daily_totals(db, start, end), group, start, end)
    missing = (db.query(models.Product.id, models.Product.name)
               .filter(models.Product.is_active.is_(True), models.Product.cost_price.is_(None))
               .order_by(models.Product.name).all())
    return {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "group": group,
        "totals": finance.pnl(total),
        "series": series,
        "products_without_cost": [{"id": i, "name": n} for i, n in missing],
    }


# ============================================================================ expenses

def serialize_expense(e: models.Expense, who: dict[int, str]) -> dict:
    return {
        "id": e.id, "expense_date": e.expense_date.isoformat(), "category": e.category, "description": e.description,
        "amount": float(e.amount), "payment_mode": e.payment_mode,
        "created_by": who.get(e.created_by), "created_at": e.created_at.isoformat(),
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
        "voided": e.voided_at is not None, "void_reason": e.void_reason,
        "voided_by": who.get(e.voided_by) if e.voided_by else None,
    }


@router.get("/expenses")
def list_expenses(date_from: date | None = None, date_to: date | None = None, category: str | None = None,
                  include_void: bool = False, p: PageParams | None = Depends(page_params),
                  db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    start, end = date_range(date_from, date_to)
    E = models.Expense
    q = db.query(E).filter(E.expense_date >= start, E.expense_date <= end)
    if category:
        q = q.filter(E.category == category)
    # Totals cover every active expense in the filter, not just the page shown.
    active_count, active_total = (q.filter(E.voided_at.is_(None))
                                  .with_entities(func.count(E.id), func.coalesce(func.sum(E.amount), 0)).one())
    if not include_void:
        q = q.filter(E.voided_at.is_(None))
    q = q.order_by(E.expense_date.desc(), E.id.desc())
    if p is None:
        rows, total = q.all(), None
    else:
        rows, total, p = paginate(q, p)
    who = emails(db, {r.created_by for r in rows} | {r.voided_by for r in rows if r.voided_by})
    out = [serialize_expense(r, who) for r in rows]
    if p is None:
        return out
    return envelope(out, total, p, active_count=active_count, active_total=float(money(active_total)))


def not_in_future(d: date, what: str) -> None:
    if d > finance.today_ist():
        raise HTTPException(status_code=422, detail=f"{what} cannot be in the future")


@router.post("/expenses", status_code=201)
def create_expense(body: ExpenseIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    not_in_future(body.expense_date, "The expense date")
    uid = user_id(db, user)
    e = models.Expense(**body.model_dump(), created_by=uid)
    db.add(e)
    db.flush()
    audit(db, user, "CREATE_EXPENSE", f"#{e.id} {body.expense_date} {body.category} Rs.{body.amount} ({body.payment_mode})")
    db.commit()
    return serialize_expense(e, {uid: user["sub"]})


@router.put("/expenses/{expense_id}")
def update_expense(expense_id: int, body: ExpenseIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    e = db.get(models.Expense, expense_id)
    if e is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    if e.voided_at is not None:
        raise HTTPException(status_code=409, detail="A voided expense cannot be edited")
    not_in_future(body.expense_date, "The expense date")
    before = f"{e.expense_date} {e.category} Rs.{e.amount} ({e.payment_mode})"
    for k, v in body.model_dump().items():
        setattr(e, k, v)
    e.updated_at = models.utcnow()
    audit(db, user, "UPDATE_EXPENSE", f"#{e.id}: {before} -> {body.expense_date} {body.category} Rs.{body.amount} ({body.payment_mode})")
    db.commit()
    return serialize_expense(e, emails(db, {e.created_by}))


@router.post("/expenses/{expense_id}/void")
def void_expense(expense_id: int, body: VoidIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    e = db.get(models.Expense, expense_id)
    if e is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    if e.voided_at is not None:
        raise HTTPException(status_code=409, detail="This expense is already voided")
    e.voided_at, e.voided_by, e.void_reason = models.utcnow(), user_id(db, user), body.reason
    audit(db, user, "VOID_EXPENSE", f"#{e.id} Rs.{e.amount}: {body.reason}")
    db.commit()
    return serialize_expense(e, emails(db, {e.created_by, e.voided_by}))


# ============================================================================ cash movements

def serialize_movement(m: models.CashMovement, who: dict[int, str]) -> dict:
    return {
        "id": m.id, "movement_date": m.movement_date.isoformat(), "direction": m.direction, "amount": float(m.amount),
        "reason": m.reason, "created_by": who.get(m.created_by), "created_at": m.created_at.isoformat(),
        "voided": m.voided_at is not None, "void_reason": m.void_reason,
    }


@router.post("/cash-movements", status_code=201)
def create_movement(body: CashMovementIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    not_in_future(body.movement_date, "The date")
    uid = user_id(db, user)
    m = models.CashMovement(**body.model_dump(), created_by=uid)
    db.add(m)
    db.flush()
    audit(db, user, "CREATE_CASH_MOVEMENT", f"#{m.id} {body.movement_date} cash {body.direction} Rs.{body.amount}: {body.reason}")
    db.commit()
    return serialize_movement(m, {uid: user["sub"]})


@router.post("/cash-movements/{movement_id}/void")
def void_movement(movement_id: int, body: VoidIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    m = db.get(models.CashMovement, movement_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Cash entry not found")
    if m.voided_at is not None:
        raise HTTPException(status_code=409, detail="This cash entry is already voided")
    m.voided_at, m.voided_by, m.void_reason = models.utcnow(), user_id(db, user), body.reason
    audit(db, user, "VOID_CASH_MOVEMENT", f"#{m.id} Rs.{m.amount}: {body.reason}")
    db.commit()
    return serialize_movement(m, emails(db, {m.created_by}))


# ============================================================================ cash verification

def serialize_verification(v: models.CashVerification, who: dict[int, str]) -> dict:
    return {
        "id": v.id, "business_date": v.business_date.isoformat(),
        "opening_cash": float(v.opening_cash), "cash_sales": float(v.cash_sales), "cash_refunds": float(v.cash_refunds),
        "cash_inflows": float(v.cash_inflows), "cash_outflows": float(v.cash_outflows), "cash_expenses": float(v.cash_expenses),
        "expected_cash": float(v.expected_cash), "actual_cash": float(v.actual_cash), "difference": float(v.difference),
        "status": v.status, "denominations": v.denominations, "notes": v.notes,
        "verified_by": who.get(v.verified_by), "verified_at": v.verified_at.isoformat(),
        "is_current": v.is_current, "supersedes_id": v.supersedes_id, "correction_reason": v.correction_reason,
    }


@router.get("/cash")
def cash_day(business_date: date | None = None, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    """Everything the Cash Verification screen needs for one day."""
    d = business_date or finance.today_ist()
    not_in_future(d, "The verification date")
    fig = finance.cash_figures(db, d)
    opening, opening_from = finance.suggested_opening(db, d)
    V, M = models.CashVerification, models.CashMovement
    records = db.query(V).filter(V.business_date == d).order_by(V.verified_at.desc()).all()
    movements = db.query(M).filter(M.movement_date == d).order_by(M.created_at).all()
    who = emails(db, {r.verified_by for r in records} | {m.created_by for m in movements})
    current = next((r for r in records if r.is_current), None)
    stale = None
    if current is not None:
        now_expected = finance.expected_cash(money(current.opening_cash), fig)
        stale = now_expected != money(current.expected_cash)
    return {
        "business_date": d.isoformat(),
        "figures": {k: (float(v) if isinstance(v, Decimal) else v) for k, v in fig.items()},
        "suggested_opening": float(opening) if opening is not None else None,
        "suggested_opening_from": opening_from.isoformat() if opening_from else None,
        "current": serialize_verification(current, who) if current else None,
        "recorded_figures_changed": stale,
        "history": [serialize_verification(r, who) for r in records],
        "movements": [serialize_movement(m, who) for m in movements],
    }


def build_verification(db: Session, body: CashVerificationIn, uid: int) -> models.CashVerification:
    not_in_future(body.business_date, "The verification date")
    if body.denominations is not None:
        counted = sum(Decimal(k) * n for k, n in body.denominations.items())
        if money(counted) != money(body.actual_cash):
            raise HTTPException(status_code=422,
                                detail=f"The note count adds up to Rs.{money(counted)}, not Rs.{money(body.actual_cash)}")
    fig = finance.cash_figures(db, body.business_date)
    opening = money(body.opening_cash)
    expected = finance.expected_cash(opening, fig)
    actual = money(body.actual_cash)
    diff = actual - expected
    return models.CashVerification(
        business_date=body.business_date, opening_cash=opening,
        cash_sales=fig["cash_sales"], cash_refunds=fig["cash_refunds"], cash_inflows=fig["cash_inflows"],
        cash_outflows=fig["cash_outflows"], cash_expenses=fig["cash_expenses"],
        expected_cash=expected, actual_cash=actual, difference=diff, status=finance.cash_status(diff),
        denominations=body.denominations, notes=body.notes or None, verified_by=uid,
    )


@router.post("/cash/verifications", status_code=201)
def submit_verification(body: CashVerificationIn, db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    uid = user_id(db, user)
    V = models.CashVerification
    if db.query(V).filter(V.business_date == body.business_date, V.is_current.is_(True)).first():
        raise HTTPException(status_code=409, detail="Cash for this date is already verified. Ask the Owner to correct it if needed.")
    v = build_verification(db, body, uid)
    db.add(v)
    try:
        db.flush()
    except IntegrityError:  # a simultaneous submission for the same date won
        db.rollback()
        raise HTTPException(status_code=409, detail="Cash for this date is already verified.")
    audit(db, user, "VERIFY_CASH", f"#{v.id} {v.business_date}: expected Rs.{v.expected_cash}, counted Rs.{v.actual_cash} ({v.status})")
    db.commit()
    return serialize_verification(v, {uid: user["sub"]})


@router.post("/cash/verifications/{verification_id}/correct", status_code=201)
def correct_verification(verification_id: int, body: CashCorrectionIn, db: Session = Depends(get_db),
                         user: dict = Depends(ACCOUNTS), _owner: dict = Depends(require_role(["Owner"]))):
    """Owner-only correction: the original stays on record, marked as superseded."""
    V = models.CashVerification
    old = db.query(V).filter(V.id == verification_id).with_for_update().first()
    if old is None:
        raise HTTPException(status_code=404, detail="Verification not found")
    if not old.is_current:
        raise HTTPException(status_code=409, detail="Only the current verification can be corrected")
    if body.business_date != old.business_date:
        raise HTTPException(status_code=422, detail="A correction must be for the same date")
    uid = user_id(db, user)
    old.is_current = False
    db.flush()
    new = build_verification(db, body, uid)
    new.supersedes_id, new.correction_reason = old.id, body.reason
    db.add(new)
    db.flush()
    audit(db, user, "CORRECT_CASH_VERIFICATION",
          f"#{old.id} -> #{new.id} {old.business_date}: counted Rs.{old.actual_cash} -> Rs.{new.actual_cash}. Reason: {body.reason}")
    db.commit()
    return serialize_verification(new, {uid: user["sub"]})


@router.get("/cash/verifications")
def verification_history(date_from: date | None = None, date_to: date | None = None, include_superseded: bool = False,
                         p: PageParams | None = Depends(page_params),
                         db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    end = date_to or finance.today_ist()
    start = date_from or (end - timedelta(days=29))
    finance.validate_range(start, end)
    V = models.CashVerification
    q = db.query(V).filter(V.business_date >= start, V.business_date <= end)
    if not include_superseded:
        q = q.filter(V.is_current.is_(True))
    q = q.order_by(V.business_date.desc(), V.verified_at.desc(), V.id.desc())
    if p is None:
        rows, total = q.all(), None
    else:
        rows, total, p = paginate(q, p)
    who = emails(db, {r.verified_by for r in rows})
    out = [serialize_verification(r, who) for r in rows]
    return out if p is None else envelope(out, total, p, date_from=start.isoformat(), date_to=end.isoformat())


# ============================================================================ reports

def report_params(period: str, report_date: date | None, date_from: date | None, date_to: date | None) -> tuple[date, date, str]:
    d = report_date or finance.today_ist()
    if period == "daily":
        return d, d, "day"
    if period == "weekly":
        start = d - timedelta(days=d.weekday())
        return start, start + timedelta(days=6), "day"
    if period == "monthly":
        start = d.replace(day=1)
        nxt = (start + timedelta(days=32)).replace(day=1)
        return start, nxt - timedelta(days=1), "week"
    if not date_from or not date_to:
        raise HTTPException(status_code=422, detail="Choose a start and end date for a custom report")
    finance.validate_range(date_from, date_to)
    return date_from, date_to, "day" if (date_to - date_from).days < 31 else "week"


@router.get("/reports")
def report(period: str = Query(default="daily", pattern="^(daily|weekly|monthly|custom)$"),
           report_date: date | None = None, date_from: date | None = None, date_to: date | None = None,
           db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    start, end, group = report_params(period, report_date, date_from, date_to)
    return finance_reports.build(db, period, start, end, group)


@router.get("/reports/export")
def export_report(fmt: str = Query(alias="format", pattern="^(pdf|xlsx)$"),
                  period: str = Query(default="daily", pattern="^(daily|weekly|monthly|custom)$"),
                  report_date: date | None = None, date_from: date | None = None, date_to: date | None = None,
                  db: Session = Depends(get_db), user: dict = Depends(ACCOUNTS)):
    start, end, group = report_params(period, report_date, date_from, date_to)
    data = finance_reports.build(db, period, start, end, group)
    name = f"grozia-{period}-report-{start.isoformat()}" + ("" if start == end else f"-to-{end.isoformat()}")
    audit(db, user, "EXPORT_REPORT", f"{fmt} {period} {start}..{end}")
    db.commit()
    if fmt == "pdf":
        return Response(finance_reports.to_pdf(data), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{name}.pdf"', "Cache-Control": "no-store"})
    return Response(finance_reports.to_xlsx(data),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"', "Cache-Control": "no-store"})

