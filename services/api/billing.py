"""Point-of-sale billing and customer purchase history.

Customers are identified by their mobile number (unique). Every checkout
creates a Bill linked to exactly one customer; prices are taken from the
products table on the server, never from the client.
"""
import re
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, selectinload

import models
import stock
from auth_guard import require_page, require_any_page
from database import get_db
from receipt_pdf import render_bill_pdf
from schemas import CheckoutIn, MOBILE_ERROR, MOBILE_RE, PrintBillIn
from shop import shop_profile
from pagination import PageParams, page_params, paginate, envelope

router = APIRouter()

CENT = Decimal("0.01")
PHONE_ERROR = "Enter a valid 10-digit mobile number"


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


def serialize_bill(b: models.Bill) -> dict:
    tendered = b.amount_tendered
    return {
        "id": b.id,
        "bill_number": bill_number(b.id),
        "created_at": b.created_at.isoformat(),
        "cashier": b.cashier_email,
        "payment_method": b.payment_method,
        "payment_status": b.payment_status,
        "amount_tendered": float(tendered) if tendered is not None else None,
        "change_due": float(tendered - b.total) if tendered is not None else None,
        "payment_reference": b.payment_reference,
        "subtotal": float(b.subtotal),
        "bill_discount": float(b.bill_discount),
        "discount_total": float(b.discount_total),
        "total": float(b.total),
        "item_count": sum(i.quantity for i in b.items),
        "customer": {"id": b.customer.id, "name": b.customer.name, "phone": b.customer.phone} if b.customer else None,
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
        .filter(models.Bill.customer_id.in_(customer_ids))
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
    return {
        "id": c.id,
        "name": c.name,
        "phone": c.phone,
        "credit_limit": float(c.credit_limit or 0),
        "member_since": c.created_at.isoformat() if c.created_at else None,
        **stats,
    }


def bills_query(db: Session):
    return db.query(models.Bill).options(selectinload(models.Bill.items), selectinload(models.Bill.customer))


# --- POS: product search ---
@router.get("/api/billing/products")
def billing_products(
    q: str = "",
    category: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=50, ge=1, le=1000),
    p: PageParams | None = Depends(page_params),
    db: Session = Depends(get_db),
    user: dict = Depends(require_page("billing")),
):
    query = db.query(models.Product).filter(models.Product.is_active.is_(True))
    on_sale = query
    term = q.strip()
    if term:
        like = f"%{term}%"
        conds = [models.Product.name.ilike(like), models.Product.category.ilike(like)]
        if term.isdigit():
            conds.append(models.Product.id == int(term))  # product code typed / scanned
        query = query.filter(or_(*conds))
    if category:
        query = query.filter(models.Product.category == category)
    query = query.order_by(models.Product.name, models.Product.id)
    out = lambda x: {"id": x.id, "name": x.name, "category": x.category, "price": float(x.price),
                     "gst_rate": float(x.gst_rate) if x.gst_rate is not None else None}
    if p is None:
        return [out(x) for x in query.limit(limit).all()]
    rows, total, p = paginate(query, p)
    # Category chips count everything on sale, independent of the search and the selected chip.
    cats = (on_sale.with_entities(models.Product.category, func.count(models.Product.id))
            .group_by(models.Product.category).order_by(models.Product.category).all())
    return envelope([out(x) for x in rows], total, p, categories=[{"name": c, "count": n} for c, n in cats],
                    on_sale=sum(n for _, n in cats))


# --- POS: look up a customer by phone while billing ---
@router.get("/api/billing/customers/lookup")
def lookup_customer(
    phone: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_page("billing")),
):
    normalized = require_mobile(phone)
    customer = db.query(models.Customer).filter(models.Customer.phone == normalized).first()
    if not customer:
        return {"found": False, "phone": normalized}
    stats = customer_stats(db, [customer.id])[customer.id]
    recent = (
        bills_query(db)
        .filter(models.Bill.customer_id == customer.id)
        .order_by(models.Bill.created_at.desc())
        .limit(5)
        .all()
    )
    return {
        "found": True,
        "phone": normalized,
        "customer": serialize_customer(customer, stats),
        "recent_bills": [serialize_bill(b) for b in recent],
    }


