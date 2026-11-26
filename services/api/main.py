from fastapi import FastAPI, Depends, HTTPException, Response, Request, Query
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
import logging
from sqlalchemy.orm import Session
from database import get_db
import models
import bcrypt
from jose import jwt
from datetime import datetime, timedelta, timezone

from schemas import ProductCreate, CustomerCreate, ComplaintCreate, ComplaintStatusUpdate
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import or_
from shop import IST
from dotenv import load_dotenv
from auth_guard import require_role, require_page, forbid_roles, get_current_user
from sqlalchemy import func
from billing import router as billing_router
from accounts import router as accounts_router
from alerts import router as alerts_router
from returns import router as returns_router
from notifications import router as notifications_router
from ai import router as ai_router, ai_configured
from ai_inventory import router as ai_inventory_router
from ai_finance import router as ai_finance_router
from ai_assistant import router as ai_assistant_router
from stock import router as stock_router, stock_status
from inventory_insights import router as inventory_insights_router
from pages import ALL_PAGES, DEFAULT_PAGES
from pagination import PageParams, page_params, paginate, envelope

load_dotenv()

# The schema is managed by Alembic: run `alembic upgrade head` (see README).

app = FastAPI()


class CloseConnections:
    """Answer every HTTP request with `Connection: close`.

    The web app reaches this API through the Next.js /api proxy. In development (`next dev`) that proxy keeps idle
    connections open and reuses them, while uvicorn closes idle connections after 5 seconds (unless started with
    --timeout-keep-alive 75). When both happen at once the proxy's request lands on a closed socket and the user gets a
    500 that the API never produced. Not reusing connections removes that race however the server is started; on the
    local network a new connection per request costs well under a millisecond. Pure ASGI, so streamed (SSE) answers
    are passed through untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_closing(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"connection"]
                message = {**message, "headers": [*headers, (b"connection", b"close")]}
            await send(message)

        await self.app(scope, receive, send_closing)


app.add_middleware(CloseConnections)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(billing_router)
app.include_router(accounts_router)
app.include_router(alerts_router)
app.include_router(returns_router)
app.include_router(notifications_router)
app.include_router(ai_router)
app.include_router(ai_inventory_router)
app.include_router(ai_finance_router)
app.include_router(ai_assistant_router)
app.include_router(stock_router)
app.include_router(inventory_insights_router)

logger = logging.getLogger("grozia.api")


@app.exception_handler(OperationalError)
async def database_unavailable(request: Request, exc: OperationalError):
    # Connection refused, server restarting, network drop, etc. Report it as a
    # temporary outage instead of a generic 500 so clients can show a real message.
    logger.error("Database error on %s %s: %s", request.method, request.url.path, exc.orig)
    return JSONResponse(status_code=503, content={"detail": "Database is unavailable. Please try again shortly."})

from auth_guard import SECRET_KEY
ALGORITHM = "HS256"

class LoginRequest(BaseModel):
    email: str
    password: str

class PageAssignment(BaseModel):
    pages: list[str]

def write_audit(db: Session, user_email: str, action: str, details: str = ""):
    db.add(models.AuditLog(user_email=user_email, action=action, details=details))

@app.get("/api/health")
def health_check():
    return {"status": "healthy", "agent_enabled": ai_configured()}

@app.get("/api/seed")
def seed_users(db: Session = Depends(get_db), user: dict = Depends(require_role(["Owner", "Store Manager"]))):
    if db.query(models.User).count() > 0:
        return {"message": "Users already exist!"}
    hashed_pw = bcrypt.hashpw("password123".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    owner = models.User(email="owner@grozia.com", hashed_password=hashed_pw, role="Owner")
    manager = models.User(email="manager@grozia.com", hashed_password=hashed_pw, role="Store Manager")
    accountant = models.User(email="accountant@grozia.com", hashed_password=hashed_pw, role="Accountant")
    cashier = models.User(email="cashier@grozia.com", hashed_password=hashed_pw, role="Cashier")
    db.add_all([owner, manager, accountant, cashier])
    db.flush()
    for u in (owner, manager, accountant, cashier):
        for p in DEFAULT_PAGES[u.email]:
            db.add(models.UserPage(user_id=u.id, page=p))
    write_audit(db, "system", "SEED", "Created 3 demo users")
    db.commit()
    return {"message": "Seeded Owner, Store Manager, Accountant, and Cashier successfully!"}

@app.post("/api/login")
def login(response: Response, body: LoginRequest | None = None,
          email: str | None = None, password: str | None = None,
          db: Session = Depends(get_db)):
    # Credentials come in the JSON body. Query parameters are still accepted for
    # older clients, but they leak passwords into URLs and logs, so avoid them.
    if body is not None:
        email, password = body.email, body.password
    email = (email or "").strip()
    if not email or not password:
        raise HTTPException(status_code=422, detail="Email and password are required")

    user = db.query(models.User).filter(func.lower(models.User.email) == email.lower()).first()
    try:
        valid = user is not None and bcrypt.checkpw(password.encode("utf-8"), user.hashed_password.encode("utf-8"))
    except ValueError:
        # Malformed hash stored for this user: treat as a failed login, but log it.
        logger.error("Unreadable password hash for user %s", user.email if user else email)
        valid = False
    if not valid:
        # Same message for unknown email and wrong password, so accounts can't be probed.
        raise HTTPException(status_code=401, detail="Invalid email or password")

    expire = datetime.now(timezone.utc) + timedelta(hours=1)
    token = jwt.encode({"sub": user.email, "role": user.role, "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)

    write_audit(db, user.email, "LOGIN", f"Role: {user.role}")
    db.commit()

    response.set_cookie(key="access_token", value=token, httponly=True, samesite="lax", secure=False, path="/")
    response.set_cookie(key="user_role", value=user.role, httponly=False, samesite="lax", secure=False, path="/")
    return {"message": f"Welcome {user.role}!", "role": user.role}

@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("user_role", path="/")
    return {"message": "Logged out"}

# --- PRODUCTS ---
# Editable through the product form. Stock is not: it changes only through the stock ledger (stock.py).
PRODUCT_FIELDS = ("name", "category", "price", "reorder_level", "gst_rate", "cost_price", "lead_time_days")

def serialize_product(p: models.Product) -> dict:
    return {"id": p.id, "name": p.name, "category": p.category, "price": float(p.price),
            "gst_rate": float(p.gst_rate) if p.gst_rate is not None else None,
            "reorder_level": p.reorder_level, "is_active": p.is_active,
            "cost_price": float(p.cost_price) if p.cost_price is not None else None,
            "stock_quantity": p.stock_quantity, "lead_time_days": p.lead_time_days, "stock_status": stock_status(p)}


def get_product_or_404(db: Session, product_id: int) -> models.Product:
    p = db.get(models.Product, product_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return p


@app.get("/api/products")
def list_products(
    search: str = "",
    include_inactive: bool = False,
    limit: int = Query(default=500, ge=1, le=2000),
    p: PageParams | None = Depends(page_params),
    db: Session = Depends(get_db),
    user: dict = Depends(require_page("products")),
):
    query = db.query(models.Product)
    if not include_inactive:
        query = query.filter(models.Product.is_active.is_(True))
    term = search.strip()
    if term:
        conds = [models.Product.name.ilike(f"%{term}%"), models.Product.category.ilike(f"%{term}%")]
        if term.lstrip("#").isdigit():
            conds.append(models.Product.id == int(term.lstrip("#")))
        query = query.filter(or_(*conds))
    query = query.order_by(models.Product.id.desc())
    if p is None:
        return [serialize_product(x) for x in query.limit(limit).all()]
    rows, total, p = paginate(query, p)
    on_sale = db.query(func.count(models.Product.id)).filter(models.Product.is_active.is_(True)).scalar()
    return envelope([serialize_product(x) for x in rows], total, p, active_count=on_sale)

@app.post("/api/products")
def create_product(product: ProductCreate, db: Session = Depends(get_db), user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    p = models.Product(name=product.name, category=product.category, price=product.price,
                       reorder_level=product.reorder_level, gst_rate=product.gst_rate,
                       cost_price=product.cost_price, lead_time_days=product.lead_time_days)
    db.add(p)
    write_audit(db, user["sub"], "CREATE_PRODUCT", f"Product: {product.name}")
    db.commit()
    db.refresh(p)
    return {"id": p.id, "message": "Product created"}

@app.put("/api/products/{product_id}")
def update_product(product_id: int, body: ProductCreate, db: Session = Depends(get_db),
                   user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    p = get_product_or_404(db, product_id)
    changes = [f"{field}: {getattr(p, field)!s} -> {getattr(body, field)!s}"
               for field in PRODUCT_FIELDS
               if str(getattr(p, field)) != str(getattr(body, field))]
    for field in PRODUCT_FIELDS:
        setattr(p, field, getattr(body, field))
    write_audit(db, user["sub"], "UPDATE_PRODUCT", f"#{p.id} " + ("; ".join(changes) or "no changes"))
    db.commit()
    db.refresh(p)
    return serialize_product(p)


@app.delete("/api/products/{product_id}")
def deactivate_product(product_id: int, db: Session = Depends(get_db),
                       user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Soft delete: the product disappears from listings and billing; past bills keep it."""
    p = get_product_or_404(db, product_id)
    if p.is_active:
        p.is_active = False
        write_audit(db, user["sub"], "DEACTIVATE_PRODUCT", f"#{p.id} {p.name}")
        db.commit()
    return {"id": p.id, "message": "Product removed from sale"}


