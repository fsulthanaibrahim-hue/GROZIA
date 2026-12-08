"""Point-of-sale billing and customer purchase history.

Customers are identified by their mobile number (unique). Every checkout
creates a Bill linked to exactly one customer; prices are taken from the
products table on the server, never from the client.
"""

import re
from decimal import ROUND_HALF_UP, Decimal

from fastapi import Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, object_session, selectinload

from app import models
from app.api.dependencies import require_any_page
from app.schemas import MOBILE_ERROR, MOBILE_RE
from app.services.customers import address_line, contact  # the same customer details on every screen

CENT = Decimal("0.01")


PHONE_ERROR = "Enter a valid 10-digit mobile number"


D0 = Decimal("0")


def money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def normalize_phone(raw: str | None) -> str:
    """Return a canonical 10-digit Indian mobile number or raise 422.

    Accepts common ways cashiers type numbers: spaces, dashes, +91, 91 or 0 prefixes.
    """
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10 or digits[0] not in "6789":
        raise HTTPException(status_code=422, detail=PHONE_ERROR)
    return digits


def require_mobile(raw: str | None) -> str:
    """Mobile number fields: exactly 10 digits starting with 6-9, nothing else (same rule as the UI)."""
    if raw is None or not MOBILE_RE.fullmatch(raw):
        raise HTTPException(status_code=422, detail=MOBILE_ERROR)
    return raw


def bill_number(bill_id: int) -> str:
    return f"GZ-{bill_id:06d}"


def allocate_bill_discount(line_totals: list[Decimal], bill_discount: Decimal) -> list[Decimal]:
    """Split a bill-level discount across lines in proportion to each line's amount.

    Shares are rounded to paise; the rounding remainder goes to the largest line,
    so the shares always add up to exactly the bill discount.
    """
    shares = [Decimal("0.00")] * len(line_totals)
    total = sum(line_totals, Decimal("0"))
    if bill_discount <= 0 or total <= 0:
        return shares
    for i, amount in enumerate(line_totals):
        shares[i] = money(bill_discount * amount / total)
    largest = max(range(len(line_totals)), key=lambda i: line_totals[i])
    shares[largest] += bill_discount - sum(shares, Decimal("0"))
    return shares


def included_gst(amount: Decimal, rate: Decimal | None) -> Decimal | None:
    """GST contained in a GST-inclusive amount: amount x rate / (100 + rate)."""
    if rate is None:
        return None
    return money(amount * rate / (Decimal(100) + rate))


def price_lines(products: dict[int, "models.Product"], items, bill_discount: Decimal) -> dict:
    """Price a cart from the database - THE calculation used by checkout and by the till's live quote:
    unit price = the product's selling price (GST included), line = unit x quantity - its discount, bill discount
    shared over the lines in proportion (allocate_bill_discount), GST = the GST contained in each line after its share
    (included_gst; None when the product has no GST rate - never guessed). Raises 422 for a discount above its amount."""
    lines, subtotal, line_discounts = [], Decimal("0"), Decimal("0")
    for item in items:
        p = products[item.product_id]
        unit = money(p.price)
        gross = money(unit * item.quantity)
        disc = money(item.discount)
        if disc > gross:
            raise HTTPException(status_code=422, detail=f"Discount on {p.name} is more than its price")
        subtotal += gross
        line_discounts += disc
        lines.append((p, unit, item.quantity, disc, gross - disc, p.gst_rate))
    bill_discount = money(bill_discount)
    if bill_discount > subtotal - line_discounts:
        raise HTTPException(status_code=422, detail="Bill discount is more than the bill amount")
    shares = allocate_bill_discount([ln[4] for ln in lines], bill_discount)
    taxes = [included_gst(ln[4] - share, ln[5]) for ln, share in zip(lines, shares)]
    return {"lines": lines, "shares": shares, "taxes": taxes, "subtotal": subtotal, "line_discounts": line_discounts,
            "bill_discount": bill_discount, "total": subtotal - line_discounts - bill_discount}