# --- POS: complete a bill ---
@router.post("/api/billing/checkout")
def checkout(
    body: CheckoutIn,
    db: Session = Depends(get_db),
    user: dict = Depends(require_page("billing")),
):
    # Idempotency: a retried or double-clicked payment returns the bill already saved.
    if body.client_txn_id is not None:
        existing = bills_query(db).filter(models.Bill.client_txn_id == body.client_txn_id).first()
        if existing:
            return replayed_checkout(db, existing)

    phone = body.customer_phone  # validated by CheckoutIn (exactly 10 digits)
    name = " ".join(body.customer_name.split())
    if not name:
        raise HTTPException(status_code=422, detail="Customer name is required")

    # Price every line from the database.
    ids = {i.product_id for i in body.items}
    products = {p.id: p for p in db.query(models.Product).filter(models.Product.id.in_(ids)).all()}
    missing = sorted(ids - products.keys())
    if missing:
        raise HTTPException(status_code=400, detail=f"Unknown product id(s): {missing}")
    inactive = sorted(p.name for p in products.values() if not p.is_active)
    if inactive:
        raise HTTPException(status_code=409, detail=f"No longer on sale: {', '.join(inactive)}")

    lines = []
    subtotal = Decimal("0")
    line_discounts = Decimal("0")
    for item in body.items:
        p = products[item.product_id]
        unit = money(p.price)
        gross = money(unit * item.quantity)
        disc = money(item.discount)
        if disc > gross:
            raise HTTPException(status_code=422, detail=f"Discount on {p.name} is more than its price")
        subtotal += gross
        line_discounts += disc
        lines.append((p, unit, item.quantity, disc, gross - disc, p.gst_rate))

    bill_discount = money(body.bill_discount)
    if bill_discount > subtotal - line_discounts:
        raise HTTPException(status_code=422, detail="Bill discount is more than the bill amount")
    total = subtotal - line_discounts - bill_discount

    # Payment details. The calculations above are unchanged; this only validates what was collected.
    amount_tendered = None
    payment_reference = None
    if body.payment_method == "cash":
        if body.amount_tendered is not None:
            amount_tendered = money(body.amount_tendered)
            if amount_tendered < total:
                raise HTTPException(
                    status_code=422,
                    detail=f"Amount received (Rs. {amount_tendered}) is less than the bill total (Rs. {total})",
                )
    else:
        payment_reference = (body.payment_reference or "").strip() or None

    # GST included in each line after its share of the bill discount (prices are GST-inclusive).
    shares = allocate_bill_discount([line[4] for line in lines], bill_discount)

    # Find-or-create the customer atomically: the unique index on phone makes
    # concurrent first-time checkouts for the same number resolve to one row.
    inserted = db.execute(
        pg_insert(models.Customer)
        .values(name=name, phone=phone, credit_limit=0, created_at=models.utcnow())
        .on_conflict_do_nothing(index_elements=["phone"])
    )
    is_new = inserted.rowcount == 1
    customer = db.query(models.Customer).filter(models.Customer.phone == phone).with_for_update().one()
    if not is_new and customer.name != name:
        db.add(models.AuditLog(user_email=user["sub"], action="UPDATE_CUSTOMER",
                               details=f"{phone}: name '{customer.name}' -> '{name}'"))
        customer.name = name
    if is_new:
        db.add(models.AuditLog(user_email=user["sub"], action="CREATE_CUSTOMER", details=f"{name} ({phone})"))

    bill = models.Bill(
        customer_id=customer.id,
        cashier_email=user["sub"],
        subtotal=subtotal,
        discount_total=line_discounts + bill_discount,
        bill_discount=bill_discount,
        total=total,
        payment_method=body.payment_method,
        payment_status="paid",
        amount_tendered=amount_tendered,
        payment_reference=payment_reference,
        client_txn_id=body.client_txn_id,
    )
    for (p, unit, qty, disc, line_total, rate), share in zip(lines, shares):
        bill.items.append(models.BillItem(
            product_id=p.id, product_name=p.name, unit_price=unit,
            quantity=qty, discount=disc, line_total=line_total,
            gst_rate=rate, tax_amount=included_gst(line_total - share, rate),
            unit_cost=p.cost_price,  # purchase cost at the time of sale, for cost of goods sold
        ))
    db.add(bill)
    try:
        db.flush()
    except IntegrityError:
        # Two submissions with the same client_txn_id raced and the other one won.
        db.rollback()
        if body.client_txn_id is None:
            raise
        existing = bills_query(db).filter(models.Bill.client_txn_id == body.client_txn_id).first()
        if existing is None:
            raise
        return replayed_checkout(db, existing)
    db.add(models.AuditLog(user_email=user["sub"], action="CREATE_BILL",
                           details=f"{bill_number(bill.id)} for {phone}: ₹{total}"))
    # Sold units leave the stock of counted products, in the same transaction as the bill (never blocks the sale).
    stock.sale_movements(db, bill, stock.user_id(db, user["sub"]))
    db.commit()

    bill = bills_query(db).filter(models.Bill.id == bill.id).one()
    stats = customer_stats(db, [customer.id])[customer.id]
    return {
        "bill": serialize_bill(bill),
        "customer": serialize_customer(customer, stats),
        "new_customer": is_new,
        "replayed": False,
    }


