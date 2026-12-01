"""HTTP routes for billing; the logic they call lives in app.services.billing."""

import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_any_page, require_page
from app.core.config import shop_profile
from app.db.session import get_db
from app.schemas import CheckoutIn, HeldBillIn, OptionalReasonIn, PrintBillIn, ReasonIn
from app.services import codes, finance, postings, settings, stock
from app.services.billing import (
    allocate_bill_discount,
    bill_number,
    bills_query,
    check_discount_approval,
    check_stock,
    customer_stats,
    discount_limit_percent,
    discount_needs_approval,
    included_gst,
    money,
    plan_payments,
    replayed_checkout,
    require_bill_printer,
    require_mobile,
    serialize_bill,
    serialize_customer,
    with_returns,
)
from app.services.notifications import notify, staff_with
from app.services.returns import is_approver
from app.services.shifts import open_shift, require_shift
from app.services.receipt_pdf import render_bill_pdf
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()


def pos_product(x: models.Product) -> dict:
    return {"id": x.id, "name": x.name, "category": x.category, "price": float(x.price),
            "gst_rate": float(x.gst_rate) if x.gst_rate is not None else None,
            "barcode": x.barcode, "stock": x.stock_quantity,  # stock None = never counted (not limited)
            "reorder_level": x.reorder_level, "stock_status": stock.stock_status(x),
            "image_url": x.image_url, "unit": x.unit}


