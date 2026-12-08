"""Vendors, purchase invoices, supplier payments and internal damage (logic: app.services.vendors).

  GET   /api/vendors                          vendors with their payable summary           (Owner, Store Manager, Accountant)
  POST  /api/vendors                          add a vendor (opening balance: Owner only)   (Owner, Accountant)
  GET   /api/vendors/{id}                     profile
  PUT   /api/vendors/{id}                     edit details (audited)                       (Owner, Accountant)
  GET   /api/vendors/{id}/invoices[?search=&status=&date_from=&date_to=] | invoices/{iid} | payments | ledger | products
  GET   /api/vendors/{id}/received-batches    deliveries with units still to invoice (partial invoicing)
  POST  /api/vendors/{id}/invoices            record a purchase invoice                    (Owner, Accountant)
  POST  /api/purchase-invoices/{iid}/cancel   cancel an unpaid invoice (ledger reversed)   (Owner, Accountant)
  POST  /api/vendors/{id}/payments            record a payment, allocated to invoices      (Owner, Accountant)
  POST  /api/supplier-payments/{pid}/void     void a payment (ledger reversed, kept)       (Owner, Accountant)
  GET   /api/damage[?status=&recovery=&vendor_id=&missing_cost=]  damage reports + shared totals  (Owner, Store Manager, Accountant)
  GET   /api/damage/product/{pid}             the product's costs, selling price, stock and batches for the form
  POST  /api/damage | /api/damage/batch       report one / several damaged products (once per client_request_id)  (Owner, Store Manager)
  GET   /api/damage/{id}                      one report with its recoveries
  POST  /api/damage/{id}/approve | reject     Owner only: stock removed once and written off on approval
  POST  /api/damage/{id}/recoveries           vendor replacement received (Owner, Store Manager) / compensation (Owner, Accountant)
Cashiers get 403 everywhere. Payables follow the documents; nobody edits a balance."""
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_role
from app.db.session import get_db
from app.schemas.common import check_mobile
from app.schemas.product import check_image_url
from app.services import damage
from app.services import vendors as svc
from app.services.audit import record
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()
VIEW = require_role(["Owner", "Store Manager", "Accountant"])
FIN = require_role(["Owner", "Accountant"])
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class VendorIn(_In):
    company_name: str = Field(min_length=2, max_length=120)
    logo_url: Optional[str] = None
    registration_number: Optional[str] = Field(default=None, max_length=40)
    gstin: Optional[str] = Field(default=None, max_length=15)
    phone: Optional[str] = None
    email: Optional[str] = Field(default=None, max_length=120)
    address: Optional[str] = Field(default=None, max_length=300)
    salesperson_name: Optional[str] = Field(default=None, max_length=80)
    salesperson_phone: Optional[str] = None
    salesperson_email: Optional[str] = Field(default=None, max_length=120)
    alternative_contact: Optional[str] = Field(default=None, max_length=120)
    bank_account_name: Optional[str] = Field(default=None, max_length=80)
    bank_account_number: Optional[str] = Field(default=None, max_length=30)
    bank_ifsc: Optional[str] = Field(default=None, max_length=20)
    bank_name: Optional[str] = Field(default=None, max_length=80)
    upi_id: Optional[str] = Field(default=None, max_length=60)
    categories: list[str] = Field(default_factory=list, max_length=20)
    payment_terms_days: Optional[int] = Field(default=None, ge=0, le=365)
    credit_limit: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    is_active: bool = True
    notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("*", mode="before")
    @classmethod
    def _blank(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    # Typed values are tidied first (capitals, spaces, +91), then checked; every message names its field.
    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v):
        if v is None:
            return v
        v = re.sub(r"\s+", "", v).upper()
        if not GSTIN_RE.fullmatch(v):
            raise ValueError("GSTIN: 15 characters, like 33ABCDE1234F1Z5")
        return v

    @field_validator("phone")
    @classmethod
    def _company_phone(cls, v):
        """A company's phone may be an office landline (with its STD code, e.g. 044 2345 6789) or a mobile.
        Stored as digits: a mobile as 10 digits, a landline as 0 + STD code + number (11 digits)."""
        if v is None:
            return v
        digits = re.sub(r"[\s\-().]", "", v)
        if digits.startswith("+91"):
            digits = digits[3:]
        elif len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        if re.fullmatch(r"[6-9][0-9]{9}", digits):
            return digits                                   # mobile
        if re.fullmatch(r"0[1-9][0-9]{9}", digits):
            return digits                                   # landline with its 0 + STD code
        if re.fullmatch(r"[1-5][0-9]{9}", digits):
            return "0" + digits                             # landline typed without the leading 0
        raise ValueError("Company phone: a mobile (10 digits) or a landline with its STD code, like 044 2345 6789")

    @field_validator("salesperson_phone")
    @classmethod
    def _salesperson_phone(cls, v):
        if v is None:
            return v
        digits = re.sub(r"[\s\-()]", "", v)
        digits = digits[3:] if digits.startswith("+91") else digits[2:] if len(digits) == 12 and digits.startswith("91") else digits[1:] if len(digits) == 11 and digits.startswith("0") else digits
        try:
            return check_mobile(digits)
        except ValueError:
            raise ValueError("Salesperson phone: a 10-digit mobile number starting with 6-9")

    @field_validator("bank_account_number")
    @classmethod
    def _account(cls, v):
        if v is None:
            return v
        v = re.sub(r"[\s\-]", "", v)
        if not re.fullmatch(r"[0-9]{6,20}", v):
            raise ValueError("Account number: 6 to 20 digits")
        return v

    @field_validator("bank_ifsc")
    @classmethod
    def _ifsc(cls, v):
        if v is None:
            return v
        v = re.sub(r"\s+", "", v).upper()
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", v):
            raise ValueError("IFSC: 11 characters, like HDFC0001234")
        return v

    @field_validator("credit_limit", mode="before")
    @classmethod
    def _amount(cls, v):
        return v.replace(",", "").replace("₹", "").strip() if isinstance(v, str) else v

    @field_validator("upi_id")
    @classmethod
    def _upi(cls, v):
        if v is not None and not re.fullmatch(r"[\w.\-]{2,40}@[A-Za-z]{2,30}", v):
            raise ValueError("UPI ID: like shopname@okhdfcbank")
        return v

    @field_validator("email", "salesperson_email")
    @classmethod
    def _email(cls, v, info):
        if v is not None and not EMAIL_RE.fullmatch(v):
            raise ValueError(f"{'Company email' if info.field_name == 'email' else 'Salesperson email'}: enter a valid address")
        return v

    @field_validator("logo_url")
    @classmethod
    def _logo(cls, v):
        if v is None:
            return v
        if not re.match(r"(?i)^[a-z][a-z0-9+.\-]*://", v):   # "www.shop.com/logo.png": a web address typed without https://
            v = "https://" + v
        try:
            return check_image_url(v)
        except ValueError as e:
            raise ValueError(f"Logo URL: {e}")

    @field_validator("categories")
    @classmethod
    def _cats(cls, v):
        return sorted({" ".join(c.split())[:40] for c in v if c and c.strip()})


