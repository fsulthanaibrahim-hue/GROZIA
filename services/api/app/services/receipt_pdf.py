"""PDF versions of a saved bill: 80 mm / 58 mm thermal receipts and an A4 tax invoice.

Input is the serialized bill from billing.serialize_bill (actual database values) and
the shop profile. Rendering only reads data; it never changes the bill or stock.

Amounts use "Rs." because the PDF's built-in fonts have no rupee glyph.
"""

from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.config import IST

PAYMENT_LABEL = {"cash": "Cash", "card": "Card", "upi": "UPI", "split": "Split", "credit": "On account"}


BRAND = colors.HexColor("#17261F")


def amount(value: float) -> str:
    return f"{value:,.2f}"


def rs(value: float) -> str:
    return f"Rs. {value:,.2f}"


def bill_datetime(bill: dict) -> str:
    return datetime.fromisoformat(bill["created_at"]).astimezone(IST).strftime("%d %b %Y, %I:%M %p")


def rate_label(rate: float) -> str:
    return f"{rate:g}%"


def payment_lines(bill: dict) -> list[tuple[str, str]]:
    credit = bill.get("credit_amount") or 0
    status = bill["payment_status"].upper() if not credit else ("ON ACCOUNT" if bill.get("balance_due") else "PAID")
    rows = [("Payment", f"{PAYMENT_LABEL.get(bill['payment_method'], bill['payment_method'])} - {status}")]
    if credit:  # sold on credit: what went on the customer's account and when it is due
        rows.append(("On account", amount(credit)))
        rows.append(("Due date", datetime.fromisoformat(bill["due_date"]).strftime("%d %b %Y")))
    if bill["payment_method"] == "split":  # each part of a split payment, as recorded at the till
        for part in bill.get("payments") or []:
            label = PAYMENT_LABEL.get(part["method"], part["method"])
            rows.append((f"  {label}", amount(part["amount"]) + (f" (ref {part['reference']})" if part.get("reference") else "")))
            if part.get("tendered") is not None:
                rows.append(("  Cash received", amount(part["tendered"])))
                rows.append(("  Change", amount(part["change"])))
        return rows
    if bill.get("payment_reference"):
        rows.append(("Reference", bill["payment_reference"]))
    if bill.get("amount_tendered") is not None:
        rows.append(("Cash received", amount(bill["amount_tendered"])))
        rows.append(("Change", amount(bill["change_due"])))
    return rows


# --------------------------------------------------------------------------- thermal

class _Thermal:
    """Two passes over the same layout: measure the height, then draw on a page of exactly that height."""

    def __init__(self, width_mm: float):
        self.width = width_mm * mm
        self.margin = 3 * mm if width_mm < 70 else 4 * mm
        self.inner = self.width - 2 * self.margin
        self.size = 7.2 if width_mm < 70 else 8.4
        self.ops: list[tuple] = []

    # layout primitives -------------------------------------------------
    def lh(self, size=None):
        return (size or self.size) * 1.32

    def center(self, text, bold=False, size=None):
        font = "Helvetica-Bold" if bold else "Helvetica"
        for line in simpleSplit(text, font, size or self.size, self.inner):
            self.ops.append(("center", line, font, size or self.size))

    def left_right(self, left, right, bold=False, size=None):
        self.ops.append(("lr", left, right, "Helvetica-Bold" if bold else "Helvetica", size or self.size))

    def wrap(self, text, bold=False, size=None):
        font = "Helvetica-Bold" if bold else "Helvetica"
        for line in simpleSplit(text, font, size or self.size, self.inner):
            self.ops.append(("left", line, font, size or self.size))

    def rule(self):
        self.ops.append(("rule",))

    def space(self, h=2):
        self.ops.append(("space", h))

    def logo(self):
        self.ops.append(("logo",))

    # rendering ----------------------------------------------------------
    def _height(self, op):
        kind = op[0]
        if kind in ("center", "left", "lr"):
            return self.lh(op[-1])
        if kind == "rule":
            return 2.4 * mm
        if kind == "space":
            return op[1]
        if kind == "logo":
            return 9 * mm
        return 0

    def render(self) -> bytes:
        height = sum(self._height(op) for op in self.ops) + 2 * self.margin
        buf = BytesIO()
        c = canvas.Canvas(buf, pagesize=(self.width, height))
        y = height - self.margin
        for op in self.ops:
            h = self._height(op)
            kind = op[0]
            baseline = y - h + h * 0.25
            if kind == "center":
                c.setFont(op[2], op[3])
                c.drawCentredString(self.width / 2, baseline, op[1])
            elif kind == "left":
                c.setFont(op[2], op[3])
                c.drawString(self.margin, baseline, op[1])
            elif kind == "lr":
                c.setFont(op[3], op[4])
                c.drawString(self.margin, baseline, op[1])
                c.drawRightString(self.width - self.margin, baseline, op[2])
            elif kind == "rule":
                c.setDash(1, 1.5)
                c.setLineWidth(0.5)
                c.line(self.margin, y - h / 2, self.width - self.margin, y - h / 2)
                c.setDash()
            elif kind == "logo":
                _draw_logo(c, self.width / 2, y - h / 2, 3.6 * mm, colors.black)
            y -= h
        c.showPage()
        c.save()
        return buf.getvalue()


