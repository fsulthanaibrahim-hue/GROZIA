"""AI Inventory Assistant - read-only API for the figures (inventory_data.py does the calculations).

Access: users with the Inventory (products) page, except Cashiers (they keep their read-only product list).
Every endpoint takes the analysis period (window_days: 30, 60 or 90) and an optional category; the lists are
paginated with the standard envelope. Nothing here changes stock, prices, bills or orders.
"""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import inventory_data as inv
import models
from ai import ai_configured, MODEL
from auth_guard import get_current_user
from database import get_db
from pagination import PageParams, page_params, envelope, clamp

router = APIRouter(prefix="/api/inventory/insights")

INVENTORY_AI_DENIED = "The AI Inventory Assistant is available to staff with the Inventory page, except Cashiers."


def inventory_user(db: Session, user: dict) -> models.User:
    u = db.query(models.User).filter(models.User.email == user["sub"]).first()
    if u is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    has_page = db.query(models.UserPage.id).filter(models.UserPage.user_id == u.id, models.UserPage.page == "products").first()
    if u.role == "Cashier" or not has_page:
        raise HTTPException(status_code=403, detail=INVENTORY_AI_DENIED)
    return u


def require_inventory_analyst(db: Session = Depends(get_db), user: dict = Depends(get_current_user)) -> models.User:
    return inventory_user(db, user)


def window_q(window_days: int = Query(default=30, description="Analysis period in days: 30, 60 or 90")) -> int:
    if window_days not in inv.WINDOWS:
        raise HTTPException(status_code=422, detail="window_days must be 30, 60 or 90")
    return window_days


def category_q(category: str | None = Query(default=None, max_length=80)) -> str | None:
    return (category or "").strip() or None


def page_of(items: list, p: PageParams | None, **extra) -> dict:
    p = clamp(p or PageParams(1, 10), len(items))
    return envelope(items[p.offset:p.offset + p.page_size], len(items), p, **extra)


@router.get("")
def overview(window_days: int = Depends(window_q), category: str | None = Depends(category_q),
             db: Session = Depends(get_db), _u: models.User = Depends(require_inventory_analyst)):
    """Stock health counts, data limitations and the method used, for the page header."""
    rows, facts = inv.analyse(db, window_days, category=category)
    cats = [c for (c,) in db.query(models.Product.category).filter(models.Product.is_active.is_(True))
            .distinct().order_by(models.Product.category).all()]
    _, totals = inv.forecast(rows)
    return {"health": inv.health(rows, facts), "forecast_totals": totals, "data_notes": inv.data_notes(rows, facts),
            "method": inv.METHOD, "categories": cats, "category": category, "ai": {"configured": ai_configured(), "model": MODEL}}


@router.get("/stockout")
def stockout(window_days: int = Depends(window_q), category: str | None = Depends(category_q),
             risk: Literal["critical", "high", "medium", "low", "at_risk"] | None = None,
             p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
             _u: models.User = Depends(require_inventory_analyst)):
    rows, _ = inv.analyse(db, window_days, category=category)
    return page_of(inv.stockout(rows, risk), p)


@router.get("/reorder")
def reorder(window_days: int = Depends(window_q), category: str | None = Depends(category_q),
            p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
            _u: models.User = Depends(require_inventory_analyst)):
    rows, _ = inv.analyse(db, window_days, category=category)
    return page_of(inv.reorder(rows), p)


@router.get("/slow-moving")
def slow_moving(window_days: int = Depends(window_q), category: str | None = Depends(category_q),
                p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                _u: models.User = Depends(require_inventory_analyst)):
    rows, facts = inv.analyse(db, window_days, category=category)
    items, too_new = inv.slow_moving(rows, window_days, date.fromisoformat(facts["today"]))
    return page_of(items, p, too_new_to_judge=too_new, min_days=inv.SLOW_MIN_DAYS)


@router.get("/forecast")
def forecast(window_days: int = Depends(window_q), category: str | None = Depends(category_q),
             trend: Literal["increasing", "decreasing", "stable", "insufficient"] | None = None,
             p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
             _u: models.User = Depends(require_inventory_analyst)):
    rows, _ = inv.analyse(db, window_days, category=category)
    items, totals = inv.forecast(rows, trend)
    return page_of(items, p, totals=totals)