class VendorCreateIn(VendorIn):
    opening_balance: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)


class InvoiceLineIn(_In):
    batch_id: int
    quantity: int = Field(ge=1, le=1_000_000)
    unit_cost: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    gst_rate: Optional[Decimal] = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)


class InvoicePaymentIn(_In):
    """Paid with the invoice: in full for a cash purchase, optionally part for a credit purchase."""
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    method: Literal["cash", "bank", "upi", "card", "cheque"]
    reference: Optional[str] = Field(default=None, max_length=60)
    payment_date: Optional[date] = None


class InvoiceIn(_In):
    invoice_number: str = Field(max_length=40)
    invoice_date: date
    due_date: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=500)
    lines: list[InvoiceLineIn] = Field(min_length=1, max_length=200)
    client_request_id: Optional[uuid.UUID] = None
    purchase_type: Literal["cash", "credit"] = "credit"
    payment: Optional[InvoicePaymentIn] = None

    @field_validator("invoice_number")
    @classmethod
    def _number(cls, v):
        if not v or not v.strip():
            raise ValueError("Invoice number: enter the number printed on the vendor's invoice")
        return v.strip()


class AllocationIn(_In):
    invoice_id: Optional[int] = None   # None = the opening balance
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class PaymentIn(_In):
    payment_date: date
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: Literal["cash", "bank", "upi", "card", "cheque"]
    reference: Optional[str] = Field(default=None, max_length=60)
    notes: Optional[str] = Field(default=None, max_length=300)
    allocations: list[AllocationIn] = Field(min_length=1, max_length=100)
    client_request_id: Optional[uuid.UUID] = None


REASONS = Literal["accidental_breakage", "spoiled", "storage_damage", "handling_damage", "leakage", "expired", "other"]