def _draw_logo(c, cx, cy, r, color):
    """GROZIA mark: a filled circle with a white leaf-cut 'G'."""
    c.setFillColor(color)
    c.circle(cx, cy, r, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", r * 1.35)
    c.drawCentredString(cx, cy - r * 0.47, "G")
    c.setFillColor(colors.black)


def _thermal(bill: dict, shop: dict, width_mm: float, duplicate: bool) -> bytes:
    t = _Thermal(width_mm)
    big = t.size * 1.55
    t.logo()
    t.center(shop["name"].upper(), bold=True, size=big)
    if shop["tagline"]:
        t.center(shop["tagline"])
    if shop["address"]:
        t.center(shop["address"])
    if shop["phone"]:
        t.center(f"Ph: {shop['phone']}")
    if shop["gstin"]:
        t.center(f"GSTIN: {shop['gstin']}")
    t.space(3)
    t.center("TAX INVOICE" + (" - DUPLICATE" if duplicate else ""), bold=True)
    t.rule()
    t.left_right("Bill No", bill["bill_number"], bold=True)
    t.left_right("Date", bill_datetime(bill))
    if bill.get("customer"):
        t.left_right("Customer", bill["customer"]["name"][:28])
        if bill["customer"].get("phone"):
            t.left_right("Phone", bill["customer"]["phone"])
        if bill["customer"].get("address_line"):
            t.wrap(bill["customer"]["address_line"])
    t.left_right("Cashier", bill["cashier"].split("@")[0])
    t.rule()
    t.left_right("Item / Qty x Rate", "Amount", bold=True)
    t.rule()
    for item in bill["items"]:
        t.wrap(item["name"], bold=True)
        gst = f"  GST {rate_label(item['gst_rate'])}" if item.get("gst_rate") is not None else ""
        t.left_right(f"  {item['quantity']} x {amount(item['unit_price'])}{gst}",
                     amount(item["quantity"] * item["unit_price"]))
        if item["discount"] > 0:
            t.left_right("  Discount", f"-{amount(item['discount'])}")
    t.rule()
    t.left_right(f"Subtotal ({bill['item_count']} items)", amount(bill["subtotal"]))
    if bill["discount_total"] > 0:
        t.left_right("Discount", f"-{amount(bill['discount_total'])}")
    t.left_right("GRAND TOTAL", rs(bill["total"]), bold=True, size=t.size * 1.3)
    t.rule()
    if shop.get("show_tax_breakup", True):  # Settings > Tax: the GST breakup can be left off the receipt
        _tax_lines(t, bill)
    for label, value in payment_lines(bill):
        t.left_right(label, value)
    t.rule()
    if shop["footer"]:
        t.center(shop["footer"])
    if shop.get("terms"):
        t.wrap(shop["terms"], size=t.size * 0.85)
    t.center("Prices are inclusive of GST", size=t.size * 0.9)
    return t.render()


def _tax_lines(t: _Thermal, bill: dict):
    tax = bill["tax"]
    if tax["rows"]:
        t.wrap("GST included in price", bold=True)
        for row in tax["rows"]:
            t.left_right(f"  @{rate_label(row['rate'])} on {amount(row['taxable_value'])}", amount(row["tax"]))
            t.left_right(f"    CGST {rate_label(row['rate'] / 2)} / SGST {rate_label(row['rate'] / 2)}",
                         f"{amount(row['cgst'])} / {amount(row['sgst'])}", size=t.size * 0.9)
        t.left_right("Total GST", amount(tax["total_tax"]), bold=True)
    if tax["items_without_rate"]:
        t.wrap(f"GST rate not set for {tax['items_without_rate']} item(s)", size=t.size * 0.9)
    t.rule()


# --------------------------------------------------------------------------- A4

def _a4(bill: dict, shop: dict, duplicate: bool) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"{shop['name']} {bill['bill_number']}", author=shop["name"])
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=12)
    small = ParagraphStyle("small", parent=base, fontSize=8, leading=10, textColor=colors.HexColor("#4b5563"))
    right = ParagraphStyle("right", parent=base, alignment=TA_RIGHT)
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=BRAND)
    h2 = ParagraphStyle("h2", parent=right, fontName="Helvetica-Bold", fontSize=13, leading=16)

    def p(text, style=base):
        return Paragraph(escape(str(text)), style)

    shop_lines = [x for x in (shop["tagline"], shop["address"],
                              f"Phone: {shop['phone']}" if shop["phone"] else "",
                              f"Email: {shop['email']}" if shop.get("email") else "",
                              f"GSTIN: {shop['gstin']}" if shop["gstin"] else "",
                              shop.get("registration", "")) if x]
    left = [p(shop["name"].upper(), h1)] + [p(x, small) for x in shop_lines]
    right_block = [p("TAX INVOICE" + (" (DUPLICATE)" if duplicate else ""), h2),
                   p(f"Invoice No: {bill['bill_number']}", right),
                   p(f"Date: {bill_datetime(bill)}", right),
                   p(f"Cashier: {bill['cashier']}", right)]
    header = Table([[_LogoFlowable(), left, right_block]], colWidths=[16 * mm, 92 * mm, 72 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))

    cust = bill.get("customer") or {}
    to_rows = [[p("Bill to", small)], [p(cust.get("name", "-"), base)], [p(f"Phone: {cust.get('phone') or '-'}", base)]]
    if cust.get("email"):
        to_rows.append([p(f"Email: {cust['email']}", base)])
    if cust.get("address_line"):
        to_rows.append([p(f"Address: {cust['address_line']}", base)])
    bill_to = Table(to_rows, colWidths=[180 * mm])
    bill_to.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#d1d5db")),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 2)]))

    rows = [["#", "Item", "Qty", "Rate", "Discount", "GST %", "Amount"]]
    for n, item in enumerate(bill["items"], 1):
        rows.append([str(n), p(item["name"]), str(item["quantity"]), amount(item["unit_price"]),
                     amount(item["discount"]) if item["discount"] else "-",
                     rate_label(item["gst_rate"]) if item.get("gst_rate") is not None else "not set",
                     amount(item["line_total"])])
    items = Table(rows, colWidths=[8 * mm, 74 * mm, 14 * mm, 22 * mm, 20 * mm, 16 * mm, 26 * mm], repeatRows=1)
    items.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 9),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAEFE7")),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, BRAND),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#e5e7eb")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    totals = [["Subtotal", amount(bill["subtotal"])]]
    if bill["discount_total"]:
        totals.append(["Discount", f"-{amount(bill['discount_total'])}"])
    if bill["tax"]["rows"]:
        totals.append(["GST included", amount(bill["tax"]["total_tax"])])
    totals.append(["Grand total", rs(bill["total"])])
    totals_t = Table(totals, colWidths=[40 * mm, 35 * mm], hAlign="RIGHT")
    totals_t.setStyle(TableStyle([
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONT", (0, 0), (-1, -1), "Helvetica", 9.5),
        ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 12),
        ("LINEABOVE", (0, -1), (-1, -1), 1, BRAND),
        ("TOPPADDING", (0, -1), (-1, -1), 5),
    ]))

    story = [header, Spacer(1, 6 * mm), bill_to, Spacer(1, 5 * mm), items, Spacer(1, 4 * mm), totals_t, Spacer(1, 6 * mm)]

    tax = bill["tax"]
    if tax["rows"] and shop.get("show_tax_breakup", True):
        tax_rows = [["GST rate", "Taxable value", "CGST", "SGST", "Total GST"]]
        for row in tax["rows"]:
            tax_rows.append([rate_label(row["rate"]), amount(row["taxable_value"]), amount(row["cgst"]),
                             amount(row["sgst"]), amount(row["tax"])])
        tax_t = Table(tax_rows, colWidths=[24 * mm, 34 * mm, 26 * mm, 26 * mm, 28 * mm], hAlign="LEFT")
        tax_t.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
            ("FONT", (0, 1), (-1, -1), "Helvetica", 8.5),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d1d5db")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3f4f6")),
        ]))
        story += [p("GST summary (prices are inclusive of GST)", small), Spacer(1, 1.5 * mm), tax_t, Spacer(1, 4 * mm)]
    if tax["items_without_rate"]:
        story += [p(f"GST rate not set for {tax['items_without_rate']} item(s).", small), Spacer(1, 3 * mm)]

    story += [p("  |  ".join(f"{k}: {v}" for k, v in payment_lines(bill)), base), Spacer(1, 8 * mm)]
    if shop["footer"]:
        story.append(p(shop["footer"], small))
    if shop.get("terms"):
        story.append(p(f"Terms: {shop['terms']}", small))
    story.append(p("This is a computer-generated invoice.", small))
    doc.build(story)
    return buf.getvalue()


class _LogoFlowable(Table):
    """Brand mark for the A4 header."""

    def __init__(self):
        super().__init__([[""]], colWidths=[14 * mm], rowHeights=[14 * mm])

    def draw(self):
        _draw_logo(self.canv, 7 * mm, 7 * mm, 6 * mm, BRAND)


# --------------------------------------------------------------------------- entry point

PAPERS = ("80mm", "58mm", "a4")


def render_bill_pdf(bill: dict, shop: dict, paper: str = "80mm", duplicate: bool = False) -> bytes:
    if paper == "a4":
        return _a4(bill, shop, duplicate)
    return _thermal(bill, shop, 80 if paper == "80mm" else 58, duplicate)
