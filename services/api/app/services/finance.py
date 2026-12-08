"""Financial calculations for the Accountant module.

Every figure is computed here from database records, so the Daily Sales, Profit & Loss,
Cash Verification and Report screens (and their exports) can never disagree.

Definitions (prices in GROZIA include GST):
  gross sales        = sum of paid bill totals (after discounts, including GST)
  refunds            = approved returns whose refund was paid in the period (counted on the payment date)
  GST collected      = GST in the sold lines minus GST in the refunds (owed to the government, not income)
  net revenue        = gross sales - refunds - GST collected
  COGS               = sum(quantity x purchase cost recorded at the time of sale), less the cost of
                       resellable items that came back in paid refunds
  gross profit       = net revenue - COGS
  operating expenses = non-voided expenses in the period
  net profit         = gross profit - operating expenses
  profit margin %    = net profit / net revenue x 100   (undefined when net revenue is 0)

Lines sold without a recorded purchase cost are counted and reported, never guessed.
"""

from dataclasses import dataclass, field, fields
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app import models
from app.services import costing
from app.core.config import IST

CENT = Decimal("0.01")


ZERO = Decimal("0.00")


MAX_RANGE_DAYS = 366


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP)


def today_ist() -> date:
    return datetime.now(IST).date()


def day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=IST)


def bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """[start 00:00 IST, end+1 00:00 IST) as timezone-aware datetimes."""
    return day_start(start), day_start(end + timedelta(days=1))


# Shop-local (IST) calendar date of a bill, computed by Postgres.
BILL_DATE = func.date(func.timezone("Asia/Kolkata", models.Bill.created_at))


PAID = models.Bill.payment_status == "paid"


@dataclass
class DayTotals:
    transactions: int = 0
    gross_sales: Decimal = ZERO
    subtotal: Decimal = ZERO          # before any discount
    discounts: Decimal = ZERO
    cash_sales: Decimal = ZERO
    card_sales: Decimal = ZERO
    upi_sales: Decimal = ZERO
    cash_count: int = 0
    card_count: int = 0
    upi_count: int = 0
    refunds: Decimal = ZERO
    refund_count: int = 0
    refund_gst: Decimal = ZERO
    cash_refunds: Decimal = ZERO
    refund_cost_reversal: Decimal = ZERO
    gst_collected: Decimal = ZERO
    cogs: Decimal = ZERO
    uncosted_lines: int = 0
    uncosted_sales_value: Decimal = ZERO
    lines_without_gst_rate: int = 0
    expenses: Decimal = ZERO
    cash_expenses: Decimal = ZERO
    expenses_by_category: dict = field(default_factory=dict)

    def add(self, other: "DayTotals") -> None:
        for f in fields(self):
            if f.name == "expenses_by_category":
                for k, v in other.expenses_by_category.items():
                    self.expenses_by_category[k] = self.expenses_by_category.get(k, ZERO) + v
            else:
                setattr(self, f.name, getattr(self, f.name) + getattr(other, f.name))