class DamageLineIn(_In):
    """One damaged product. Quantities are whole units (GROZIA stock is kept in whole units of the product's unit)."""
    product_id: int
    batch_id: Optional[int] = None
    location: Literal["store", "godown"] = "store"
    quantity: int = Field(ge=1, le=1_000_000)
    reason: REASONS
    description: Optional[str] = Field(default=None, max_length=500)
    recovery_type: Literal["own_loss", "vendor_replacement", "vendor_compensation"] = "own_loss"
    vendor_id: Optional[int] = None
    expected_quantity: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    expected_amount: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)


class DamageIn(DamageLineIn):
    client_request_id: Optional[uuid.UUID] = None


class DamageBatchIn(_In):
    client_request_id: Optional[uuid.UUID] = None
    items: list[DamageLineIn] = Field(min_length=1, max_length=50)


class RecoveryIn(_In):
    kind: Literal["replacement", "compensation"]
    quantity: Optional[int] = Field(default=None, ge=1, le=1_000_000)           # replacement units received
    location: Literal["store", "godown"] = "godown"                             # where the replacement goods are put
    batch_number: Optional[str] = Field(default=None, max_length=40)
    manufactured_on: Optional[date] = None
    expires_on: Optional[date] = None
    amount: Optional[Decimal] = Field(default=None, gt=0, max_digits=12, decimal_places=2)   # compensation received
    method: Optional[Literal["cash", "bank", "upi", "credit_note"]] = None
    reference: Optional[str] = Field(default=None, max_length=80)
    received_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=300)
    client_request_id: Optional[uuid.UUID] = None


class ReasonIn(_In):
    reason: str = Field(min_length=3, max_length=300)


class DecisionIn(_In):
    note: Optional[str] = Field(default=None, max_length=500)


# ------------------------------------------------------------------------------------------------------- vendors