def tax_summary(b: models.Bill) -> dict:
    """GST breakup by rate (CGST + SGST halves) for a GST-inclusive bill."""
    shares = allocate_bill_discount([i.line_total for i in b.items], b.bill_discount)
    groups: dict[Decimal, dict[str, Decimal]] = {}
    untaxed = 0
    for item, share in zip(b.items, shares):
        if item.gst_rate is None or item.tax_amount is None:
            untaxed += 1
            continue
        g = groups.setdefault(item.gst_rate, {"taxable": Decimal("0"), "tax": Decimal("0")})
        g["taxable"] += item.line_total - share - item.tax_amount
        g["tax"] += item.tax_amount
    rows = []
    for rate in sorted(groups):
        tax = groups[rate]["tax"]
        cgst = money(tax / 2)
        rows.append({
            "rate": float(rate),
            "taxable_value": float(groups[rate]["taxable"]),
            "cgst": float(cgst),
            "sgst": float(tax - cgst),
            "tax": float(tax),
        })
    return {
        "inclusive": True,
        "rows": rows,
        "total_tax": float(sum((groups[r]["tax"] for r in groups), Decimal("0"))),
        "items_without_rate": untaxed,
    }


PAYMENT_NAMES = {"cash": "Cash", "card": "Card", "upi": "UPI", "split": "Split"}


def serialize_payments(b: models.Bill) -> list[dict]:
    return [{"method": p.method, "amount": float(p.amount), "tendered": float(p.tendered) if p.tendered is not None else None,
             "change": float(p.tendered - p.amount) if p.tendered is not None else None, "reference": p.reference}
            for p in b.payments]


def change_due(b: models.Bill):
    """Change handed back: cash given minus the cash part of the bill (the whole total for a cash-only bill)."""
    cash = next((p for p in b.payments if p.method == "cash"), None)
    if cash is not None:
        return float(cash.tendered - cash.amount) if cash.tendered is not None else None
    return float(b.amount_tendered - b.total) if b.amount_tendered is not None else None


def serialize_bill(b: models.Bill) -> dict:
    tendered = b.amount_tendered
    paid = b.payment_status == "paid"
    credit = money(b.credit_amount or 0)
    owed = D0
    if paid and credit > 0:
        from app.services.customer_accounts import bill_allocated
        owed = credit - bill_allocated(object_session(b), b.id)
    return {
        "id": b.id,
        "bill_number": bill_number(b.id),
        "created_at": b.created_at.isoformat(),
        "cashier": b.cashier_email,
        "payment_method": b.payment_method,
        "payment_status": b.payment_status,
        # what was collected and what is still owed (customer_credit.py has the rules): a confirmed payment covers the bill
        # a cancelled bill was paid back in full: nothing collected, nothing owed
        "amount_paid": float(money(b.total) - owed) if paid else 0.0,
        "balance_due": float(owed),
        "credit_amount": float(credit),  # put on the customer's account at the till (sold on credit)
        "due_date": b.due_date.isoformat() if b.due_date else None,
        "amount_tendered": float(tendered) if tendered is not None else None,
        "change_due": change_due(b),
        "payment_reference": b.payment_reference,
        "payments": serialize_payments(b),
        "shift_id": b.shift_id,
        "discount_approved_by": b.discount_approver.email if b.discount_approved_by and b.discount_approver else None,
        "cancellation": {"at": b.cancelled_at.isoformat(), "by": b.canceller.email if b.canceller else None,
                         "reason": b.cancel_reason} if b.payment_status == "cancelled" and b.cancelled_at else None,
        "subtotal": float(b.subtotal),
        "bill_discount": float(b.bill_discount),
        "discount_total": float(b.discount_total),
        "total": float(b.total),
        "item_count": sum(i.quantity for i in b.items),
        # The linked customer's current details (bills store only customer_id; see services/customers.py).
        "customer": {"id": b.customer.id, "name": b.customer.name, "phone": b.customer.phone, "email": b.customer.email,
                     "address": b.customer.address, "city": b.customer.city, "state": b.customer.state,
                     "country": b.customer.country, "postal_code": b.customer.postal_code,
                     "address_line": address_line(b.customer)}
        if b.customer else None,
        "items": [
            {
                "product_id": i.product_id,
                "name": i.product_name,
                "unit_price": float(i.unit_price),
                "quantity": i.quantity,
                "discount": float(i.discount),
                "line_total": float(i.line_total),
                "gst_rate": float(i.gst_rate) if i.gst_rate is not None else None,
                "tax_amount": float(i.tax_amount) if i.tax_amount is not None else None,
                "batch_id": i.batch_id,
            }
            for i in b.items
        ],
        "tax": tax_summary(b),
    }