def daily_totals(db: Session, start: date, end: date) -> dict[date, DayTotals]:
    """Per-IST-day totals for every day in [start, end] (days without activity included)."""
    lo, hi = bounds(start, end)
    days = {start + timedelta(days=i): DayTotals() for i in range((end - start).days + 1)}
    B, I = models.Bill, models.BillItem

    bill_rows = (
        db.query(
            BILL_DATE.label("d"),
            func.count(B.id),
            func.coalesce(func.sum(B.total), 0),
            func.coalesce(func.sum(B.subtotal), 0),
            func.coalesce(func.sum(B.discount_total), 0),
        )
        .filter(B.created_at >= lo, B.created_at < hi, PAID)
        .group_by("d")
        .all()
    )
    for d, n, total, sub, disc in bill_rows:
        t = days[d]
        t.transactions, t.gross_sales, t.subtotal, t.discounts = n, money(total), money(sub), money(disc)

    # By payment method, from the payment lines: a split bill counts its cash part as cash, its UPI part as UPI ...
    # (so a split bill is counted once per method it used). Only the cash part is ever cash in the drawer.
    P = models.BillPayment
    for d, method, n, amount in (
        db.query(BILL_DATE.label("d"), P.method, func.count(func.distinct(B.id)), func.coalesce(func.sum(P.amount), 0))
        .join(B, B.id == P.bill_id)
        .filter(B.created_at >= lo, B.created_at < hi, PAID)
        .group_by("d", P.method)
        .all()
    ):
        t = days[d]
        setattr(t, f"{method}_sales", money(amount))
        setattr(t, f"{method}_count", int(n))

    item_rows = (
        db.query(
            BILL_DATE.label("d"),
            func.coalesce(func.sum(I.tax_amount), 0),
            func.coalesce(func.sum(costing.LINE_COST), 0),
            func.count(case((costing.LINE_COST.is_(None), 1))),
            func.coalesce(func.sum(case((costing.LINE_COST.is_(None), I.line_total), else_=0)), 0),
            func.count(case((I.gst_rate.is_(None), 1))),
        )
        .join(B, I.bill_id == B.id)
        .filter(B.created_at >= lo, B.created_at < hi, PAID)
        .group_by("d")
        .all()
    )
    for d, gst, cogs, uncosted, uncosted_value, no_gst in item_rows:
        t = days[d]
        t.gst_collected, t.cogs = money(gst), money(cogs)
        t.uncosted_lines, t.uncosted_sales_value, t.lines_without_gst_rate = int(uncosted), money(uncosted_value), int(no_gst)

    # Paid refunds (completed returns), on the IST date the refund was paid.
    R = models.ReturnRequest
    refund_date = func.date(func.timezone("Asia/Kolkata", R.refunded_at))
    for d, n, amount, tax, cash, cost_back in (
        db.query(
            refund_date.label("d"),
            func.count(R.id),
            func.coalesce(func.sum(R.refund_amount), 0),
            func.coalesce(func.sum(R.refund_tax), 0),
            func.coalesce(func.sum(case((R.refund_method == "cash", R.refund_amount), else_=0)), 0),
            func.coalesce(func.sum(case((R.item_condition.in_(models.RESTOCKABLE_CONDITIONS) & costing.LINE_COST.isnot(None), costing.returned_cost_sql(R.quantity)),
                                        else_=0)), 0),
        )
        .join(I, I.id == R.bill_item_id)
        .filter(R.status == "completed", R.refunded_at >= lo, R.refunded_at < hi)
        .group_by("d")
        .all()
    ):
        t = days[d]
        t.refund_count, t.refunds, t.refund_gst = int(n), money(amount), money(tax)
        t.cash_refunds, t.refund_cost_reversal = money(cash), money(cost_back)

    E = models.Expense
    for d, category, mode, amount in (
        db.query(E.expense_date, E.category, E.payment_mode, func.sum(E.amount))
        .filter(E.expense_date >= start, E.expense_date <= end, E.voided_at.is_(None))
        .group_by(E.expense_date, E.category, E.payment_mode)
        .all()
    ):
        t = days[d]
        amount = money(amount)
        t.expenses += amount
        t.expenses_by_category[category] = t.expenses_by_category.get(category, ZERO) + amount
        if mode == "cash":
            t.cash_expenses += amount
    return days


def pnl(t: DayTotals) -> dict:
    """Profit & loss figures from a (possibly aggregated) DayTotals."""
    gst = t.gst_collected - t.refund_gst
    cogs = t.cogs - t.refund_cost_reversal
    net_revenue = t.gross_sales - t.refunds - gst
    gross_profit = net_revenue - cogs
    net_profit = gross_profit - t.expenses
    margin = (net_profit / net_revenue * 100).quantize(CENT, rounding=ROUND_HALF_UP) if net_revenue else None
    return {
        "transactions": t.transactions,
        "gross_sales": float(t.gross_sales),
        "subtotal": float(t.subtotal),
        "discounts": float(t.discounts),
        "refunds": float(t.refunds),
        "refund_count": t.refund_count,
        "cash_refunds": float(t.cash_refunds),
        "gst_collected": float(gst),
        "net_revenue": float(net_revenue),
        "cogs": float(cogs),
        "gross_profit": float(gross_profit),
        "operating_expenses": float(t.expenses),
        "net_profit": float(net_profit),
        "profit_margin": float(margin) if margin is not None else None,
        "result": "profit" if net_profit > 0 else "loss" if net_profit < 0 else "break_even",
        "cash_sales": float(t.cash_sales), "card_sales": float(t.card_sales), "upi_sales": float(t.upi_sales),
        "cash_count": t.cash_count, "card_count": t.card_count, "upi_count": t.upi_count,
        "cogs_complete": t.uncosted_lines == 0,
        "uncosted_lines": t.uncosted_lines,
        "uncosted_sales_value": float(t.uncosted_sales_value),
        "lines_without_gst_rate": t.lines_without_gst_rate,
        "expenses_by_category": {k: float(v) for k, v in sorted(t.expenses_by_category.items())},
    }