def replayed_checkout(db: Session, bill: models.Bill) -> dict:
    """Response for a checkout that was already completed (same client_txn_id)."""
    stats = customer_stats(db, [bill.customer_id])[bill.customer_id]
    return {
        "bill": serialize_bill(bill),
        "customer": serialize_customer(bill.customer, stats),
        "new_customer": False,
        "replayed": True,
    }


# --- Bill detail (POS and customer history) ---
@router.get("/api/bills/{bill_id}")
def get_bill(
    bill_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_page(["billing", "customers", "accounts"])),
):
    bill = bills_query(db).filter(models.Bill.id == bill_id).first()
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    return serialize_bill(bill)


# --- Billing history: every bill, newest first, searchable (for reprints) ---
@router.get("/api/bills")
def list_bills(
    search: str = "",
    limit: int = Query(default=50, ge=1, le=200),
    before_id: int | None = Query(default=None, ge=1),
    p: PageParams | None = Depends(page_params),
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_page(["billing", "customers", "accounts"])),
):
    query = bills_query(db).join(models.Customer, models.Bill.customer_id == models.Customer.id)
    term = search.strip()
    if term:
        number = re.fullmatch(r"(?i)gz-?0*(\d{1,9})", term)
        digits = re.sub(r"\D", "", term)
        if number:
            query = query.filter(models.Bill.id == int(number.group(1)))
        elif digits and not re.search(r"[A-Za-z]", term):
            if len(digits) > 10 and digits.startswith("91"):
                digits = digits[2:]
            conds = [models.Customer.phone.like(f"%{digits}%")]
            if len(digits) <= 9:
                conds.append(models.Bill.id == int(digits))
            query = query.filter(or_(*conds))
        else:
            query = query.filter(models.Customer.name.ilike(f"%{term}%"))
    if before_id is not None:
        query = query.filter(models.Bill.id < before_id)
    query = query.order_by(models.Bill.id.desc())
    if p is None:
        return [serialize_bill(b) for b in query.limit(limit).all()]
    rows, total, p = paginate(query, p)
    return envelope([serialize_bill(b) for b in rows], total, p)


# --- Printing: only cashiers print bills. Everyone with access can still view them (GET /api/bills...). ---
BILL_PRINT_ROLES = ("Cashier",)


def require_bill_printer(user: dict = Depends(require_any_page(["billing", "customers", "accounts"]))) -> dict:
    if user.get("role") not in BILL_PRINT_ROLES:
        raise HTTPException(status_code=403, detail="Only cashiers can print bills. You can still view the bill.")
    return user


