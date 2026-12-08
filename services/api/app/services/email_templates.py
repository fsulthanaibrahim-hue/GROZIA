"""Customer emails about a return: submitted, approved, rejected, refund completed, cancelled.

Every figure comes from the saved return request (amounts, method, dates, remarks); nothing is invented. Each email has
an HTML part (table layout with inline styles, which is what Gmail, Outlook and phone mail apps render reliably,
600 px wide and fluid below that) and a plain-text part for mail apps that do not show HTML.
"""
from datetime import datetime
from decimal import Decimal
from html import escape

from app.core.config import IST

GREEN_DARK = "#17261F"
GREEN = "#1F7A4D"
CANVAS = "#F4F7F2"
LINE = "#E3E9E1"

METHOD = {"cash": "Cash", "card": "Card", "upi": "UPI"}
IN_SENTENCE = {"cash": "cash", "card": "card", "upi": "UPI"}  # "paid by cash", "paid by UPI"


def when(dt: datetime | None, with_time: bool = True) -> str:
    if dt is None:
        return "—"
    d = dt.astimezone(IST)
    return d.strftime("%d %b %Y, %I:%M %p IST") if with_time else d.strftime("%d %b %Y")


def rupees(v) -> str:
    return f"₹{Decimal(str(v)):,.2f}"


def _badge(label: str, tone: str) -> str:
    colours = {"pending": ("#FFF6DD", "#6B4E00"), "good": ("#E3F2E8", "#17633D"), "bad": ("#FDECEA", "#8A1F10")}
    bg, fg = colours[tone]
    return (f'<span style="display:inline-block;padding:6px 12px;border-radius:999px;background:{bg};color:{fg};'
            f'font-size:13px;font-weight:700;letter-spacing:.2px">{escape(label)}</span>')


def _layout(shop: dict, *, preheader: str, heading: str, badge: str, paragraphs: list[str], rows: list[tuple[str, str]],
            note: tuple[str, str] | None, closing: list[str]) -> str:
    """The shared GROZIA frame. paragraphs / closing are plain text (escaped here); rows are (label, value) pairs."""
    name = escape(shop.get("name") or "GROZIA")
    tagline = escape(shop.get("tagline") or "")
    p = "".join(f'<p style="margin:0 0 14px;font-size:15px;line-height:1.6;color:{GREEN_DARK}">{escape(x)}</p>' for x in paragraphs)
    trs = "".join(
        f'<tr><td style="padding:11px 16px;border-top:1px solid {LINE};font-size:13px;color:#5B6B62;width:42%;vertical-align:top">{escape(k)}</td>'
        f'<td style="padding:11px 16px;border-top:1px solid {LINE};font-size:14px;color:{GREEN_DARK};font-weight:600;vertical-align:top">{v}</td></tr>'
        for k, v in rows)
    note_html = ""
    if note:
        note_html = (f'<tr><td style="padding:0 32px 8px"><div style="border-left:4px solid {GREEN};background:{CANVAS};border-radius:8px;'
                     f'padding:14px 16px;margin:4px 0 18px"><div style="font-size:12px;font-weight:700;text-transform:uppercase;'
                     f'letter-spacing:.6px;color:#5B6B62;margin-bottom:4px">{escape(note[0])}</div>'
                     f'<div style="font-size:15px;line-height:1.55;color:{GREEN_DARK}">{escape(note[1])}</div></div></td></tr>')
    close = "".join(f'<p style="margin:0 0 10px;font-size:14px;line-height:1.6;color:{GREEN_DARK}">{escape(x)}</p>' for x in closing)
    contact = " · ".join(escape(x) for x in (shop.get("address"), shop.get("phone"), shop.get("email")) if x)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{escape(heading)}</title></head>
<body style="margin:0;padding:0;background:{CANVAS};font-family:'Segoe UI',Roboto,Helvetica,Arial,sans-serif;-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{escape(preheader)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{CANVAS}"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;border-radius:18px;overflow:hidden;border:1px solid {LINE}">
<tr><td style="background:{GREEN_DARK};padding:24px 32px">
  <div style="font-size:24px;font-weight:800;letter-spacing:2px;color:#ffffff">{name}</div>
  {f'<div style="font-size:13px;color:#BFD3C6;margin-top:4px">{tagline}</div>' if tagline else ''}
</td></tr>
<tr><td style="padding:30px 32px 6px">
  <div style="margin-bottom:14px">{badge}</div>
  <h1 style="margin:0 0 16px;font-size:22px;line-height:1.3;color:{GREEN_DARK};font-weight:800">{escape(heading)}</h1>
  {p}
</td></tr>
<tr><td style="padding:4px 32px 20px">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid {LINE};border-radius:12px;border-collapse:separate;overflow:hidden">
  <tr><td colspan="2" style="padding:12px 16px;background:{CANVAS};font-size:12px;font-weight:700;letter-spacing:.6px;text-transform:uppercase;color:#5B6B62">Return details</td></tr>
  {trs}
  </table>
</td></tr>
{note_html}
<tr><td style="padding:0 32px 26px">{close}
  <p style="margin:16px 0 0;font-size:14px;color:{GREEN_DARK}">Warm regards,<br><b>{name}</b></p>
</td></tr>
<tr><td style="padding:18px 32px;background:{CANVAS};border-top:1px solid {LINE};font-size:12px;line-height:1.6;color:#5B6B62">
  {contact + '<br>' if contact else ''}This is an automatic message about your return. Please quote your return number if you contact us.