def customer_stats(db: Session, customer_ids: list[int]) -> dict[int, dict]:
    if not customer_ids:
        return {}
    rows = (
        db.query(
            models.Bill.customer_id,
            func.count(models.Bill.id),
            func.coalesce(func.sum(models.Bill.total), 0),
            func.max(models.Bill.created_at),
            func.min(models.Bill.created_at),
        )
        .filter(models.Bill.customer_id.in_(customer_ids), models.Bill.payment_status == "paid")  # cancelled bills are not purchases
        .group_by(models.Bill.customer_id)
        .all()
    )
    out = {cid: {"visits": 0, "total_spent": 0.0, "last_visit": None, "first_visit": None} for cid in customer_ids}
    for cid, visits, spent, last, first in rows:
        out[cid] = {
            "visits": visits,
            "total_spent": float(spent),
            "last_visit": last.isoformat() if last else None,
            "first_visit": first.isoformat() if first else None,
        }
    return out


def serialize_customer(c: models.Customer, stats: dict) -> dict:
    account = {"outstanding": 0.0, "overdue": 0.0, "available_credit": 0.0}
    if c.credit_limit and c.credit_limit > 0:  # a credit customer: what the till may still put on their account
        from app.services.customer_accounts import totals
        t = totals(object_session(c), c)
        account = {k: t[k] for k in account}
    return {
        **contact(c),
        "credit_limit": float(c.credit_limit or 0),
        "credit_days": c.credit_days,
        **account,
        "member_since": c.created_at.isoformat() if c.created_at else None,
        **stats,
    }


def bills_query(db: Session):
    return db.query(models.Bill).options(selectinload(models.Bill.items), selectinload(models.Bill.customer),
                                         selectinload(models.Bill.payments))


def check_stock(db: Session, items) -> None:
    """Refuse to sell more units than a counted product can sell. Sellable = stock on hand minus the units in batches
    that have expired (expired stock is never sold). A line with a batch (a scanned batch code) needs that batch to be
    this product's, not expired and to hold enough units. The product rows stay locked (in id order, like
    stock.sale_movements) until the bill commits, so two tills cannot both sell the last units. Products that were
    never counted have no known stock and are not limited."""
    from app.services import finance
    want: dict[int, int] = {}
    per_batch: dict[int, tuple[int, int]] = {}
    for i in items:
        want[i.product_id] = want.get(i.product_id, 0) + i.quantity
        if getattr(i, "batch_id", None):
            pid, n = per_batch.get(i.batch_id, (i.product_id, 0))
            per_batch[i.batch_id] = (i.product_id, n + i.quantity)
    P, B = models.Product, models.StockBatch
    rows = db.query(P.id, P.name, P.stock_quantity).filter(P.id.in_(want)).order_by(P.id).with_for_update().all()
    today = finance.today_ist()
    expired = dict(db.query(B.product_id, func.coalesce(func.sum(B.remaining_quantity), 0))
                   .filter(B.product_id.in_(want), B.location_id == models.STORE_ID, B.remaining_quantity > 0, B.expires_on < today)
                   .group_by(B.product_id).all())
    names = {pid: name for pid, name, _ in rows}
    for bid, (pid, n) in sorted(per_batch.items()):
        b = db.get(B, bid)
        if b is None or b.product_id != pid:
            raise HTTPException(status_code=422, detail=f"That batch does not belong to {names.get(pid, 'this product')}")
        if b.location_id != models.STORE_ID:
            raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} of {names[pid]} is in the Godown: only Store stock "
                                                        "is sold. Transfer it to the Store first.")
        if b.expires_on is not None and b.expires_on < today:
            raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} of {names[pid]} expired on {b.expires_on:%d %b %Y}: "
                                                        "expired stock cannot be sold")
        if n > b.remaining_quantity:
            raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} of {names[pid]} has only {b.remaining_quantity} "
                                                        f"unit(s) left. Reduce the quantity or scan another batch.")
    short = []
    for pid, name, stock in rows:
        if stock is None:
            continue
        sellable = max(stock - int(expired.get(pid, 0)), 0)
        if want[pid] > sellable:
            short.append((name, sellable, int(expired.get(pid, 0))))
    if short:
        # The Godown is never sold from: when it holds more, say so (a Store Manager moves it to the Store first)
        from app.services import locations
        g = locations.godown_quantities(db, [pid for pid, name, _ in rows if name in {s[0] for s in short}])
        gnames = {name for pid, name, _ in rows if g.get(pid, 0) > 0}
        parts = [f"{name}: {'out of stock' if left == 0 else f'only {left} left'}" + (f" ({gone} expired, not for sale)" if gone else "")
                 for name, left, gone in short]
        hint = (" Additional stock of " + ", ".join(sorted(gnames)) + " is in the Godown: request a transfer to the Store."
                if gnames else "")
        raise HTTPException(status_code=409, detail="Not enough stock. " + "; ".join(parts) + ". Reduce the quantity and try again." + hint)


