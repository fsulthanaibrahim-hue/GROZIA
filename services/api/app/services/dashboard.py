"""Dashboard figures: counts, low stock and the sales windows (shop time, IST)."""
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.core.config import IST


def dashboard_stats(db: Session) -> dict:
    return {
        "total_products": db.query(models.Product).count(),
        "products_on_sale": db.query(models.Product).filter(models.Product.is_active.is_(True)).count(),
        "total_customers": db.query(models.Customer).count(),
        "open_complaints": db.query(models.Complaint).filter(models.Complaint.status == "open").count(),
        # for the dashboard's "customers reported missing stock" notice (no need to download every complaint)
        "open_availability_complaints": db.query(models.Complaint).filter(models.Complaint.status == "open",
                                                                         models.Complaint.category == "availability").count(),
        "total_sales": float(db.query(func.coalesce(func.sum(models.Bill.total), 0)).filter(models.Bill.payment_status == "paid").scalar()),
        **sales_windows(db),
        # Products on sale whose counted stock is at or below their reorder level (out of stock included).
        # Products whose stock was never counted are not included: their stock is unknown.
        "low_stock": db.query(models.Product).filter(models.Product.is_active.is_(True), models.Product.stock_quantity.isnot(None),
                                                     models.Product.stock_quantity <= func.coalesce(models.Product.reorder_level, 0)).count(),
    }


def sales_windows(db: Session) -> dict:
    """Sales for today and the last 7 days vs the 7 days before (shop time, IST)."""
    today = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today - timedelta(days=6)
    prev_start = week_start - timedelta(days=7)

    def window(start, end):
        total, count = (db.query(func.coalesce(func.sum(models.Bill.total), 0), func.count(models.Bill.id))
                        .filter(models.Bill.created_at >= start, models.Bill.created_at < end,
                                models.Bill.payment_status == "paid").one())  # cancelled bills are not sales
        return float(total), count

    tomorrow = today + timedelta(days=1)
    sales_today, bills_today = window(today, tomorrow)
    this_week, bills_week = window(week_start, tomorrow)
    prev_week, bills_prev = window(prev_start, week_start)
    days = []  # one entry per shop day, oldest first, for the dashboard chart (same query as the totals above)
    for i in range(7):
        start = week_start + timedelta(days=i)
        total, count = window(start, start + timedelta(days=1))
        days.append({"date": start.date().isoformat(), "sales": total, "bills": count})
    return {
        "sales_today": sales_today, "bills_today": bills_today,
        "sales_last_7_days": this_week, "bills_last_7_days": bills_week,
        "sales_previous_7_days": prev_week, "bills_previous_7_days": bills_prev,
        "daily_last_7_days": days,
    }
