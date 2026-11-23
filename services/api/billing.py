"""Point-of-sale billing and customer purchase history.

Customers are identified by their mobile number (unique). Every checkout
creates a Bill linked to exactly one customer; prices are taken from the
products table on the server, never from the client.
"""
import re
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, selectinload

import models
from auth_guard import require_page, require_any_page
from database import get_db
from schemas import CheckoutIn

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


def bill_number(bill_id: int) -> str:
    return f"GZ-{bill_id:06d}"


def serialize_bill(b: models.Bill) -> dict:
    return {
        "id": b.id,
        "bill_number": bill_number(b.id),
        "created_at": b.created_at.isoformat(),
        "cashier": b.cashier_email,
        "payment_method": b.payment_method,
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
            }
            for i in b.items
        ],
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
    db: Session = Depends(get_db),
    user: dict = Depends(require_page("billing")),
):
    query = db.query(models.Product)
    term = q.strip()
    if term:
        like = f"%{term}%"
        conds = [models.Product.name.ilike(like), models.Product.category.ilike(like)]
        if term.isdigit():
            conds.append(models.Product.id == int(term))  # product code typed / scanned
        query = query.filter(or_(*conds))
    products = query.order_by(models.Product.name).limit(50).all()
    return [{"id": p.id, "name": p.name, "category": p.category, "price": float(p.price)} for p in products]


# --- POS: look up a customer by phone while billing ---
@router.get("/api/billing/customers/lookup")
def lookup_customer(
    phone: str,
    db: Session = Depends(get_db),
    user: dict = Depends(require_page("billing")),
):
    normalized = normalize_phone(phone)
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
    phone = normalize_phone(body.customer_phone)
    name = " ".join(body.customer_name.split())
    if not name:
        raise HTTPException(status_code=422, detail="Customer name is required")

    # Price every line from the database.
    ids = {i.product_id for i in body.items}
    products = {p.id: p for p in db.query(models.Product).filter(models.Product.id.in_(ids)).all()}
    missing = sorted(ids - products.keys())
    if missing:
        raise HTTPException(status_code=400, detail=f"Unknown product id(s): {missing}")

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
        lines.append((p, unit, item.quantity, disc, gross - disc))

    bill_discount = money(body.bill_discount)
    if bill_discount > subtotal - line_discounts:
        raise HTTPException(status_code=422, detail="Bill discount is more than the bill amount")
    total = subtotal - line_discounts - bill_discount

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
    )
    for p, unit, qty, disc, line_total in lines:
        bill.items.append(models.BillItem(
            product_id=p.id, product_name=p.name, unit_price=unit,
            quantity=qty, discount=disc, line_total=line_total,
        ))
    db.add(bill)
    db.flush()
    db.add(models.AuditLog(user_email=user["sub"], action="CREATE_BILL",
                           details=f"{bill_number(bill.id)} for {phone}: ₹{total}"))
    db.commit()

    bill = bills_query(db).filter(models.Bill.id == bill.id).one()
    stats = customer_stats(db, [customer.id])[customer.id]
    return {
        "bill": serialize_bill(bill),
        "customer": serialize_customer(customer, stats),
        "new_customer": is_new,
    }


# --- Bill detail (POS and customer history) ---
@router.get("/api/bills/{bill_id}")
def get_bill(
    bill_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_page(["billing", "customers"])),
):
    bill = bills_query(db).filter(models.Bill.id == bill_id).first()
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    return serialize_bill(bill)


# --- Customer directory with purchase stats, searchable by phone or name ---
@router.get("/api/customers/directory")
def customer_directory(
    search: str = "",
    limit: int = Query(default=100, ge=1, le=500),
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
    customers = (
        query.order_by(last_visit.c.last.desc().nullslast(), models.Customer.id.desc())
        .limit(limit)
        .all()
    )
    stats = customer_stats(db, [c.id for c in customers])
    return [serialize_customer(c, stats[c.id]) for c in customers]


# --- Full purchase history for one customer ---
@router.get("/api/customers/{customer_id}/history")
def customer_history(
    customer_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_page(["billing", "customers"])),
):
    customer = db.get(models.Customer, customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
    stats = customer_stats(db, [customer.id])[customer.id]
    bills = (
        bills_query(db)
        .filter(models.Bill.customer_id == customer.id)
        .order_by(models.Bill.created_at.desc())
        .limit(500)
        .all()
    )
    return {"customer": serialize_customer(customer, stats), "bills": [serialize_bill(b) for b in bills]}
