"""Daily / weekly / monthly / custom financial reports and their PDF and Excel exports.

build() returns plain data from finance.py; to_pdf() and to_xlsx() only format it, so the
exported files always match what the Reports screen shows.
"""

from datetime import date, datetime
from io import BytesIO
from xml.sax.saxutils import escape

from sqlalchemy.orm import Session

from app import models
from app.core.config import IST, shop_profile
from app.services import finance

CATEGORY_LABEL = {
    "rent": "Rent", "salaries": "Salaries & wages", "utilities": "Utilities", "transport": "Transport",
    "maintenance": "Maintenance", "marketing": "Marketing", "supplies": "Shop supplies",
    "bank_charges": "Bank charges", "taxes_fees": "Taxes & fees", "other": "Other",
}


PERIOD_LABEL = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly", "custom": "Custom"}


def build(db: Session, period: str, start: date, end: date, group: str) -> dict:
    days = finance.daily_totals(db, start, end)
    total, series = finance.aggregate(days, group, start, end)
    summary = finance.pnl(total)

    V = models.CashVerification
    records = (db.query(V).filter(V.is_current.is_(True), V.business_date >= start, V.business_date <= end)
               .order_by(V.business_date).all())
    who = dict(db.query(models.User.id, models.User.email)
               .filter(models.User.id.in_({r.verified_by for r in records})).all()) if records else {}
    verified = {r.business_date for r in records}
    today = finance.today_ist()
    cash = {
        "days": (min(end, today) - start).days + 1 if start <= today else 0,
        "verified_days": len(records),
        "matched": sum(r.status == "matched" for r in records),
        "shortage": sum(r.status == "shortage" for r in records),
        "excess": sum(r.status == "excess" for r in records),
        "total_difference": float(sum((r.difference for r in records), finance.ZERO)),
        "unverified_dates_with_cash_sales": [d.isoformat() for d, t in sorted(days.items())
                                             if d <= today and d not in verified and t.cash_sales > 0],
        "records": [{"date": r.business_date.isoformat(), "status": r.status, "expected": float(r.expected_cash),
                     "actual": float(r.actual_cash), "difference": float(r.difference),
                     "verified_by": who.get(r.verified_by)} for r in records],
    }
    returns = returns_section(db, start, end)
    payment = [
        {"method": "Cash", "count": summary["cash_count"], "amount": summary["cash_sales"]},
        {"method": "Card", "count": summary["card_count"], "amount": summary["card_sales"]},
        {"method": "UPI", "count": summary["upi_count"], "amount": summary["upi_sales"]},
    ]
    gross = summary["gross_sales"]
    for p in payment:
        p["share"] = round(p["amount"] / gross * 100, 1) if gross else 0.0
    return {
        "period": period,
        "title": f"{PERIOD_LABEL[period]} financial report",
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "breakdown_unit": group,
        "generated_at": datetime.now(IST).isoformat(),
        "summary": summary,
        "breakdown": series,
        "payment_methods": payment,
        "expenses_by_category": [{"category": k, "label": CATEGORY_LABEL.get(k, k), "amount": v}
                                 for k, v in summary["expenses_by_category"].items()],
        "cash": cash,
        "returns": returns,
    }


def returns_section(db: Session, start: date, end: date) -> dict:
    """Refunds paid in the period (completed returns, by payment date: the same rows the totals use) and the
    returns cancelled in the period (no refund, listed for the record). Pending requests are shown as a count."""
    from app.services.billing import bill_number
    R = models.ReturnRequest
    lo, hi = finance.bounds(start, end)
    paid = (db.query(R).filter(R.status == "completed", R.refunded_at >= lo, R.refunded_at < hi)
            .order_by(R.refunded_at, R.id).all())
    cancelled = (db.query(R).filter(R.status == "cancelled", R.cancelled_at >= lo, R.cancelled_at < hi)
                 .order_by(R.cancelled_at, R.id).all())
    num = lambda r: f"RR-{r.id:06d}"
    return {
        "refunds": [{"number": num(r), "date": r.refunded_at.astimezone(IST).date().isoformat(), "bill": bill_number(r.bill_id),
                     "product": r.product_name, "quantity": r.quantity, "method": r.refund_method,
                     "condition": r.item_condition, "amount": float(r.refund_amount)} for r in paid],
        "refund_total": float(sum((r.refund_amount for r in paid), finance.ZERO)),
        "cancelled": [{"number": num(r), "date": r.cancelled_at.astimezone(IST).date().isoformat(), "bill": bill_number(r.bill_id),
                       "product": r.product_name, "quantity": r.quantity, "reason": r.cancel_reason} for r in cancelled],
        "pending_now": db.query(R).filter(R.status.in_(("pending_approval", "awaiting_information", "approved"))).count(),
    }


def _range_text(data: dict) -> str:
    a, b = date.fromisoformat(data["date_from"]), date.fromisoformat(data["date_to"])
    return f"{a:%d %b %Y}" if a == b else f"{a:%d %b %Y} – {b:%d %b %Y}"