@router.get("/api/vendors")
def list_vendors(search: str = Query(default="", max_length=80), status: Literal["active", "inactive", "all"] = "active",
                 p: PageParams | None = Depends(page_params), db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    V = models.Vendor
    q = db.query(V)
    if status != "all":
        q = q.filter(V.is_active.is_(status == "active"))
    term = search.strip()
    if term:
        num = term.upper().removeprefix("GRZ-VEN-").lstrip("0")
        conds = [V.company_name.ilike(f"%{term}%"), V.gstin.ilike(f"%{term}%"), V.salesperson_name.ilike(f"%{term}%"), V.phone.ilike(f"%{term}%")]
        if num.isdigit():
            conds.append(V.id == int(num))
        q = q.filter(or_(*conds))
    rows, total, p = paginate(q.order_by(func.lower(V.company_name)), p or PageParams(1, 20))
    return envelope([svc.serialize_vendor(db, v) for v in rows], total, p, can_edit=user.get("role") in ("Owner", "Accountant"))


@router.post("/api/vendors", status_code=201)
def create_vendor(body: VendorCreateIn, db: Session = Depends(get_db), user: dict = Depends(FIN)):
    if body.opening_balance > 0 and user.get("role") != "Owner":
        raise HTTPException(status_code=403, detail="Only the Owner can record an opening balance owed to a vendor")
    if db.query(models.Vendor.id).filter(func.lower(models.Vendor.company_name) == body.company_name.lower()).first():
        raise HTTPException(status_code=409, detail=f"A vendor named {body.company_name} already exists")
    if body.gstin and db.query(models.Vendor.id).filter(models.Vendor.gstin == body.gstin).first():
        raise HTTPException(status_code=409, detail=f"GSTIN {body.gstin} is already used by another vendor")
    uid = svc.uid_of(db, user)
    v = models.Vendor(**body.model_dump(), created_by=uid)
    db.add(v)
    db.flush()
    from app.services import postings
    postings.vendor_opening(db, v, uid)
    record(db, user["sub"], "SUPPLIER_ADD", details=f"{svc.vendor_ref(v.id)} {v.company_name}", entity_type="vendor", entity_id=v.id,
           new=body.model_dump(mode="json"))
    db.commit()
    return svc.serialize_vendor(db, v, full=True)


@router.get("/api/vendors/{vid}")
def get_vendor(vid: int, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    out = svc.serialize_vendor(db, svc.get_vendor(db, vid), full=True)
    out["can_edit"] = user.get("role") in ("Owner", "Accountant")
    out["damage_claims"] = damage.vendor_claims(db, vid)   # replacement / compensation expected, received, pending
    return out


@router.put("/api/vendors/{vid}")
def update_vendor(vid: int, body: VendorIn, db: Session = Depends(get_db), user: dict = Depends(FIN)):
    v = svc.get_vendor(db, vid, lock=True)
    new = body.model_dump()
    if db.query(models.Vendor.id).filter(func.lower(models.Vendor.company_name) == body.company_name.lower(), models.Vendor.id != v.id).first():
        raise HTTPException(status_code=409, detail=f"A vendor named {body.company_name} already exists")
    if body.gstin and db.query(models.Vendor.id).filter(models.Vendor.gstin == body.gstin, models.Vendor.id != v.id).first():
        raise HTTPException(status_code=409, detail=f"GSTIN {body.gstin} is already used by another vendor")
    old = {k: getattr(v, k) for k in new}
    changed = {k: val for k, val in new.items() if (str(old[k]) if old[k] is not None else None) != (str(val) if val is not None else None)}
    for k, val in changed.items():
        setattr(v, k, val)
    if changed:
        v.updated_by, v.updated_at = svc.uid_of(db, user), models.utcnow()
        record(db, user["sub"], "SUPPLIER_EDIT", details=f"{svc.vendor_ref(v.id)} {v.company_name}: {', '.join(sorted(changed))}",
               entity_type="vendor", entity_id=v.id, old={k: str(old[k]) if old[k] is not None else None for k in changed},
               new={k: str(val) if val is not None else None for k, val in changed.items()})
    db.commit()
    return svc.serialize_vendor(db, v, full=True)


@router.get("/api/vendors/{vid}/invoices")
def vendor_invoices(vid: int, search: str = Query(default="", max_length=40),
                    status: Optional[str] = Query(default=None, pattern="^(unpaid|partly_paid|paid|overdue|open|cancelled)$"),
                    date_from: Optional[date] = None, date_to: Optional[date] = None,
                    purchase_type: Optional[Literal["cash", "credit"]] = None,
                    db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    svc.get_vendor(db, vid)
    out = svc.list_invoices(db, vid, search, status, date_from, date_to)
    return [x for x in out if x["purchase_type"] == purchase_type] if purchase_type else out


@router.get("/api/vendors/{vid}/invoices/{iid}")
def vendor_invoice(vid: int, iid: int, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    inv = db.get(models.PurchaseInvoice, iid)
    if inv is None or inv.vendor_id != vid:
        raise HTTPException(status_code=404, detail="Invoice not found")
    out = svc.serialize_invoice(db, inv, lines=True)
    SPA, SP = models.SupplierPaymentAllocation, models.SupplierPayment
    out["payments"] = [{"ref": f"SPAY-{p.id:05d}", "payment_date": p.payment_date.isoformat(), "method": p.method, "amount": float(a.amount)}
                       for a, p in db.query(SPA, SP).join(SP, SP.id == SPA.payment_id).filter(SPA.invoice_id == iid, SP.voided_at.is_(None))]
    return out


@router.get("/api/vendors/{vid}/received-batches")
def vendor_received_batches(vid: int, search: str = Query(default="", max_length=80), db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    """Deliveries with units still to invoice (this vendor's, and deliveries recorded without a vendor)."""
    svc.get_vendor(db, vid)
    return svc.received_batches(db, vid, search)


@router.post("/api/vendors/{vid}/invoices", status_code=201)
def add_invoice(vid: int, body: InvoiceIn, db: Session = Depends(get_db), user: dict = Depends(FIN)):
    inv = svc.create_invoice(db, user, vid, body)
    db.commit()
    return svc.serialize_invoice(db, inv, lines=True)


@router.post("/api/purchase-invoices/{iid}/cancel")
def cancel_invoice(iid: int, body: ReasonIn, db: Session = Depends(get_db), user: dict = Depends(FIN)):
    inv = svc.cancel_invoice(db, user, iid, body.reason)
    db.commit()
    return svc.serialize_invoice(db, inv, lines=True)


@router.get("/api/vendors/{vid}/payments")
def vendor_payments(vid: int, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    svc.get_vendor(db, vid)
    SP = models.SupplierPayment
    return [svc.serialize_payment(db, x) for x in db.query(SP).filter_by(vendor_id=vid).order_by(SP.payment_date.desc(), SP.id.desc())]


@router.post("/api/vendors/{vid}/payments", status_code=201)
def add_payment(vid: int, body: PaymentIn, db: Session = Depends(get_db), user: dict = Depends(FIN)):
    p = svc.record_payment(db, user, vid, body)
    db.commit()
    return svc.serialize_payment(db, p)


@router.post("/api/supplier-payments/{pid}/void")
def void_payment(pid: int, body: ReasonIn, db: Session = Depends(get_db), user: dict = Depends(FIN)):
    p = svc.void_payment(db, user, pid, body.reason)
    db.commit()
    return svc.serialize_payment(db, p)


@router.get("/api/vendors/{vid}/ledger")
def vendor_ledger(vid: int, date_from: Optional[date] = None, date_to: Optional[date] = None, db: Session = Depends(get_db),
                  user: dict = Depends(VIEW)):
    return svc.statement(db, svc.get_vendor(db, vid), date_from, date_to)


@router.get("/api/vendors/{vid}/products")
def vendor_products(vid: int, search: str = Query(default="", max_length=80), p: PageParams | None = Depends(page_params),
                    db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    """Products this vendor delivered or invoiced (from goods-received and invoice records)."""
    svc.get_vendor(db, vid)
    rows = svc.vendor_products(db, vid, search)
    p = p or PageParams(1, 20)
    pages = max(1, -(-len(rows) // p.page_size))
    page = min(p.page, pages)
    return {"items": rows[(page - 1) * p.page_size: page * p.page_size], "total": len(rows), "page": page, "page_size": p.page_size, "pages": pages}


# -------------------------------------------------------------------------------------------------------- damage

@router.get("/api/damage")
def list_damage(status: Optional[Literal["pending", "approved", "rejected"]] = None,
                recovery: Optional[Literal["own_loss", "vendor_replacement", "vendor_compensation", "open"]] = None,
                vendor_id: Optional[int] = None, missing_cost: bool = False, p: PageParams | None = Depends(page_params),
                db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    DR = models.DamageReport
    q = db.query(DR)
    if status:
        q = q.filter(DR.status == status)
    if recovery == "open":
        q = q.filter(DR.recovery_type != "own_loss", DR.status != "rejected")
    elif recovery:
        q = q.filter(DR.recovery_type == recovery)
    if vendor_id is not None:
        q = q.filter(DR.vendor_id == vendor_id)
    if missing_cost:
        q = q.filter(DR.status != "rejected", ((DR.status == "approved") & DR.cost_value.is_(None)) | ((DR.status == "pending") & DR.unit_cost.is_(None)))
    rows, total, p = paginate(q.order_by((DR.status == "pending").desc(), DR.reported_at.desc(), DR.id.desc()), p or PageParams(1, 20))
    role = user.get("role")
    return envelope(damage.serialize_many(db, rows), total, p, totals=damage.totals(db),
                    can_report=role in ("Owner", "Store Manager"), can_decide=role == "Owner",
                    can_receive_replacement=role in ("Owner", "Store Manager"), can_record_compensation=role in ("Owner", "Accountant"))


@router.get("/api/damage/product/{pid}")
def damage_product(pid: int, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    """The product's real details for the damage form: costs, selling price, stock and batches per location."""
    return damage.product_info(db, pid)


@router.post("/api/damage", status_code=201)
def report_damage(body: DamageIn, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    rows, _ = damage.report(db, user, [body], body.client_request_id)
    db.commit()
    return damage.serialize(db, rows[0])


@router.post("/api/damage/batch", status_code=201)
def report_damage_batch(body: DamageBatchIn, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    """Several damaged products in one submission, saved all or nothing (and only once per client_request_id)."""
    rows, created = damage.report(db, user, body.items, body.client_request_id)
    db.commit()
    items = damage.serialize_many(db, rows)
    known = [i["cost_value"] for i in items if i["cost_value"] is not None]
    return {"created": created, "items": items,
            "totals": {"damage_cost": float(svc.money(sum(map(Decimal, map(str, known))))), "missing_cost_lines": len(items) - len(known),
                       "potential_sales_value": float(svc.money(sum(Decimal(str(i["potential_sales_value"] or 0)) for i in items)))}}


@router.get("/api/damage/{rid}")
def get_damage(rid: int, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    r = db.get(models.DamageReport, rid)
    if r is None:
        raise HTTPException(status_code=404, detail="Damage report not found")
    return damage.serialize(db, r, recoveries=True)


@router.post("/api/damage/{rid}/recoveries", status_code=201)
def record_recovery(rid: int, body: RecoveryIn, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    """Vendor replacement goods or compensation actually received (never a pending promise)."""
    damage.record_recovery(db, user, rid, body)
    db.commit()
    return damage.serialize(db, db.get(models.DamageReport, rid), recoveries=True)


@router.post("/api/damage/{rid}/{action}")
def decide_damage(rid: int, action: Literal["approve", "reject"], body: DecisionIn, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    if action == "reject" and not (body.note and len(body.note) >= 3):
        raise HTTPException(status_code=422, detail="Give the reason for rejecting it")
    r = damage.decide(db, user, rid, action == "approve", body.note)
    db.commit()
    return damage.serialize(db, r)