# --- POS: what this till may do (discount limit, shift) ---
@router.get("/api/billing/settings")
def billing_settings(db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    uid = stock.user_id(db, user["sub"])
    shift = open_shift(db, uid)
    limited = user.get("role") not in ("Owner", "Store Manager")
    return {"discount_limit_percent": float(discount_limit_percent()) if limited else None,
            "payments": settings.payment_methods(db),  # Settings > Payments: what the till offers
            "shift_required": user.get("role") == "Cashier",
            "shift": {"id": shift.id, "opened_at": shift.opened_at.isoformat()} if shift else None}


# --- POS: a scanned barcode / QR code -> one product on sale ---
@router.get("/api/billing/products/scan")
def scan_product(code: str = Query(min_length=1, max_length=2000), db: Session = Depends(get_db),
                 user: dict = Depends(require_page("billing"))):
    """A scanned code -> the product on sale (codes.resolve: any registered barcode / QR code). A batch code also
    names the batch, which the bill line then sells from; an expired or empty batch is refused."""
    product, batch, _row = codes.resolve(db, code)
    if product is None:
        shown = code.strip()[:60]
        raise HTTPException(status_code=404, detail=f"No product has the code “{shown}”. Search for it by name instead.")
    if not product.is_active:
        raise HTTPException(status_code=409, detail=f"{product.name} is no longer on sale")
    out = {"product": pos_product(product), "batch": None}
    if batch is not None and batch.location_id != models.STORE_ID:
        raise HTTPException(status_code=409, detail=f"Batch {batch.batch_number} of {product.name} is in the Godown: only Store stock "
                                                    "is sold. Transfer it to the Store first.")
    if batch is not None:
        if batch.expires_on is not None and batch.expires_on < finance.today_ist():
            raise HTTPException(status_code=409, detail=f"Batch {batch.batch_number} of {product.name} expired on "
                                                        f"{batch.expires_on:%d %b %Y}: expired stock cannot be sold")
        if batch.remaining_quantity <= 0:
            raise HTTPException(status_code=409, detail=f"Batch {batch.batch_number} of {product.name} is used up")
        out["batch"] = {"id": batch.id, "batch_ref": codes.batch_ref(batch.id), "batch_number": batch.batch_number,
                        "expires_on": batch.expires_on.isoformat() if batch.expires_on else None,
                        "remaining_quantity": batch.remaining_quantity}
    return out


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
        C = models.ProductCode
        conds = [models.Product.name.ilike(like), models.Product.category.ilike(like),
                 models.Product.id.in_(db.query(C.product_id).filter(C.is_active.is_(True), func.lower(C.code) == term.lower())),  # any of its codes
                 func.lower(models.Product.barcode) == term.lower()]  # the primary barcode (also set on products saved directly)
        if term.isdigit() and len(term) <= 9:
            conds.append(models.Product.id == int(term))  # product code typed
        query = query.filter(or_(*conds))
    if category:
        query = query.filter(models.Product.category == category)
    query = query.order_by(models.Product.name, models.Product.id)
    out = pos_product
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
    uid = stock.user_id(db, user["sub"])
    shift = require_shift(db, user, uid)  # cashiers bill only during their shift

    # Price every line from the database.
    ids = {i.product_id for i in body.items}
    products = {p.id: p for p in db.query(models.Product).filter(models.Product.id.in_(ids)).all()}
    missing = sorted(ids - products.keys())
    if missing:
        raise HTTPException(status_code=400, detail=f"Unknown product id(s): {missing}")
    inactive = sorted(p.name for p in products.values() if not p.is_active)
    if inactive:
        raise HTTPException(status_code=409, detail=f"No longer on sale: {', '.join(inactive)}")
    check_stock(db, body.items)

    lines = []
    batch_ids = [i.batch_id for i in body.items]  # in line order, used when the bill lines are written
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
    payment_method, payment_rows = plan_payments(body, total)
    enabled = settings.payment_methods(db)  # Settings > Payments
    off = [r["method"] for r in payment_rows if not enabled[r["method"]]] + (["split"] if payment_method == "split" and not enabled["split"] else [])
    if off:
        raise HTTPException(status_code=422, detail=f"{', '.join(m.upper() if m == 'upi' else m.title() for m in off)} payment is turned off in Settings")
    cash_row = next((r for r in payment_rows if r["method"] == "cash"), None)
    amount_tendered = cash_row["tendered"] if cash_row else None
    payment_reference = payment_rows[0]["reference"] if len(payment_rows) == 1 else None

    # Discounts above the cashier's limit need an Owner / Store Manager at the till (checked here, not in the browser).
    approver = None
    allowed = discount_needs_approval(user.get("role"), subtotal, line_discounts + bill_discount)
    if allowed is not None:
        if body.discount_approval is None:
            raise HTTPException(status_code=403, detail=f"Discounts above {discount_limit_percent():g}% of the bill "
                                                        f"(Rs. {allowed} here) need an Owner or Store Manager to approve them.")
        approver = check_discount_approval(db, body.discount_approval, user["sub"])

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
        payment_method=payment_method,
        payment_status="paid",
        amount_tendered=amount_tendered,
        payment_reference=payment_reference,
        client_txn_id=body.client_txn_id,
        shift_id=shift.id if shift else None,
        discount_approved_by=approver.id if approver else None,
    )
    for row in payment_rows:
        bill.payments.append(models.BillPayment(**row))
    for (p, unit, qty, disc, line_total, rate), share in zip(lines, shares):
        bill.items.append(models.BillItem(
            product_id=p.id, product_name=p.name, unit_price=unit, batch_id=batch_ids.pop(0),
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
                           details=f"{bill_number(bill.id)} for {phone}: ₹{total} ({payment_method})"))
    if approver:
        db.add(models.AuditLog(user_email=approver.email, action="DISCOUNT_APPROVED",
                               details=f"{bill_number(bill.id)} by {user['sub']}: discount ₹{line_discounts + bill_discount} "
                                       f"on ₹{subtotal} (limit ₹{allowed})"))
    if body.held_bill_id is not None:  # the held bill this checkout completes
        held = db.query(models.HeldBill).filter(models.HeldBill.id == body.held_bill_id).with_for_update().first()
        if held is not None and held.status == "held" and (held.held_by == uid or is_approver(db, user, uid)):
            held.status, held.closed_at, held.closed_by, held.bill_id = "completed", models.utcnow(), uid, bill.id
    # Sold units leave the stock of counted products, in the same transaction as the bill (never blocks the sale).
    stock.sale_movements(db, bill, uid)
    postings.bill_sale(db, bill, uid)  # the sale, its GST and cost of goods sold in the ledger (same transaction)
    for prod in stock.low_stock_crossings(db, bill):  # once per product that just reached its reorder level
        left = prod.stock_quantity
        notify(db, set(staff_with(db, ("Owner", "Store Manager"), "products")) | ({uid} if uid else set()), kind="low_stock",
               title=f"Low stock: {prod.name}", body=f"{'Out of stock' if left <= 0 else f'{left} left'} "
                                                     f"(reorder level {prod.reorder_level}) after {bill_number(bill.id)}",
               link="/products", priority="high" if left <= 0 else "normal")
    db.commit()

    bill = bills_query(db).filter(models.Bill.id == bill.id).one()
    stats = customer_stats(db, [customer.id])[customer.id]
    return {
        "bill": serialize_bill(bill),
        "customer": serialize_customer(customer, stats),
        "new_customer": is_new,
        "replayed": False,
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
    return with_returns(db, [bill])[0]


# --- Billing history: every bill, newest first, searchable (for reprints) ---
@router.get("/api/bills")
def list_bills(
    search: str = "",
    limit: int = Query(default=50, ge=1, le=200),
    before_id: int | None = Query(default=None, ge=1),
    date_from: date | None = None,
    date_to: date | None = None,
    returns: str = Query(default="any", pattern="^(any|with_returns|without_returns)$"),
    payment_method: str | None = Query(default=None, pattern="^(cash|card|upi|split)$"),
    status: str | None = Query(default=None, pattern="^(paid|cancelled)$"),
    mine: bool = False,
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
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="The start date is after the end date")
    if date_from:  # shop-local (IST) dates
        query = query.filter(models.Bill.created_at >= finance.day_start(date_from))
    if date_to:
        query = query.filter(models.Bill.created_at < finance.bounds(date_to, date_to)[1])
    if payment_method == "split":
        query = query.filter(models.Bill.payment_method == "split")
    elif payment_method:  # paid fully or partly (split) by this method
        query = query.filter(models.Bill.id.in_(db.query(models.BillPayment.bill_id).filter(models.BillPayment.method == payment_method)))
    if status:
        query = query.filter(models.Bill.payment_status == status)
    if mine:
        query = query.filter(models.Bill.cashier_email == user["sub"])
    if returns != "any":  # bills with any return request that was not cancelled
        R = models.ReturnRequest
        has = (models.Bill.id.in_(db.query(R.bill_id).filter(R.status != "cancelled")))
        query = query.filter(has if returns == "with_returns" else ~has)
    query = query.order_by(models.Bill.id.desc())
    if p is None:
        return with_returns(db, query.limit(limit).all())
    rows, total, p = paginate(query, p)
    return envelope(with_returns(db, rows), total, p)


@router.post("/api/bills/{bill_id}/print")
def authorize_print(bill_id: int, body: PrintBillIn, db: Session = Depends(get_db), user: dict = Depends(require_bill_printer)):
    """The till asks before opening the print dialog: checks the role server-side and records the print."""
    bill = db.get(models.Bill, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    if bill.payment_status == "cancelled":
        raise HTTPException(status_code=409, detail="This bill was cancelled, so it cannot be printed as a receipt")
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
    if bill.payment_status == "cancelled":
        raise HTTPException(status_code=409, detail="This bill was cancelled, so it has no invoice to download")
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


# --- Held bills: carts parked at the till, kept in the database (a refresh or another tab does not lose them) ---

def _held_access(db: Session, user: dict, uid: int, h: models.HeldBill | None) -> models.HeldBill:
    """A held bill is visible to the person who held it and to the Owner / Store Manager (404 for anyone else)."""
    if h is None or (h.held_by != uid and not is_approver(db, user, uid)):
        raise HTTPException(status_code=404, detail="Held bill not found")
    return h


def _held_view(db: Session, h: models.HeldBill) -> dict:
    """The held cart with today's prices and stock: it is priced and checked again when it is completed."""
    ids = [int(i["product_id"]) for i in h.items]
    prods = {p.id: p for p in db.query(models.Product).filter(models.Product.id.in_(ids)).all()}
    lines, problems, estimate = [], [], Decimal("0")
    for i in h.items:
        p = prods.get(int(i["product_id"]))
        qty, disc = int(i["quantity"]), money(i.get("discount") or 0)
        if p is None or not p.is_active:
            problems.append(f"{p.name if p else 'A product'} is no longer on sale and was left out")
            continue
        if p.stock_quantity is not None and qty > max(p.stock_quantity, 0):
            problems.append(f"{p.name}: only {max(p.stock_quantity, 0)} in stock now (held {qty})")
        estimate += money(p.price * qty) - disc
        b = db.get(models.StockBatch, int(i["batch_id"])) if i.get("batch_id") else None
        batch = {"id": b.id, "batch_number": b.batch_number, "expires_on": b.expires_on.isoformat() if b.expires_on else None,
                 "remaining_quantity": b.remaining_quantity} if b else None
        if b is not None and (b.remaining_quantity < qty or (b.expires_on and b.expires_on < finance.today_ist())):
            problems.append(f"{p.name}: batch {b.batch_number} {'has expired' if b.expires_on and b.expires_on < finance.today_ist() else f'has only {b.remaining_quantity} left'}")
        lines.append({"product": pos_product(p), "quantity": qty, "discount": float(disc), "batch_id": i.get("batch_id"), "batch": batch})
    holder = db.query(models.User.email).filter(models.User.id == h.held_by).scalar()
    return {"id": h.id, "status": h.status, "held_by": holder, "created_at": h.created_at.isoformat(),
            "customer_phone": h.customer_phone, "customer_name": h.customer_name, "note": h.note,
            "bill_discount": float(h.bill_discount), "lines": lines, "item_count": sum(x["quantity"] for x in lines),
            "estimated_total": float(max(estimate - money(h.bill_discount), Decimal("0"))), "problems": problems,
            "bill_id": h.bill_id, "bill_number": bill_number(h.bill_id) if h.bill_id else None}


@router.post("/api/billing/held", status_code=201)
def hold_bill(body: HeldBillIn, db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    uid = stock.user_id(db, user["sub"])
    shift = require_shift(db, user, uid)
    ids = {i.product_id for i in body.items}
    found = {pid for (pid,) in db.query(models.Product.id).filter(models.Product.id.in_(ids), models.Product.is_active.is_(True)).all()}
    if ids - found:
        raise HTTPException(status_code=422, detail="Some products in this bill are not on sale")
    items = [{"product_id": i.product_id, "quantity": i.quantity, "discount": str(money(i.discount)), "batch_id": i.batch_id}
             for i in body.items]
    name = " ".join((body.customer_name or "").split()) or None
    if body.held_bill_id is not None:  # the cashier resumed a held bill and holds it again: update it, never a duplicate
        h = _held_access(db, user, uid, db.query(models.HeldBill).filter(models.HeldBill.id == body.held_bill_id).with_for_update().first())
        if h.status != "held":
            raise HTTPException(status_code=409, detail=f"This held bill was already {h.status}")
        h.items, h.bill_discount, h.customer_phone, h.customer_name, h.note = items, money(body.bill_discount), body.customer_phone, name, body.note
    else:
        h = models.HeldBill(held_by=uid, shift_id=shift.id if shift else None, customer_phone=body.customer_phone, customer_name=name,
                            items=items, bill_discount=money(body.bill_discount), note=body.note, status="held")
        db.add(h)
    db.flush()
    db.add(models.AuditLog(user_email=user["sub"], action="HOLD_BILL",
                           details=f"Held bill #{h.id}: {sum(i['quantity'] for i in items)} item(s)" + (f" for {body.customer_phone}" if body.customer_phone else "")))
    db.commit()
    return _held_view(db, h)


@router.get("/api/billing/held")
def held_bills(scope: str = Query(default="mine", pattern="^(mine|all)$"), db: Session = Depends(get_db),
               user: dict = Depends(require_page("billing"))):
    uid = stock.user_id(db, user["sub"])
    H = models.HeldBill
    q = db.query(H).filter(H.status == "held")
    if scope == "mine" or not is_approver(db, user, uid):
        q = q.filter(H.held_by == uid)
    return [_held_view(db, h) for h in q.order_by(H.created_at.desc(), H.id.desc()).limit(100).all()]


@router.get("/api/billing/held/{held_id}")
def held_bill(held_id: int, db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    uid = stock.user_id(db, user["sub"])
    return _held_view(db, _held_access(db, user, uid, db.get(models.HeldBill, held_id)))


@router.post("/api/billing/held/{held_id}/cancel")
def cancel_held_bill(held_id: int, body: OptionalReasonIn, db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    """Discard a held cart (the customer left). Nothing was sold, so no stock or money changes."""
    uid = stock.user_id(db, user["sub"])
    h = _held_access(db, user, uid, db.query(models.HeldBill).filter(models.HeldBill.id == held_id).with_for_update().first())
    if h.status != "held":
        raise HTTPException(status_code=409, detail=f"This held bill was already {h.status}")
    h.status, h.closed_at, h.closed_by, h.cancel_reason = "cancelled", models.utcnow(), uid, body.reason or None
    db.add(models.AuditLog(user_email=user["sub"], action="CANCEL_HELD_BILL", details=f"Held bill #{h.id}" + (f": {body.reason}" if body.reason else "")))
    db.commit()
    return _held_view(db, h)


# --- Cancel (void) a bill made today ---

@router.post("/api/bills/{bill_id}/cancel")
def cancel_bill(bill_id: int, body: ReasonIn, db: Session = Depends(get_db), user: dict = Depends(require_page("billing"))):
    """Void a paid bill on the day it was made, before the day's cash is verified and before any return on it.
    The money goes back to the customer and its units back on the shelf; the bill stays in the records as cancelled
    (who, when, why) and stops counting as a sale. Older bills are corrected with a return request instead.
    Cashiers cancel only their own bills from their current shift; the Owner / Store Manager any bill of today."""
    uid = stock.user_id(db, user["sub"])
    bill = db.query(models.Bill).filter(models.Bill.id == bill_id).with_for_update().first()
    if bill is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    if bill.payment_status == "cancelled":
        raise HTTPException(status_code=409, detail="This bill is already cancelled")
    if not is_approver(db, user, uid):
        shift = open_shift(db, uid)
        if bill.cashier_email != user["sub"] or shift is None or bill.shift_id != shift.id:
            raise HTTPException(status_code=403, detail="You can cancel only your own bills from your current shift. "
                                                        "Ask the Manager or Owner to cancel this bill.")
    today = finance.today_ist()
    if bill.created_at.astimezone(finance.IST).date() != today:
        raise HTTPException(status_code=409, detail="Only bills made today can be cancelled. Use a return request for older bills.")
    V = models.CashVerification
    if db.query(V.id).filter(V.business_date == today, V.is_current.is_(True)).first():
        raise HTTPException(status_code=409, detail="Today's cash has already been verified, so bills of today can no longer be "
                                                    "cancelled. Use a return request instead.")
    R = models.ReturnRequest
    if db.query(R.id).filter(R.bill_id == bill.id, R.status != "cancelled").first():
        raise HTTPException(status_code=409, detail="This bill has a return request. Cancel or finish the return first.")
    bill.payment_status, bill.cancelled_at, bill.cancelled_by, bill.cancel_reason = "cancelled", models.utcnow(), uid, body.reason
    db.flush()
    stock.cancellation_movements(db, bill, uid)  # its units go back on the shelf
    postings.bill_cancelled(db, bill, uid)       # the sale's journal entries are reversed on the cancellation date
    number = bill_number(bill.id)
    db.add(models.AuditLog(user_email=user["sub"], action="CANCEL_BILL", details=f"{number} (₹{bill.total}, {bill.payment_method}): {body.reason}"))
    managers = set(staff_with(db, ("Owner", "Store Manager"), "billing")) - {uid}
    notify(db, managers, kind="bill_cancelled", title=f"Bill {number} cancelled", link="/billing/history",
           body=f"₹{bill.total} by {user['sub']}: {body.reason}"[:500])
    db.commit()
    bill = bills_query(db).filter(models.Bill.id == bill.id).one()
    return with_returns(db, [bill])[0]