def bucket_key(d: date, group: str) -> date:
    if group == "week":
        return d - timedelta(days=d.weekday())  # Monday
    if group == "month":
        return d.replace(day=1)
    return d


def bucket_label(key: date, group: str, start: date, end: date) -> str:
    if group == "week":
        lo, hi = max(key, start), min(key + timedelta(days=6), end)
        return f"{lo:%d %b} – {hi:%d %b}"
    if group == "month":
        return f"{key:%B %Y}"
    return f"{key:%a %d %b}"


def aggregate(days: dict[date, DayTotals], group: str, start: date, end: date) -> tuple[DayTotals, list[dict]]:
    total = DayTotals()
    buckets: dict[date, DayTotals] = {}
    for d in sorted(days):
        total.add(days[d])
        buckets.setdefault(bucket_key(d, group), DayTotals()).add(days[d])
    series = [{"key": k.isoformat(), "label": bucket_label(k, group, start, end), **pnl(v)} for k, v in buckets.items()]
    return total, series


def validate_range(start: date, end: date) -> None:
    from fastapi import HTTPException
    if end < start:
        raise HTTPException(status_code=422, detail="The end date is before the start date")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise HTTPException(status_code=422, detail=f"Choose a range of at most {MAX_RANGE_DAYS} days")


# ----------------------------------------------------------------------------- cash

def cash_figures(db: Session, d: date) -> dict[str, Decimal]:
    """Recorded cash movements for one business day (what should be in the drawer)."""
    t = daily_totals(db, d, d)[d]
    M = models.CashMovement
    rows = dict(
        db.query(M.direction, func.coalesce(func.sum(M.amount), 0))
        .filter(M.movement_date == d, M.voided_at.is_(None))
        .group_by(M.direction)
        .all()
    )
    CR = models.CustomerReceipt  # customers paying their account in cash that day
    cash_receipts = money(db.query(func.coalesce(func.sum(CR.amount), 0))
                          .filter(CR.receipt_date == d, CR.method == "cash", CR.status == "posted").scalar())
    return {
        "cash_sales": t.cash_sales,
        "cash_receipts": cash_receipts,
        "cash_bills": t.cash_count,
        "cash_refunds": t.cash_refunds,  # refunds paid out of the till that day
        "cash_inflows": money(rows.get("in", 0)),
        "cash_outflows": money(rows.get("out", 0)),
        "cash_expenses": t.cash_expenses,
    }


def expected_cash(opening: Decimal, fig: dict[str, Decimal]) -> Decimal:
    return money(opening + fig["cash_sales"] + fig.get("cash_receipts", 0) - fig["cash_refunds"] + fig["cash_inflows"]
                 - fig["cash_outflows"] - fig["cash_expenses"])


def cash_status(difference: Decimal) -> str:
    return "matched" if difference == 0 else "shortage" if difference < 0 else "excess"


def suggested_opening(db: Session, d: date) -> tuple[Decimal | None, date | None]:
    """Yesterday's counted closing cash (the latest verified day before d), if any."""
    V = models.CashVerification
    prev = (db.query(V).filter(V.is_current.is_(True), V.business_date < d)
            .order_by(V.business_date.desc()).first())
    return (money(prev.actual_cash), prev.business_date) if prev else (None, None)