def summary_rows(s: dict) -> list[tuple[str, float | str]]:
    margin = "n/a (no net revenue)" if s["profit_margin"] is None else f"{s['profit_margin']:.2f}%"
    return [
        ("Transactions", s["transactions"]),
        ("Gross sales (incl. GST, after discounts)", s["gross_sales"]),
        ("Cash sales", s["cash_sales"]),
        ("Card sales", s["card_sales"]),
        ("UPI sales", s["upi_sales"]),
        ("Total discounts given", s["discounts"]),
        ("Refunds", s["refunds"]),
        ("GST collected", s["gst_collected"]),
        ("Net revenue", s["net_revenue"]),
        ("Cost of goods sold", s["cogs"]),
        ("Gross profit", s["gross_profit"]),
        ("Operating expenses", s["operating_expenses"]),
        ("Net profit / loss", s["net_profit"]),
        ("Profit margin", margin),
    ]


def notes(data: dict) -> list[str]:
    s = data["summary"]
    out = [f"Refunds are counted on the day they are paid ({s['refund_count']} in this period)."]
    if not s["cogs_complete"]:
        out.append(f"Cost of goods sold is incomplete: {s['uncosted_lines']} sold line(s) worth Rs. "
                   f"{s['uncosted_sales_value']:,.2f} had no purchase cost recorded, so profit is overstated by their cost.")
    if s["lines_without_gst_rate"]:
        out.append(f"{s['lines_without_gst_rate']} sold line(s) had no GST rate set; no GST is deducted for them.")
    return out


# ----------------------------------------------------------------------------- PDF

