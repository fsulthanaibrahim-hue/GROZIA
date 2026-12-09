"""HTTP routes for the Cashier dashboard; the logic they call lives in app.services.cashier and app.services.shifts."""

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_page
from app.db.session import get_db
from app.services import finance, shifts
from app.services.billing import bill_number
from app.services.cashier import _f
from app.services.notifications import current_user_id, user_pages
from app.services.returns import OPEN, return_number

router = APIRouter(prefix="/api/cashier")


@router.get("/today")
def my_day(db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    """The signed-in person's own day (IST business date). Definitions:
      bills    their paid bills made today (cancelled bills are not sales; they are counted separately)
      sales    total of those bills; by method from the payment lines (a split bill adds to each method it used)
      refunds  refunds they paid out today (approved returns, counted on the day they were paid, never before)
      returns_requested_today  return requests they submitted today that were not cancelled"""
    uid = current_user_id(db, user)
    t = finance.today_ist()
    lo, hi = finance.bounds(t, t)
    B, P, R = models.Bill, models.BillPayment, models.ReturnRequest
    mine_today = (B.cashier_email == user["sub"], B.created_at >= lo, B.created_at < hi)
    n_bills, sales = db.query(func.count(B.id), func.coalesce(func.sum(B.total), 0)).filter(*mine_today, finance.PAID).one()
    by_method = dict(db.query(P.method, func.coalesce(func.sum(P.amount), 0)).join(B, B.id == P.bill_id)
                     .filter(*mine_today, finance.PAID).group_by(P.method).all())
    counts = dict(db.query(P.method, func.count(func.distinct(B.id))).join(B, B.id == P.bill_id)
                  .filter(*mine_today, finance.PAID).group_by(P.method).all())
    cancelled = db.query(func.count(B.id)).filter(*mine_today, B.payment_status == "cancelled").scalar()
    split = db.query(func.count(B.id)).filter(*mine_today, finance.PAID, B.payment_method == "split").scalar()

    mine = db.query(R).filter(R.requested_by == uid)
    refunded_today = db.query(R).filter(R.refunded_by == uid, R.status == "completed", R.refunded_at >= lo, R.refunded_at < hi)
    refunded = _f(refunded_today.with_entities(func.sum(R.refund_amount)).scalar())

    shift = shifts.open_shift(db, uid)
    recent_bills = db.query(B).filter(B.cashier_email == user["sub"]).order_by(B.id.desc()).limit(5).all()
    recent_returns = mine.order_by(R.created_at.desc(), R.id.desc()).limit(5).all()
    N = models.Notification
    unread = db.query(func.count(N.id)).filter(N.user_id == uid, N.read_at.is_(None)).scalar()
    important = (db.query(N).filter(N.user_id == uid, N.read_at.is_(None))
                 .order_by((N.priority.in_(("high", "urgent"))).desc(), N.created_at.desc()).limit(5).all())

    low = None
    if "products" in user_pages(db, uid):  # the Inventory page (read-only for cashiers)
        Pr = models.Product
        lowq = db.query(Pr).filter(Pr.is_active.is_(True), Pr.stock_quantity.isnot(None),
                                   Pr.stock_quantity <= func.coalesce(Pr.reorder_level, 0))
        low = {"count": lowq.count(),
               "items": [{"id": x.id, "name": x.name, "stock": x.stock_quantity, "reorder_level": x.reorder_level, "unit": x.unit}
                         for x in lowq.order_by(Pr.stock_quantity.asc(), Pr.name).limit(6).all()]}

    return {
        "date": t.isoformat(),
        "bills": int(n_bills),
        "sales": _f(sales),
        "refunds_paid": refunded,
        "net_sales": round(_f(sales) - refunded, 2),
        "cancelled_bills": int(cancelled),
        "split_bills": int(split),
        "cash": _f(by_method.get("cash")), "upi": _f(by_method.get("upi")), "card": _f(by_method.get("card")),
        "payment_counts": {m: int(counts.get(m, 0)) for m in ("cash", "upi", "card")},
        "returns": {
            "requested_today": mine.filter(R.created_at >= lo, R.created_at < hi, R.status != "cancelled").count(),
            "pending": mine.filter(R.status.in_(OPEN)).count(),          # waiting for the Manager or Owner
            "refund_due": mine.filter(R.status == "approved").count(),   # approved: refund still to be paid
            "completed_today": refunded_today.count(),
            "refunded_today": refunded,
            "cash_refunded_today": _f(refunded_today.filter(R.refund_method == "cash").with_entities(func.sum(R.refund_amount)).scalar()),
            "cancelled_today": mine.filter(R.status == "cancelled", R.cancelled_at >= lo, R.cancelled_at < hi).count(),
        },
        "shift": shifts.serialize(db, shift) if shift else None,
        "shift_required": shifts.can_sell(user),   # D1: every role that sells needs its own open shift
        "recent_bills": [{"id": b.id, "bill_number": bill_number(b.id), "created_at": b.created_at.isoformat(), "total": float(b.total),
                          "payment_method": b.payment_method, "payment_status": b.payment_status,
                          "customer": b.customer.name if b.customer else None} for b in recent_bills],
        "recent_returns": [{"id": r.id, "number": return_number(r.id), "created_at": r.created_at.isoformat(), "status": r.status,
                            "product": r.product_name, "quantity": r.quantity, "refund_amount": float(r.refund_amount)}
                           for r in recent_returns],
        "notifications": {"unread": int(unread),
                          "items": [{"id": n.id, "title": n.title, "body": n.body, "priority": n.priority, "kind": n.kind,
                                     "created_at": n.created_at.isoformat()} for n in important]},
        "low_stock": low,
    }