@router.post("/api/bills/{bill_id}/print")
def authorize_print(bill_id: int, body: PrintBillIn, db: Session = Depends(get_db), user: dict = Depends(require_bill_printer)):
    """The till asks before opening the print dialog: checks the role server-side and records the print."""
    bill = db.get(models.Bill, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    db.add(models.AuditLog(user_email=user["sub"], action="PRINT_BILL",
                           details=f"{bill_number(bill.id)} {body.copy_kind} on {body.paper}"))
    db.commit()
    return {"bill_id": bill.id, "bill_number": bill_number(bill.id), "copy": body.copy_kind, "paper": body.paper}


# --- Downloadable PDF of a saved bill (read-only: never touches stock or totals). Printing, so cashiers only. ---
@router.get("/api/bills/{bill_id}/pdf")
def bill_pdf(
    bill_id: int,
    paper: str = Query(default="80mm", pattern="^(80mm|58mm|a4)$"),
    copy: str = Query(default="original", pattern="^(original|duplicate)$"),
    db: Session = Depends(get_db),
    user: dict = Depends(require_bill_printer),
):
    bill = bills_query(db).filter(models.Bill.id == bill_id).first()
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    data = serialize_bill(bill)
    pdf = render_bill_pdf(data, shop_profile(), paper=paper, duplicate=copy == "duplicate")
    filename = f"{data['bill_number']}-{paper}.pdf"
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"',
                             "Cache-Control": "no-store"})


# --- Shop details for the receipt header ---
@router.get("/api/shop-profile")
def get_shop_profile(user: dict = Depends(require_any_page(["billing", "customers", "accounts"]))):
    return shop_profile()


# --- Customer directory with purchase stats, searchable by phone or name ---
@router.get("/api/customers/directory")
def customer_directory(
    search: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    p: PageParams | None = Depends(page_params),
    db: Session = Depends(get_db),
    user: dict = Depends(require_page("customers")),
):
    last_visit = (
        db.query(models.Bill.customer_id, func.max(models.Bill.created_at).label("last"))
        .group_by(models.Bill.customer_id)
        .subquery()
    )
    query = (
        db.query(models.Customer)
        .outerjoin(last_visit, last_visit.c.customer_id == models.Customer.id)
        .filter(models.Customer.phone.isnot(None))
    )
    term = search.strip()
    if term:
        digits = re.sub(r"\D", "", term)
        if digits and not re.search(r"[A-Za-z]", term):
            # Strip a +91 / 0 prefix so "+91 98765..." matches the stored 10 digits.
            if len(digits) > 10 and digits.startswith("91"):
                digits = digits[2:]
            elif len(digits) == 11 and digits.startswith("0"):
                digits = digits[1:]
            query = query.filter(models.Customer.phone.like(f"%{digits}%"))
        else:
            query = query.filter(models.Customer.name.ilike(f"%{term}%"))
    query = query.order_by(last_visit.c.last.desc().nullslast(), models.Customer.id.desc())
    if p is None:
        customers, total = query.limit(limit).all(), None
    else:
        customers, total, p = paginate(query, p)
    stats = customer_stats(db, [c.id for c in customers])
    out = [serialize_customer(c, stats[c.id]) for c in customers]
    return out if p is None else envelope(out, total, p)


# --- Full purchase history for one customer ---
@router.get("/api/customers/{customer_id}/history")
def customer_history(
    customer_id: int,
    p: PageParams | None = Depends(page_params),
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_page(["billing", "customers", "accounts"])),
):
    customer = db.get(models.Customer, customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
    stats = customer_stats(db, [customer.id])[customer.id]
    query = bills_query(db).filter(models.Bill.customer_id == customer.id).order_by(models.Bill.created_at.desc(), models.Bill.id.desc())
    if p is None:
        return {"customer": serialize_customer(customer, stats), "bills": [serialize_bill(b) for b in query.limit(500).all()]}
    rows, total, p = paginate(query, p)
    return envelope([serialize_bill(b) for b in rows], total, p, customer=serialize_customer(customer, stats))