def to_pdf(data: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    brand = colors.HexColor("#17261F")
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=12)
    small = ParagraphStyle("s", parent=base, fontSize=8, textColor=colors.HexColor("#4b5563"))
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=16, leading=20, textColor=brand)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=11, leading=15, spaceBefore=6)

    def rs(v):
        return f"{v:,.2f}" if isinstance(v, (int, float)) else str(v)

    def table(rows, widths, header=True, right_from=1):
        t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
        style = [("FONT", (0, 0), (-1, -1), "Helvetica", 8.5), ("ALIGN", (right_from, 0), (-1, -1), "RIGHT"),
                 ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#e5e7eb")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
        if header:
            style += [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAEFE7"))]
        t.setStyle(TableStyle(style))
        return t

    shop = shop_profile()
    s = data["summary"]
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"{shop['name']} {data['title']}")
    story = [Paragraph(escape(f"{shop['name'].upper()} · {data['title']}"), h1),
             Paragraph(escape(_range_text(data) + f" · generated {datetime.fromisoformat(data['generated_at']):%d %b %Y %I:%M %p} IST"), small),
             Spacer(1, 5 * mm), Paragraph("Summary (amounts in Rs.)", h2)]
    rows = [(k, rs(v)) for k, v in summary_rows(s)]
    story.append(table(rows, [110 * mm, 60 * mm], header=False))

    unit = {"day": "Day", "week": "Week", "month": "Month"}[data["breakdown_unit"]]
    story += [Paragraph(f"{unit}-wise breakdown", h2)]
    b_rows = [[unit, "Bills", "Gross sales", "Net revenue", "COGS", "Expenses", "Net profit"]]
    for r in data["breakdown"]:
        b_rows.append([r["label"], r["transactions"], rs(r["gross_sales"]), rs(r["net_revenue"]), rs(r["cogs"]),
                       rs(r["operating_expenses"]), rs(r["net_profit"])])
    story.append(table(b_rows, [38 * mm, 14 * mm, 25 * mm, 25 * mm, 22 * mm, 22 * mm, 24 * mm]))

    story += [Paragraph("Payment methods", h2)]
    story.append(table([["Method", "Bills", "Amount", "Share"]] +
                       [[p["method"], p["count"], rs(p["amount"]), f"{p['share']}%"] for p in data["payment_methods"]],
                       [50 * mm, 25 * mm, 45 * mm, 30 * mm]))

    if data["expenses_by_category"]:
        story += [Paragraph("Operating expenses by category", h2)]
        story.append(table([["Category", "Amount"]] + [[e["label"], rs(e["amount"])] for e in data["expenses_by_category"]],
                           [110 * mm, 60 * mm]))

    c = data["cash"]
    story += [Paragraph("Cash verification", h2),
              Paragraph(escape(f"{c['verified_days']} of {c['days']} day(s) verified · matched {c['matched']} · shortage {c['shortage']} · "
                               f"excess {c['excess']} · total difference Rs. {c['total_difference']:,.2f}"), base)]
    if c["records"]:
        story.append(table([["Date", "Expected", "Counted", "Difference", "Status", "Verified by"]] +
                           [[r["date"], rs(r["expected"]), rs(r["actual"]), rs(r["difference"]), r["status"].title(), r["verified_by"] or ""]
                            for r in c["records"]], [24 * mm, 26 * mm, 26 * mm, 26 * mm, 22 * mm, 46 * mm]))
    if c["unverified_dates_with_cash_sales"]:
        story.append(Paragraph(escape("Not verified (had cash sales): " + ", ".join(c["unverified_dates_with_cash_sales"])), small))

    r = data["returns"]
    story += [Paragraph("Returns and refunds", h2),
              Paragraph(escape(f"{len(r['refunds'])} refund(s) paid · Rs. {r['refund_total']:,.2f} · {len(r['cancelled'])} return(s) "
                               f"cancelled (no refund)"), base)]
    if r["refunds"]:
        story.append(table([["Return", "Paid on", "Bill", "Product", "Qty", "Method", "Amount"]] +
                           [[x["number"], x["date"], x["bill"], x["product"][:28], x["quantity"], (x["method"] or "").upper(), rs(x["amount"])]
                            for x in r["refunds"]], [22 * mm, 22 * mm, 22 * mm, 46 * mm, 10 * mm, 16 * mm, 32 * mm], right_from=4))

    story += [Spacer(1, 4 * mm)] + [Paragraph(escape("Note: " + n), small) for n in notes(data)]
    doc.build(story)
    return buf.getvalue()


# ----------------------------------------------------------------------------- Excel

def to_xlsx(data: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    money_fmt = '#,##0.00'
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="EAEFE7")
    wb = Workbook()

    def sheet(ws, header, rows, money_cols=(), widths=None):
        ws.append(header)
        for cell in ws[ws.max_row]:
            cell.font, cell.fill = bold, head_fill
        for r in rows:
            ws.append(list(r))
        for col in money_cols:
            for row in ws.iter_rows(min_row=2, min_col=col, max_col=col):
                for cell in row:
                    if isinstance(cell.value, (int, float)):
                        cell.number_format = money_fmt
        for i, w in enumerate(widths or [], start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Summary"
    ws.append([f"{shop_profile()['name']} · {data['title']}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([_range_text(data)])
    ws.append([])
    ws.append(["Item", "Amount (Rs.)"])
    for cell in ws[ws.max_row]:
        cell.font, cell.fill = bold, head_fill
    for k, v in summary_rows(data["summary"]):
        ws.append([k, v])
        if isinstance(v, float):
            ws.cell(ws.max_row, 2).number_format = money_fmt
    ws.append([])
    for n in notes(data):
        ws.append(["Note: " + n])
        ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=False)
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 18

    unit = {"day": "Day", "week": "Week", "month": "Month"}[data["breakdown_unit"]]
    sheet(wb.create_sheet("Breakdown"),
          [unit, "Bills", "Gross sales", "Discounts", "GST collected", "Net revenue", "COGS", "Gross profit", "Expenses", "Net profit",
           "Cash", "Card", "UPI"],
          [[r["label"], r["transactions"], r["gross_sales"], r["discounts"], r["gst_collected"], r["net_revenue"], r["cogs"],
            r["gross_profit"], r["operating_expenses"], r["net_profit"], r["cash_sales"], r["card_sales"], r["upi_sales"]]
           for r in data["breakdown"]],
          money_cols=range(3, 14), widths=[22, 8] + [14] * 11)
    sheet(wb.create_sheet("Payment methods"), ["Method", "Bills", "Amount", "Share %"],
          [[p["method"], p["count"], p["amount"], p["share"]] for p in data["payment_methods"]], money_cols=[3], widths=[14, 8, 16, 10])
    sheet(wb.create_sheet("Expenses"), ["Category", "Amount"],
          [[e["label"], e["amount"]] for e in data["expenses_by_category"]], money_cols=[2], widths=[28, 16])
    r = data["returns"]
    sheet(wb.create_sheet("Refunds"), ["Return", "Paid on", "Bill", "Product", "Qty", "Method", "Condition", "Amount"],
          [[x["number"], x["date"], x["bill"], x["product"], x["quantity"], (x["method"] or "").upper(), x["condition"].title(), x["amount"]]
           for x in r["refunds"]], money_cols=[8], widths=[12, 12, 12, 28, 6, 8, 12, 14])
    if r["cancelled"]:
        sheet(wb.create_sheet("Cancelled returns"), ["Return", "Cancelled on", "Bill", "Product", "Qty", "Reason"],
              [[x["number"], x["date"], x["bill"], x["product"], x["quantity"], x["reason"]] for x in r["cancelled"]],
              widths=[12, 12, 12, 28, 6, 40])
    sheet(wb.create_sheet("Cash verification"), ["Date", "Expected", "Counted", "Difference", "Status", "Verified by"],
          [[r["date"], r["expected"], r["actual"], r["difference"], r["status"].title(), r["verified_by"]] for r in data["cash"]["records"]],
          money_cols=[2, 3, 4], widths=[12, 14, 14, 14, 10, 28])

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
