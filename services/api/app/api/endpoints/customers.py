"""HTTP routes for customer credit; the logic they call lives in app.services.customer_credit."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import forbid_roles, require_any_page, require_page
from app.db.session import get_db
from app.schemas import CreditCustomerIn, CustomerCreate, CustomerUpdate
from app.services.audit import write_audit
from app.services.billing import bill_number, customer_stats
from app.services.customers import account_summary, apply_changes, contact, describe_changes, return_history
from app.services.customer_credit import BALANCE, PAID, B, C, _refunds, _search, bill_status
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()


@router.get("/api/customers/purchases")
def purchases(search: str = "", status: str | None = Query(default=None, pattern="^(paid|partial|unpaid|cancelled)$"),
              customer_id: int | None = None, p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
              user: dict = Depends(require_page("customers"))):
    """Every customer purchase (bill), newest first, with amount paid, balance and payment status."""
    ref = _refunds(db)
    q = (db.query(B.id, B.created_at, B.total, B.payment_method, B.payment_status, PAID.label("paid"), func.coalesce(ref.c.refunded, 0).label("refunded"),
                  C.id.label("cid"), C.name, C.phone)
         .join(C, C.id == B.customer_id).outerjoin(ref, ref.c.bill_id == B.id))
    q = _search(q, search)
    if customer_id is not None:
        q = q.filter(B.customer_id == customer_id)
    if status == "paid":
        q = q.filter(BALANCE <= 0, B.payment_status == "paid")
    elif status == "cancelled":
        q = q.filter(B.payment_status == "cancelled")
    elif status == "unpaid":
        q = q.filter(PAID <= 0, B.total > 0, B.payment_status != "cancelled")
    elif status == "partial":
        q = q.filter(PAID > 0, BALANCE > 0)
    q = q.order_by(B.created_at.desc(), B.id.desc())
    if p is None:
        rows, total = q.limit(500).all(), None
    else:
        rows, total, p = paginate(q, p)
    out = []
    for r in rows:
        amount, paid = float(r.total), float(r.paid)
        out.append({"bill_id": r.id, "bill_number": bill_number(r.id), "created_at": r.created_at.isoformat(),
                    "customer": {"id": r.cid, "name": r.name, "phone": r.phone}, "payment_method": r.payment_method,
                    "total": amount, "paid": paid, "balance": 0.0 if r.payment_status == "cancelled" else max(amount - paid, 0.0),
                    "status": bill_status(amount, paid, r.payment_status),
                    "refunded": float(r.refunded)})
    return out if p is None else envelope(out, total, p)


@router.get("/api/customers/credit")
def credit_accounts(search: str = "", p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                    user: dict = Depends(require_page("customers"))):
    """Customers who currently owe money (total balance above zero), largest balance first."""
    outstanding = func.sum(BALANCE)
    q = (db.query(C.id, C.name, C.phone, C.credit_limit, func.sum(B.total).label("purchases"), func.sum(PAID).label("paid"),
                  outstanding.label("outstanding"), func.count(case((BALANCE > 0, B.id))).label("open_bills"))
         .join(B, B.customer_id == C.id).group_by(C.id).having(outstanding > 0))
    q = _search(q, search).order_by(outstanding.desc(), C.id)
    if p is None:
        rows, total = q.limit(500).all(), None
    else:
        rows, total, p = paginate(q, p)  # counts the grouped rows (customers), not bills
    out = [{"id": r.id, "name": r.name, "phone": r.phone, "credit_limit": float(r.credit_limit or 0),
            "total_purchases": float(r.purchases), "total_paid": float(r.paid), "outstanding": float(r.outstanding),
            "outstanding_bills": r.open_bills} for r in rows]
    return out if p is None else envelope(out, total, p)



# --- Credit limits (how much a customer may owe; managed on the Credit accounts tab) ---
# --- CUSTOMERS ---
@router.get("/api/customers")
def list_customers(search: str = "", p: PageParams | None = Depends(page_params),
                   db: Session = Depends(get_db), user: dict = Depends(require_page("customers"))):
    # Credit accounts only. Walk-in shoppers created at the till have credit_limit 0
    # and are listed by /api/customers/directory instead.
    query = db.query(models.Customer).filter(models.Customer.credit_limit > 0)
    term = search.strip()
    if term:
        digits = "".join(ch for ch in term if ch.isdigit())
        conds = [models.Customer.name.ilike(f"%{term}%")]
        if digits:
            conds.append(models.Customer.phone.like(f"%{digits}%"))
        query = query.filter(or_(*conds))
    query = query.order_by(models.Customer.name, models.Customer.id)
    out = lambda c: {"id": c.id, "name": c.name, "phone": c.phone, "credit_limit": float(c.credit_limit)}
    if p is None:
        return [out(c) for c in query.limit(1000).all()]
    rows, total, p = paginate(query, p)
    return envelope([out(c) for c in rows], total, p)


CREDIT_LOCKED = "Cashiers cannot set or change a customer's credit limit. Ask the Owner, Manager or Accountant."


def _can_edit(db: Session, user: dict) -> bool:
    """Customers-page editing of contact details: anyone with the customers page (Cashiers included: they add and update
    customers at the till). Credit limits are not editable by Cashiers (_can_edit_credit); deleting stays non-Cashier."""
    uid = db.query(models.User.id).filter(models.User.email == user.get("sub")).scalar()
    return uid is not None and db.query(models.UserPage.id).filter(
        models.UserPage.user_id == uid, models.UserPage.page == "customers").first() is not None


def _profile(db: Session, c: models.Customer, user: dict) -> dict:
    stats = customer_stats(db, [c.id])[c.id]
    editable = _can_edit(db, user)
    return {"customer": {**contact(c), "credit_limit": float(c.credit_limit or 0), "credit_days": c.credit_days},
            "summary": {**stats, **account_summary(db, c.id)},
            "returns": return_history(db, c.id),
            "can": {"edit": editable, "edit_credit_limit": editable and user.get("role") != "Cashier"}}


@router.get("/api/customers/{customer_id:int}")
def customer_profile(customer_id: int, db: Session = Depends(get_db),
                     user: dict = Depends(require_any_page(["customers", "billing", "accounts"]))):
    """Full customer profile: contact details, registration date, purchase/payment totals, balance and returns.
    Bills (purchase and payment history) are paged by GET /api/customers/{id}/history."""
    c = db.get(models.Customer, customer_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return _profile(db, c, user)


@router.post("/api/customers")
def create_customer(body: CustomerCreate, db: Session = Depends(get_db), user: dict = Depends(require_page("customers"))):
    data = body.model_dump()
    if user.get("role") == "Cashier" and (data.get("credit_limit") or data.get("credit_days", 30) != 30):
        raise HTTPException(status_code=403, detail=CREDIT_LOCKED)
    c = models.Customer(credit_limit=data.pop("credit_limit"), credit_days=data.pop("credit_days", 30))
    apply_changes(db, c, data, creating=True)
    db.add(c)
    try:
        db.flush()
    except IntegrityError:  # the same mobile number was added at the same moment (unique index)
        db.rollback()
        raise HTTPException(status_code=409, detail="A customer with this mobile number already exists")
    write_audit(db, user["sub"], "CREATE_CUSTOMER", f"#{c.id} {c.name}")
    db.commit()
    db.refresh(c)
    return {"id": c.id, "message": "Customer created", **_profile(db, c, user)}


@router.patch("/api/customers/{customer_id:int}")
def edit_customer(customer_id: int, body: CustomerUpdate, db: Session = Depends(get_db),
                  user: dict = Depends(require_page("customers"))):
    """Change only the fields sent. Optional details sent empty are removed; name and mobile cannot be removed.
    Cashiers may change contact details, not the credit limit."""
    c = db.query(models.Customer).filter(models.Customer.id == customer_id).with_for_update().first()
    if c is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("credit_limit", 0) is None:
        changes.pop("credit_limit")
    if changes.get("credit_days", 0) is None:
        changes.pop("credit_days")
    if "credit_limit" in changes and user.get("role") == "Cashier":
        if changes["credit_limit"] != (c.credit_limit or 0):
            raise HTTPException(status_code=403, detail=CREDIT_LOCKED)
        changes.pop("credit_limit")
    if "credit_days" in changes and user.get("role") == "Cashier":
        if changes["credit_days"] != c.credit_days:
            raise HTTPException(status_code=403, detail=CREDIT_LOCKED)
        changes.pop("credit_days")
    changed = apply_changes(db, c, changes)
    if changed:
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="A customer with this mobile number already exists")
        write_audit(db, user["sub"], "UPDATE_CUSTOMER", f"#{c.id} {c.name}: {describe_changes(changed)}")
        db.commit()
        db.refresh(c)
    return {"changed": changed, **_profile(db, c, user)}


@router.put("/api/customers/{customer_id}")
def update_customer(customer_id: int, body: CreditCustomerIn, db: Session = Depends(get_db),
                    user: dict = Depends(require_page("customers")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Older credit-limit edit (name, credit limit, phone). Contact details are left as they are; use PATCH."""
    c = db.get(models.Customer, customer_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    phone = body.phone
    if phone and db.query(models.Customer).filter(models.Customer.phone == phone, models.Customer.id != c.id).first():
        raise HTTPException(status_code=409, detail="Another customer already has this phone number")
    if phone is None and c.phone and db.query(models.Bill).filter(models.Bill.customer_id == c.id).first():
        raise HTTPException(status_code=409, detail="This customer has bills, so their phone number cannot be removed")
    c.name, c.credit_limit, c.phone = body.name, body.credit_limit, phone
    write_audit(db, user["sub"], "UPDATE_CUSTOMER", f"#{c.id} {c.name}")
    db.commit()
    return {"id": c.id, "name": c.name, "phone": c.phone, "credit_limit": float(c.credit_limit)}


@router.delete("/api/customers/{customer_id}")
def delete_customer(customer_id: int, db: Session = Depends(get_db),
                    user: dict = Depends(require_page("customers")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    c = db.get(models.Customer, customer_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    bills = db.query(models.Bill).filter(models.Bill.customer_id == c.id).count()
    invoices = db.query(models.Invoice).filter(models.Invoice.customer_id == c.id).count()
    if bills or invoices:
        raise HTTPException(status_code=409, detail=f"{c.name} has {bills} bill(s) and {invoices} invoice(s); "
                                                    "customers with history cannot be deleted")
    db.delete(c)
    write_audit(db, user["sub"], "DELETE_CUSTOMER", f"#{customer_id} {c.name}")
    db.commit()
    return {"message": "Customer deleted"}
