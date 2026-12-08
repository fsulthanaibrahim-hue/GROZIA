"""PDFs for customer accounts: a receipt voucher (RCP-00001) and an account statement. Rendering only reads the
serialized data passed in (actual database values); it never changes anything. "Rs." because the built-in PDF fonts
have no rupee glyph."""
from datetime import date, datetime
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.config import IST
from app.services.receipt_pdf import BRAND, rs

METHOD = {"cash": "Cash", "card": "Card", "upi": "UPI", "bank": "Bank transfer"}
H = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=BRAND)
N = ParagraphStyle("n", fontName="Helvetica", fontSize=9.5, leading=13)
S = ParagraphStyle("s", fontName="Helvetica", fontSize=8, leading=11, textColor=colors.HexColor("#555555"))


def _d(iso: str) -> str:
    return date.fromisoformat(iso[:10]).strftime("%d %b %Y")


def _head(shop: dict, title: str) -> list:
    lines = [shop.get("name") or "GROZIA", shop.get("address") or "", shop.get("phone") and f"Phone {shop['phone']}",
             shop.get("gstin") and f"GSTIN {shop['gstin']}"]
    return [Paragraph(escape(shop.get("name") or "GROZIA"), H),
            *[Paragraph(escape(x), S) for x in lines[1:] if x],
            Spacer(1, 4 * mm), Paragraph(f"<b>{escape(title)}</b>", N), Spacer(1, 3 * mm)]


def _table(rows, widths, head=True, right_from=None):
    t = Table(rows, colWidths=widths, repeatRows=1 if head else 0)
    style = [("FONT", (0, 0), (-1, -1), "Helvetica", 8.5), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LINEBELOW", (0, 0), (-1, 0), 0.6, BRAND), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if head:
        style.append(("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5))
    if right_from is not None:
        style.append(("ALIGN", (right_from, 0), (-1, -1), "RIGHT"))
    t.setStyle(TableStyle(style))
    return t


def _build(story) -> bytes:
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm).build(story)
    return buf.getvalue()


def receipt_pdf(r: dict, shop: dict) -> bytes:
    c = r["customer"]
    story = _head(shop, f"Payment receipt {r['number']}" + ("  (VOIDED)" if r["status"] == "voided" else ""))
    info = [["Receipt date", _d(r["receipt_date"])], ["Received from", f"{c['name']}" + (f" ({c['phone']})" if c.get("phone") else "")],
            ["Amount", rs(r["amount"])], ["Paid by", METHOD.get(r["method"], r["method"]) + (f", ref {r['reference']}" if r.get("reference") else "")]]
    if r.get("notes"):
        info.append(["Notes", r["notes"]])
    story += [_table(info, [40 * mm, 130 * mm], head=False), Spacer(1, 5 * mm), Paragraph("<b>Applied to bills</b>", N), Spacer(1, 2 * mm),
              _table([["Bill", "Amount"]] + [[a["bill_number"], rs(a["amount"])] for a in r["allocations"]], [120 * mm, 50 * mm], right_from=1)]
    if r.get("void"):
        story += [Spacer(1, 4 * mm), Paragraph(escape(f"Voided {_d(r['void']['at'])} by {r['void']['by']}: {r['void']['reason']}"), N)]
    story += [Spacer(1, 8 * mm), Paragraph(escape(f"Recorded by {r['created_by']} on "
                                                  f"{datetime.fromisoformat(r['created_at']).astimezone(IST):%d %b %Y, %I:%M %p}"), S)]
    return _build(story)


def statement_pdf(st: dict, totals: dict, shop: dict) -> bytes:
    c = st["customer"]
    period = (f"{_d(st['date_from'])} to " if st.get("date_from") else "Up to ") + _d(st["date_to"])
    story = _head(shop, f"Account statement: {c['name']}" + (f" ({c['phone']})" if c.get("phone") else ""))
    story += [Paragraph(escape(period), N), Spacer(1, 3 * mm)]
    rows = [["Date", "Reference", "Description", "Debit", "Credit", "Balance"],
            ["", "", "Opening balance", "", "", rs(st["opening_balance"])]]
    rows += [[_d(x["date"]), x["reference"], Paragraph(escape(x["description"]), S), rs(x["debit"]) if x["debit"] else "",
              rs(x["credit"]) if x["credit"] else "", rs(x["balance"])] for x in st["lines"]]
    rows.append(["", "", "Closing balance", rs(st["total_debit"]), rs(st["total_credit"]), rs(st["closing_balance"])])
    story += [_table(rows, [22 * mm, 22 * mm, 60 * mm, 22 * mm, 22 * mm, 24 * mm], right_from=3), Spacer(1, 5 * mm),
              Paragraph(escape(f"Outstanding today: {rs(totals['outstanding'])} · overdue {rs(totals['overdue'])} · "
                               f"credit limit {rs(totals['credit_limit'])} · {totals['credit_days']} days to pay"), N)]
    return _build(story)
