"""HTTP routes for inventory insights; the logic they call lives in app.services.inventory_insights."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import models
from app.db.session import get_db
from app.services import inventory_data as inv
from app.services.ai import MODEL, ai_usable
from app.services.inventory_insights import category_q, page_of, page_summary, require_inventory_analyst, window_q
from app.utils.pagination import PageParams, page_params

router = APIRouter(prefix="/api/inventory/insights")


@router.get("")
def overview(window_days: int = Depends(window_q), category: str | None = Depends(category_q),
             db: Session = Depends(get_db), _u: models.User = Depends(require_inventory_analyst)):
    """Stock health counts, data limitations and the method used, for the page header."""
    rows, facts = inv.analyse(db, window_days, category=category)
    cats = [c for (c,) in db.query(models.Product.category).filter(models.Product.is_active.is_(True))
            .distinct().order_by(models.Product.category).all()]
    _, totals = inv.forecast(rows)
    return {"health": inv.health(rows, facts), "forecast_totals": totals, "data_notes": inv.data_notes(rows, facts),
            "method": inv.METHOD, "categories": cats, "category": category, "ai": {"configured": ai_usable(), "model": MODEL}}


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


@router.get("/summary")
def summary(db: Session = Depends(get_db), _u: models.User = Depends(require_inventory_analyst)):
    """The AI Inventory Assistant page: stock overview, products that need attention, reorder suggestions and expiry."""
    return page_summary(db)