</td></tr>
</table></td></tr></table></body></html>"""


def _text(heading: str, paragraphs: list[str], rows: list[tuple[str, str]], note: tuple[str, str] | None, closing: list[str],
          shop: dict) -> str:
    out = [heading, "", *paragraphs, "", "RETURN DETAILS", *(f"{k}: {v}" for k, v in rows)]
    if note:
        out += ["", f"{note[0]}: {note[1]}"]
    out += ["", *closing, "", "Warm regards,", shop.get("name") or "GROZIA"]
    contact = " · ".join(x for x in (shop.get("address"), shop.get("phone"), shop.get("email")) if x)
    if contact:
        out.append(contact)
    return "\n".join(out)


def build(kind: str, d: dict, shop: dict) -> tuple[str, str, str]:
    """(subject, html, text) for one return email. d: the return's saved facts (see return_emails.facts)."""
    ref, bill = d["number"], d["bill_number"]
    hi = f"Dear {d['customer_name']},"
    product = f"{d['quantity']} × {d['product']}"
    if kind == "submitted":
        subject = f"GROZIA – Your Return Request Has Been Submitted (Return #{ref})"
        heading = "We have received your return request"
        badge = _badge("Pending approval", "pending")
        paras = [hi, f"Your request to return items from bill {bill} has been recorded as return {ref}.",
                 "It is not approved yet: the store Owner or Manager will review it. No refund has been made at this stage; "
                 "we will email you again as soon as a decision is made."]
        rows = [("Return number", ref), ("Original bill", bill), ("Product and quantity", product), ("Reason", d["reason"]),
                ("Requested on", when(d["created_at"])), ("Current status", "Pending approval")]
        note = ("Your description", d["description"]) if d["description"] else None
        closing = ["You do not need to do anything now."]
    elif kind == "approved":
        subject = f"GROZIA – Your Return Request Has Been Approved (Return #{ref})"
        heading = "Your return has been approved"
        badge = _badge("Approved", "good")
        done = d["status"] == "completed"
        refund_status = "Completed" if done else ("Cancelled" if d["status"] == "cancelled" else "Pending")
        paras = [hi, f"Good news: your return {ref} for bill {bill} has been approved by the store."]
        rows = [("Return number", ref), ("Original bill", bill), ("Approved product and quantity", product),
                ("Reason", d["reason"]), ("Approved on", when(d["decided_at"])), ("Refund amount", rupees(d["refund_amount"])),
                ("Refund method", METHOD.get(d["refund_method"] or "", d["refund_method"] or "To be confirmed")),
                ("Refund status", refund_status)]
        note = ("Note from the store", d["remarks"]) if d["remarks"] else None
        if done:
            closing = ["Your refund has already been completed; a separate confirmation has been sent."]
        else:
            closing = [f"Next step: the store will pay your refund of {rupees(d['refund_amount'])} by "
                       f"{IN_SENTENCE.get(d['refund_method'] or '', 'the agreed method')}. Please keep your bill {bill} with you.",
                       "We will send another email when the refund is completed."]
    elif kind == "rejected":
        subject = f"GROZIA – Update on Your Return Request (Return #{ref})"
        heading = "An update on your return request"
        badge = _badge("Not approved", "bad")
        paras = [hi, f"Thank you for your patience. After review, we are unable to approve return {ref} for bill {bill}.",
                 "No refund will be made for this request, and no change has been made to your purchase."]
        rows = [("Return number", ref), ("Original bill", bill), ("Product", d["product"]), ("Decision date", when(d["decided_at"]))]
        note = ("Reason given by the store", d["remarks"] or "No reason was recorded.")
        closing = ["If you have any questions or new information about this item, please contact the store and quote your return number. "
                   "We are happy to help."]
    elif kind == "refund_completed":
        subject = f"GROZIA – Your Refund Has Been Completed (Return #{ref})"
        heading = "Your refund has been completed"
        badge = _badge("Refund completed", "good")
        paras = [hi, f"The refund for return {ref} (bill {bill}) has been paid."]
        rows = [("Return number", ref), ("Original bill", bill), ("Product and quantity", product),
                ("Refund amount", rupees(d["refund_amount"])), ("Refund method", METHOD.get(d["refund_method"] or "", d["refund_method"] or "—"))]
        if d["refund_reference"]:
            rows.append(("Transaction reference", d["refund_reference"]))
        rows.append(("Completed on", when(d["refunded_at"])))
        note = None
        closing = ["Thank you for shopping with us."]
    elif kind == "cancelled":
        subject = f"GROZIA – Your Return Request Has Been Cancelled (Return #{ref})"
        heading = "Your return request has been cancelled"
        badge = _badge("Cancelled", "pending")
        paras = [hi, f"Your return request {ref} for bill {bill} has been cancelled, so it will not go ahead.",
                 "No refund has been made for this request, and your purchase stays as it was."]
        rows = [("Return number", ref), ("Original bill", bill), ("Product and quantity", product), ("Status", "Cancelled"),
                ("Cancelled on", when(d["cancelled_at"]))]
        note = ("Reason for cancelling", d["cancel_reason"] or "No reason was recorded.")
        closing = ["If this was not what you expected, please contact the store and quote your return number."]
    else:
        raise ValueError(f"unknown return email kind {kind}")
    rows_html = [(k, escape(str(v))) for k, v in rows]
    html = _layout(shop, preheader=f"{heading} · Return {ref}", heading=heading, badge=badge, paragraphs=paras, rows=rows_html,
                   note=note, closing=closing)
    return subject, html, _text(heading, paras, rows, note, closing, shop)