@app.post("/api/products/{product_id}/restore")
def restore_product(product_id: int, db: Session = Depends(get_db),
                    user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    p = get_product_or_404(db, product_id)
    if not p.is_active:
        p.is_active = True
        write_audit(db, user["sub"], "RESTORE_PRODUCT", f"#{p.id} {p.name}")
        db.commit()
    return serialize_product(p)

# --- CUSTOMERS ---
@app.get("/api/customers")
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

@app.post("/api/customers")
def create_customer(customer: CustomerCreate, db: Session = Depends(get_db), user: dict = Depends(require_page("customers")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    phone = customer.phone
    if phone and db.query(models.Customer).filter(models.Customer.phone == phone).first():
        raise HTTPException(status_code=409, detail="A customer with this phone number already exists")
    c = models.Customer(name=customer.name, credit_limit=customer.credit_limit, phone=phone)
    db.add(c)
    write_audit(db, user["sub"], "CREATE_CUSTOMER", f"Customer: {customer.name}")
    db.commit()
    db.refresh(c)
    return {"id": c.id, "message": "Customer created"}

@app.put("/api/customers/{customer_id}")
def update_customer(customer_id: int, body: CustomerCreate, db: Session = Depends(get_db),
                    user: dict = Depends(require_page("customers")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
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


@app.delete("/api/customers/{customer_id}")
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

# --- COMPLAINTS ---
# Same wording as the Complaints page, so searching "out of stock" finds availability complaints.
COMPLAINT_CATEGORY_LABELS = {"availability": "Out of stock", "quality": "Quality", "price": "Price",
                             "service": "Service", "other": "Other"}


def serialize_complaint(c: models.Complaint) -> dict:
    return {"id": c.id, "customer": c.customer_name, "issue": c.description,
            "category": c.category, "status": c.status,
            "created_at": c.created_at.replace(tzinfo=timezone.utc).isoformat() if c.created_at else None}


@app.get("/api/complaints")
def list_complaints(status: str | None = Query(default=None, pattern="^(open|replied|resolved)$"), search: str = "",
                    p: PageParams | None = Depends(page_params),
                    db: Session = Depends(get_db), user: dict = Depends(require_page("complaints"))):
    C = models.Complaint
    query = db.query(C)
    # Counts per status for the header and filter chips: every complaint, whatever the search.
    counts = dict(db.query(C.status, func.count(C.id)).group_by(C.status).all())
    term = search.strip()
    if term:
        labels = [k for k, label in COMPLAINT_CATEGORY_LABELS.items() if term.lower() in label.lower()]
        conds = [C.customer_name.ilike(f"%{term}%"), C.description.ilike(f"%{term}%"), C.category.ilike(f"%{term}%")]
        if labels:
            conds.append(C.category.in_(labels))
        if term.lstrip("#").isdigit():
            conds.append(C.id == int(term.lstrip("#")))
        query = query.filter(or_(*conds))
    if p is None:  # full list (dashboard counters)
        if status:
            query = query.filter(C.status == status)
        return [serialize_complaint(c) for c in query.order_by(C.id.desc()).all()]
    if status:
        query = query.filter(C.status == status)
    rows, total, p = paginate(query.order_by(C.id.desc()), p)
    return envelope([serialize_complaint(c) for c in rows], total, p,
                    counts={"all": sum(counts.values()), **{k: counts.get(k, 0) for k in ("open", "replied", "resolved")}})

@app.post("/api/complaints")
def create_complaint(complaint: ComplaintCreate, db: Session = Depends(get_db), user: dict = Depends(require_page("complaints"))):
    n = models.Complaint(customer_name=complaint.customer_name, description=complaint.description,
                         category=complaint.category, product_id=None, status="open")
    db.add(n)
    write_audit(db, user["sub"], "CREATE_COMPLAINT", f"Complaint: {complaint.description}")
    db.commit()
    db.refresh(n)
    return {"id": n.id, "message": "Complaint logged"}


@app.patch("/api/complaints/{complaint_id}")
def update_complaint_status(complaint_id: int, body: ComplaintStatusUpdate, db: Session = Depends(get_db),
                            user: dict = Depends(require_page("complaints")),
                            _ro: dict = Depends(forbid_roles(["Cashier"]))):
    c = db.get(models.Complaint, complaint_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if c.status != body.status:
        write_audit(db, user["sub"], "UPDATE_COMPLAINT", f"#{c.id}: {c.status} -> {body.status}")
        c.status = body.status
        db.commit()
    return {"id": c.id, "status": c.status}


@app.delete("/api/complaints/{complaint_id}")
def delete_complaint(complaint_id: int, db: Session = Depends(get_db),
                     user: dict = Depends(require_role(["Owner"]))):
    c = db.get(models.Complaint, complaint_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    db.delete(c)
    write_audit(db, user["sub"], "DELETE_COMPLAINT", f"#{complaint_id}: {c.description[:80]}")
    db.commit()
    return {"message": "Complaint deleted"}

# --- ME ---
@app.get("/api/me")
def get_me(payload: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    # Same token check as every other endpoint. An expired session is a routine 401 (the app goes back to
    # the login page), not an error worth logging - uvicorn's access log already records the 401.
    user = db.query(models.User).filter(models.User.email == payload.get("sub")).first()
    if not user:
        raise HTTPException(status_code=401, detail="User no longer exists")
    pages = [p.page for p in db.query(models.UserPage).filter(models.UserPage.user_id == user.id).all()]
    return {"id": user.id, "email": user.email, "role": user.role, "pages": pages}

# --- PAGE ASSIGNMENT (Owner only) ---
@app.get("/api/users")
def list_users(p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
               user: dict = Depends(require_role(["Owner"]))):
    query = db.query(models.User).order_by(models.User.id)
    if p is None:
        rows, total = query.all(), None
    else:
        rows, total, p = paginate(query, p)
    pages_by_user: dict[int, list[str]] = {u.id: [] for u in rows}
    for uid, page in db.query(models.UserPage.user_id, models.UserPage.page).filter(models.UserPage.user_id.in_(list(pages_by_user))).all():
        pages_by_user[uid].append(page)
    out = [{"id": u.id, "email": u.email, "role": u.role, "pages": sorted(pages_by_user[u.id])} for u in rows]
    return out if p is None else envelope(out, total, p)

@app.put("/api/users/{user_id}/pages")
def set_user_pages(user_id: int, body: PageAssignment, db: Session = Depends(get_db),
                   user: dict = Depends(require_role(["Owner"]))):
    target = db.get(models.User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    invalid = [p for p in body.pages if p not in ALL_PAGES]
    if invalid:
        raise HTTPException(status_code=400, detail=f"Unknown pages: {invalid}")
    pages = sorted(set(body.pages))
    if target.email == user["sub"] and "settings" not in pages:
        raise HTTPException(status_code=400, detail="You cannot remove Settings from your own account")
    db.query(models.UserPage).filter(models.UserPage.user_id == user_id).delete()
    for p in pages:
        db.add(models.UserPage(user_id=user_id, page=p))
    write_audit(db, user["sub"], "ASSIGN_PAGES", f"{target.email}: {pages}")
    db.commit()
    return {"user_id": user_id, "pages": pages}

@app.get("/api/pages")
def list_pages(user: dict = Depends(require_role(["Owner"]))):
    return ALL_PAGES


@app.get("/api/dashboard/stats")
def get_dashboard_stats(db: Session = Depends(get_db), user: dict = Depends(require_role(["Owner", "Store Manager"]))):
    return {
        "total_products": db.query(models.Product).count(),
        "total_customers": db.query(models.Customer).count(),
        "open_complaints": db.query(models.Complaint).filter(models.Complaint.status == "open").count(),
        "total_sales": float(db.query(func.coalesce(func.sum(models.Bill.total), 0)).scalar()),
        **sales_windows(db),
        # Products on sale whose counted stock is at or below their reorder level (out of stock included).
        # Products whose stock was never counted are not included: their stock is unknown.
        "low_stock": db.query(models.Product).filter(models.Product.is_active.is_(True), models.Product.stock_quantity.isnot(None),
                                                     models.Product.stock_quantity <= func.coalesce(models.Product.reorder_level, 0)).count(),
    }


def sales_windows(db: Session) -> dict:
    """Sales for today and the last 7 days vs the 7 days before (shop time, IST)."""
    today = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today - timedelta(days=6)
    prev_start = week_start - timedelta(days=7)

    def window(start, end):
        total, count = (db.query(func.coalesce(func.sum(models.Bill.total), 0), func.count(models.Bill.id))
                        .filter(models.Bill.created_at >= start, models.Bill.created_at < end).one())
        return float(total), count

    tomorrow = today + timedelta(days=1)
    sales_today, bills_today = window(today, tomorrow)
    this_week, bills_week = window(week_start, tomorrow)
    prev_week, bills_prev = window(prev_start, week_start)
    return {
        "sales_today": sales_today, "bills_today": bills_today,
        "sales_last_7_days": this_week, "bills_last_7_days": bills_week,
        "sales_previous_7_days": prev_week, "bills_previous_7_days": bills_prev,
    }


