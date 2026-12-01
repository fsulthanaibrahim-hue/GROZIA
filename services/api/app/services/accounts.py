"""Accountant module API: daily sales, profit & loss, expenses, cash verification and reports.

All endpoints need the "accounts" page. Figures come from finance.py, which reads the
existing billing tables - there is no second copy of sales data.
"""

from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_page
from app.schemas import CashVerificationIn
from app.services import finance
from app.services.finance import money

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


def not_in_future(d: date, what: str) -> None:
    if d > finance.today_ist():
        raise HTTPException(status_code=422, detail=f"{what} cannot be in the future")


# ============================================================================ cash movements

def serialize_movement(m: models.CashMovement, who: dict[int, str]) -> dict:
    return {
        "id": m.id, "movement_date": m.movement_date.isoformat(), "direction": m.direction, "amount": float(m.amount),
        "reason": m.reason, "created_by": who.get(m.created_by), "created_at": m.created_at.isoformat(),
        "voided": m.voided_at is not None, "void_reason": m.void_reason,
    }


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