def replayed_checkout(db: Session, bill: models.Bill) -> dict:
    """Response for a checkout that was already completed (same client_txn_id)."""
    stats = customer_stats(db, [bill.customer_id])[bill.customer_id]
    return {
        "bill": serialize_bill(bill),
        "customer": serialize_customer(bill.customer, stats),
        "new_customer": False,
        "replayed": True,
    }


RETURN_LABEL = {"pending_approval": "Pending", "awaiting_information": "Pending", "approved": "Approved",
                "completed": "Completed", "rejected": "Rejected", "cancelled": "Cancelled"}


def bill_returns(db: Session, bill_ids: list[int]) -> dict[int, list[dict]]:
    """Return requests per bill (one query), so bill screens show each bill's return status."""
    if not bill_ids:
        return {}
    R = models.ReturnRequest
    out: dict[int, list[dict]] = {}
    for r in db.query(R).filter(R.bill_id.in_(bill_ids)).order_by(R.id).all():
        out.setdefault(r.bill_id, []).append({
            "id": r.id, "number": f"RR-{r.id:06d}", "product": r.product_name, "quantity": r.quantity,
            "status": r.status, "status_label": RETURN_LABEL[r.status], "refund_amount": float(r.refund_amount)})
    return out


def with_returns(db: Session, bills: list[models.Bill]) -> list[dict]:
    rets = bill_returns(db, [b.id for b in bills])
    return [{**serialize_bill(b), "returns": rets.get(b.id, [])} for b in bills]


# --- Printing: only cashiers print bills. Everyone with access can still view them (GET /api/bills...). ---
BILL_PRINT_ROLES = ("Cashier",)


def require_bill_printer(user: dict = Depends(require_any_page(["billing", "customers", "accounts"]))) -> dict:
    if user.get("role") not in BILL_PRINT_ROLES:
        raise HTTPException(status_code=403, detail="Only cashiers can print bills. You can still view the bill.")
    return user


# --- Payments: what the till sends, checked against the total worked out on the server ---

def plan_payments(body, total: Decimal) -> tuple[str, list[dict]]:
    """Validate how the bill is paid and return (bills.payment_method, bill_payments rows).

    A single method pays the whole total. A split (2-3 methods, each once) must add up to the total exactly. Cash may
    be handed over in excess (change); card and UPI amounts are recorded as the cashier confirmed them at the
    machine / app (there is no payment gateway, so nothing here claims an online verification)."""
    if body.payments:
        parts = body.payments
        methods = [p.method for p in parts]
        if len(set(methods)) != len(methods):
            raise HTTPException(status_code=422, detail="Each payment method can be used once in a split payment")
        if total == 0:
            raise HTTPException(status_code=422, detail="Nothing to pay on this bill: complete it without payment parts")
        rows = []
        for p in parts:
            amount = money(p.amount)
            if p.method != "cash" and p.tendered is not None:
                raise HTTPException(status_code=422, detail="Cash received can only be entered for the cash part")
            if p.tendered is not None and money(p.tendered) < amount:
                raise HTTPException(status_code=422,
                                    detail=f"Cash received (Rs. {money(p.tendered)}) is less than the cash part (Rs. {amount})")
            reference = None if p.method == "cash" else ((p.reference or "").strip() or None)
            rows.append({"method": p.method, "amount": amount,
                         "tendered": money(p.tendered) if p.tendered is not None else None, "reference": reference})
        paid = sum((r["amount"] for r in rows), Decimal("0"))
        if paid != total:
            raise HTTPException(status_code=422, detail=f"The payments add up to Rs. {paid}, but the bill total is Rs. {total}. "
                                                        f"{'Add' if paid < total else 'Remove'} Rs. {abs(total - paid)}.")
        return ("split" if len(rows) > 1 else rows[0]["method"]), rows

    method = body.payment_method
    tendered = reference = None
    if method == "cash":
        if body.amount_tendered is not None:
            tendered = money(body.amount_tendered)
            if tendered < total:
                raise HTTPException(status_code=422,
                                    detail=f"Amount received (Rs. {tendered}) is less than the bill total (Rs. {total})")
    else:
        reference = (body.payment_reference or "").strip() or None
    return method, ([{"method": method, "amount": total, "tendered": tendered, "reference": reference}] if total > 0 else [])


# --- Discount limit for cashiers ---

DISCOUNT_APPROVER_ROLES = ("Owner", "Store Manager")


def discount_limit_percent() -> Decimal:
    """CASHIER_DISCOUNT_LIMIT_PERCENT (default 10): the most a Cashier may take off a bill (item + bill discounts, as a %
    of the subtotal) without an Owner or Store Manager approving it at the till."""
    import os
    try:
        value = Decimal(os.getenv("CASHIER_DISCOUNT_LIMIT_PERCENT", "10").strip())
    except Exception:
        value = Decimal("10")
    if not value.is_finite():
        value = Decimal("10")
    return min(max(value, Decimal("0")), Decimal("100"))


def discount_needs_approval(role: str | None, subtotal: Decimal, discount: Decimal) -> Decimal | None:
    """The allowed rupee amount when this discount is above the role's limit, else None."""
    if role in DISCOUNT_APPROVER_ROLES or discount <= 0:
        return None
    allowed = money(subtotal * discount_limit_percent() / 100)
    return allowed if discount > allowed else None


def check_discount_approval(db: Session, approval, cashier_email: str) -> models.User:
    """The approver's sign-in, checked like a login (same message for an unknown email and a wrong password)."""
    from app.core.security import verify_password
    u = db.query(models.User).filter(func.lower(models.User.email) == approval.email.strip().lower()).first()
    try:
        ok = u is not None and verify_password(approval.password, u.hashed_password)
    except ValueError:
        ok = False
    if not ok:
        db.add(models.AuditLog(user_email=cashier_email, action="DISCOUNT_APPROVAL_FAILED",
                               details=f"Approval sign-in refused for {approval.email.strip()[:100]}"))
        db.commit()
        raise HTTPException(status_code=403, detail="The approver's email or password is not correct")
    if u.role not in DISCOUNT_APPROVER_ROLES:
        raise HTTPException(status_code=403, detail="Only an Owner or Store Manager can approve this discount")
    if u.email.lower() == cashier_email.lower():
        raise HTTPException(status_code=403, detail="A discount cannot be approved by the person making the bill")
    return u


# --- Scanning: what a barcode / QR code can identify ---

QR_PRODUCT = re.compile(r"(?i)^grozia:product:(\d{1,9})$")


def scanned_codes(raw: str) -> tuple[int | None, list[str]]:
    """(GROZIA product id, barcode candidates) from a scanned value. A QR code is only trusted when it holds a supported
    identifier: a GROZIA product QR (grozia:product:<id>), a GS1 Digital Link (.../01/<GTIN>), a link or JSON with a
    barcode / sku / gtin field, or a plain barcode. Anything else matches nothing."""
    import json
    from urllib.parse import parse_qs, urlparse
    code = raw.strip()
    m = QR_PRODUCT.match(code)
    if m:
        return int(m.group(1)), []
    if code.startswith("{"):
        try:
            data = json.loads(code)
        except ValueError:
            return None, []
        if isinstance(data, dict):
            vals = [str(data[k]).strip() for k in ("barcode", "sku", "gtin", "code") if isinstance(data.get(k), (str, int))]
            return None, [v for v in vals if v]
        return None, []
    if re.match(r"(?i)^https?://", code):
        u = urlparse(code)
        gs1 = re.search(r"/01/(\d{8,14})(?:/|$)", u.path)
        if gs1:
            return None, [gs1.group(1)]
        q = parse_qs(u.query)
        return None, [q[k][0].strip() for k in ("barcode", "sku", "gtin", "code") if q.get(k) and q[k][0].strip()]
    return None, [code] if 0 < len(code) <= 32 else []
