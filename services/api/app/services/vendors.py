"""Vendors, purchase invoices, supplier payments, the supplier ledger, and internal damage reports.

  payable to a vendor  = opening balance + posted purchase invoices - payments not voided   (always from documents)
  invoice outstanding  = invoice total - payments allocated to it               (Unpaid / Partly paid / Paid / Overdue)
Purchase invoices are for goods already received into stock: every line names the received delivery (batch), and a
delivery can be invoiced in parts but never beyond the quantity received; inventory changes only through goods
receiving, never because an invoice is recorded. Corrections: an invoice is cancelled, a payment voided (their ledger
entries reversed, the originals kept). Each document is
posted to the ledger once (postings.py). Internal damage leaves stock only when the Owner approves it, once."""
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app import models
from app.schemas.inventory import StockEntryIn
from app.services import finance, locations, postings
from app.services.audit import record
from app.services.notifications import notify

V, PI, PL, SP, SPA, DR = (models.Vendor, models.PurchaseInvoice, models.PurchaseInvoiceLine, models.SupplierPayment,
                          models.SupplierPaymentAllocation, models.DamageReport)
ZERO = Decimal("0.00")
DAMAGE_REASON_LABEL = {"accidental_breakage": "Accidental breakage", "storage_damage": "Storage damage", "handling_damage": "Handling damage",
                       "leakage": "Leakage", "expired": "Expired", "other": "Other internal loss"}


def money(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def vendor_ref(vid: int) -> str:
    return f"GRZ-VEN-{vid:05d}"


def damage_ref(did: int) -> str:
    return f"DMG-{did:05d}"


def uid_of(db: Session, user: dict) -> int:
    return db.query(models.User.id).filter(models.User.email == user["sub"]).scalar()


def get_vendor(db: Session, vid: int, lock: bool = False) -> models.Vendor:
    q = db.query(V).filter(V.id == vid)
    v = (q.with_for_update() if lock else q).first()
    if v is None:
        raise HTTPException(status_code=404, detail="Vendor not found")
    return v


# ------------------------------------------------------------------------------------------------------- balances
# Only posted invoices and payments that were not voided count. Cancelled / voided documents stay in the history (and
# their reversing ledger entries), never in the totals.

def _posted():
    return PI.status == "posted"


def _live_payment():
    return SP.voided_at.is_(None)


def paid_per_invoice(db: Session, invoice_ids) -> dict[int, Decimal]:
    ids = list(invoice_ids)
    if not ids:
        return {}
    return {i: money(a) for i, a in db.query(SPA.invoice_id, func.sum(SPA.amount)).join(SP, SP.id == SPA.payment_id)
            .filter(SPA.invoice_id.in_(ids), _live_payment()).group_by(SPA.invoice_id)}


def opening_paid(db: Session, vid: int) -> Decimal:
    return money(db.query(func.coalesce(func.sum(SPA.amount), 0)).join(SP, SP.id == SPA.payment_id)
                 .filter(SP.vendor_id == vid, SPA.invoice_id.is_(None), _live_payment()).scalar())


def invoice_status(total: Decimal, paid: Decimal, due: date | None, today: date) -> str:
    """Payment status from the real balance and due date: paid / overdue / partly_paid / unpaid."""
    if paid >= total:
        return "paid"
    if due is not None and due < today:
        return "overdue"
    return "partly_paid" if paid > 0 else "unpaid"


def summary(db: Session, v: models.Vendor) -> dict:
    invs = db.query(PI).filter(PI.vendor_id == v.id, _posted()).all()
    invoiced = sum((money(i.total) for i in invs), ZERO)
    paid = money(db.query(func.coalesce(func.sum(SP.amount), 0)).filter(SP.vendor_id == v.id, _live_payment()).scalar())
    t = finance.today_ist()
    pp = paid_per_invoice(db, [i.id for i in invs])
    overdue = [i for i in invs if invoice_status(money(i.total), pp.get(i.id, ZERO), i.due_date, t) == "overdue"]
    last_pay = db.query(func.max(SP.payment_date)).filter(SP.vendor_id == v.id, _live_payment()).scalar()
    return {"total_purchases": float(invoiced), "total_paid": float(paid), "opening_balance": float(money(v.opening_balance)),
            "outstanding": float(money(v.opening_balance) + invoiced - paid), "invoices": len(invs),
            "overdue_invoices": len(overdue), "overdue_amount": float(sum((money(i.total) - pp.get(i.id, ZERO) for i in overdue), ZERO)),
            "last_purchase_date": max((i.invoice_date for i in invs), default=None) and max(i.invoice_date for i in invs).isoformat(),
            "last_payment_date": last_pay.isoformat() if last_pay else None,
            "pending_deliveries": len(received_batches(db, v.id, own_only=True))}


def serialize_vendor(db: Session, v: models.Vendor, full: bool = False) -> dict:
    out = {"id": v.id, "ref": vendor_ref(v.id), "company_name": v.company_name, "logo_url": v.logo_url, "gstin": v.gstin, "phone": v.phone,
           "email": v.email, "salesperson_name": v.salesperson_name, "salesperson_phone": v.salesperson_phone,
           "categories": v.categories or [], "payment_terms_days": v.payment_terms_days, "is_active": v.is_active,
           "summary": summary(db, v)}
    if full:
        out.update({k: getattr(v, k) for k in ("registration_number", "address", "salesperson_email", "alternative_contact",
                                               "bank_account_name", "bank_account_number", "bank_ifsc", "bank_name", "upi_id", "notes")})
        out["credit_limit"] = float(v.credit_limit) if v.credit_limit is not None else None
        out["created_at"] = v.created_at.isoformat()
        out["tax_treatment"] = tax_treatment(db, v)   # for the invoice form's CGST / SGST / IGST preview
    return out


# ------------------------------------------------------------------------------------------------------- invoices

def grn_ref(movement_id: int | None) -> str | None:
    return f"GRN-{movement_id:06d}" if movement_id else None


def invoiced_per_batch(db: Session, batch_ids) -> dict[int, int]:
    """Units of each delivery already on posted invoices (cancelled invoices free their units again)."""
    ids = list(batch_ids)
    if not ids:
        return {}
    return {b: int(q) for b, q in db.query(PL.batch_id, func.sum(PL.quantity)).join(PI, PI.id == PL.invoice_id)
            .filter(PL.batch_id.in_(ids), _posted()).group_by(PL.batch_id)}


def received_batches(db: Session, vid: int | None, search: str = "", own_only: bool = False) -> list[dict]:
    """Deliveries with units still to invoice: this vendor's, plus deliveries recorded without a vendor (received before
    vendors existed, or without choosing one) unless own_only. Transfers between Store and Godown are not deliveries."""
    B, P = models.StockBatch, models.Product
    q = db.query(B, P).join(P, P.id == B.product_id).filter(B.source_batch_id.is_(None), B.movement_id.isnot(None))
    if vid is not None:
        q = q.filter(B.vendor_id == vid) if own_only else q.filter((B.vendor_id == vid) | B.vendor_id.is_(None))
    if search.strip():
        q = q.filter(P.name.ilike(f"%{search.strip()}%") | B.batch_number.ilike(f"%{search.strip()}%"))
    rows = q.order_by(B.received_on.desc(), B.id.desc()).limit(300).all()
    done = invoiced_per_batch(db, [b.id for b, _ in rows])
    out = []
    for b, p in rows:
        left = b.received_quantity - done.get(b.id, 0)
        if left <= 0:
            continue
        out.append({"batch_id": b.id, "grn_ref": grn_ref(b.movement_id), "batch_number": b.batch_number, "product_id": p.id, "product": p.name,
                    "unit": p.unit, "received_quantity": b.received_quantity, "invoiced_quantity": done.get(b.id, 0), "invoiceable_quantity": left,
                    "received_on": b.received_on.isoformat(), "unit_cost": float(b.unit_cost) if b.unit_cost is not None else None,
                    "gst_rate": float(p.gst_rate) if p.gst_rate is not None else None, "supplier_reference": b.supplier_reference,
                    "location": locations.name(b.location_id), "vendor_id": b.vendor_id})
    return out


def shop_gstin(db: Session) -> str:
    from app.services import settings
    return (settings.load(db).get("profile", {}).get("gstin") or "").strip().upper()


def tax_treatment(db: Session, v: models.Vendor) -> str:
    """Same state as the shop: CGST + SGST; another state: IGST. Unknown while either GSTIN is missing (the GST is then
    recorded as one total, never guessed)."""
    mine = shop_gstin(db)
    if len(mine) >= 2 and v.gstin and len(v.gstin) >= 2:
        return "intra_state" if mine[:2] == v.gstin[:2] else "inter_state"
    return "unknown"


def create_invoice(db: Session, user: dict, vid: int, body) -> models.PurchaseInvoice:
    v = get_vendor(db, vid, lock=True)
    if not v.is_active:
        raise HTTPException(status_code=409, detail=f"{v.company_name} is inactive")
    if body.client_request_id and (done := db.query(PI).filter(PI.client_request_id == body.client_request_id).first()):
        return done
    t = finance.today_ist()
    if body.invoice_date > t:
        raise HTTPException(status_code=422, detail="Invoice date: it cannot be in the future")
    if body.due_date is not None and body.due_date < body.invoice_date:
        raise HTTPException(status_code=422, detail="Due date: it cannot be before the invoice date")
    if db.query(PI.id).filter(PI.vendor_id == v.id, func.lower(PI.invoice_number) == body.invoice_number.lower()).first():
        raise HTTPException(status_code=409, detail=f"Invoice number: {body.invoice_number} of {v.company_name} is already recorded")
    ids = [ln.batch_id for ln in body.lines]
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=422, detail="Each delivery can appear once on an invoice")
    B = models.StockBatch
    batches = {b.id: b for b in db.query(B).filter(B.id.in_(ids)).order_by(B.id).with_for_update()}   # serialises invoicing of a delivery
    done = invoiced_per_batch(db, ids)
    lines = []
    for ln in body.lines:
        b = batches.get(ln.batch_id)
        if b is None or b.movement_id is None or b.source_batch_id is not None:
            raise HTTPException(status_code=422, detail="Choose deliveries from the goods received list")
        if b.vendor_id is not None and b.vendor_id != v.id:
            raise HTTPException(status_code=422, detail=f"Batch {b.batch_number} was received from another vendor")
        left = b.received_quantity - done.get(b.id, 0)
        if ln.quantity > left:
            raise HTTPException(status_code=409, detail=f"Batch {b.batch_number}: only {left} of the {b.received_quantity} received unit(s) "
                                                        f"are not invoiced yet, so {ln.quantity} cannot be invoiced")
        taxable = money(ln.unit_cost * ln.quantity)
        tax = money(taxable * (ln.gst_rate or 0) / 100)
        lines.append((b, ln, taxable, tax))
    taxable_total = sum((x[2] for x in lines), ZERO)
    tax_total = sum((x[3] for x in lines), ZERO)
    treatment = tax_treatment(db, v)
    cgst = sgst = igst = ZERO
    if treatment == "intra_state":
        cgst = money(tax_total / 2)
        sgst = tax_total - cgst
    elif treatment == "inter_state":
        igst = tax_total
    due = body.due_date or (body.invoice_date + timedelta(days=v.payment_terms_days) if v.payment_terms_days is not None else None)
    inv = PI(vendor_id=v.id, invoice_number=body.invoice_number, invoice_date=body.invoice_date, due_date=due,
             taxable_total=taxable_total, tax_total=tax_total, total=taxable_total + tax_total, notes=body.notes,
             created_by=uid_of(db, user), client_request_id=body.client_request_id, tax_treatment=treatment,
             cgst=cgst, sgst=sgst, igst=igst, status="posted", purchase_type=body.purchase_type)
    db.add(inv)
    db.flush()
    for b, ln, taxable, tax in lines:
        db.add(PL(invoice_id=inv.id, product_id=b.product_id, batch_id=b.id, quantity=ln.quantity, unit_cost=ln.unit_cost,
                  gst_rate=ln.gst_rate, taxable=taxable, tax=tax))
        if b.vendor_id is None:
            b.vendor_id = v.id          # the delivery is now known to be this vendor's
    db.flush()
    postings.purchase_invoice(db, inv, inv.created_by)
    record(db, user["sub"], "PURCHASE_INVOICE_ADD", details=f"{v.company_name} {inv.purchase_type} purchase invoice {inv.invoice_number}: ₹{inv.total}",
           entity_type="purchase_invoice", entity_id=inv.id,
           new={"vendor_id": v.id, "total": str(inv.total), "lines": len(lines), "purchase_type": inv.purchase_type})
    _pay_with_invoice(db, user, v, inv, body)
    return inv


def _pay_with_invoice(db: Session, user: dict, v: models.Vendor, inv: models.PurchaseInvoice, body) -> None:
    """Cash purchase: the full invoice is paid now. Credit purchase: an optional part paid now, the rest later. The
    payment is an ordinary supplier payment allocated to this invoice, saved in the same transaction as the invoice."""
    pay = body.payment
    total = money(inv.total)
    if inv.purchase_type == "cash":
        if pay is None:
            raise HTTPException(status_code=422, detail="Cash purchase: choose how it was paid (the full invoice is paid now)")
        if money(pay.amount) != total:
            raise HTTPException(status_code=422, detail=f"Cash purchase: the payment must be the full invoice total (₹{total}). "
                                                        "For a part payment, record it as a credit purchase.")
    elif pay is None or money(pay.amount) == 0:
        return
    elif money(pay.amount) > total:
        raise HTTPException(status_code=422, detail=f"Initial payment: it cannot be more than the invoice total (₹{total})")
    from types import SimpleNamespace
    key = uuid.uuid5(uuid.NAMESPACE_URL, f"grozia:invoice-payment:{inv.id}")
    record_payment(db, user, v.id, SimpleNamespace(
        payment_date=pay.payment_date or inv.invoice_date, amount=money(pay.amount), method=pay.method, reference=pay.reference,
        notes=f"{'Cash purchase' if inv.purchase_type == 'cash' else 'Paid with credit purchase'}, invoice {inv.invoice_number}",
        allocations=[SimpleNamespace(invoice_id=inv.id, amount=money(pay.amount))], client_request_id=key))


def cancel_invoice(db: Session, user: dict, invoice_id: int, reason: str) -> models.PurchaseInvoice:
    inv = db.query(PI).filter(PI.id == invoice_id).with_for_update().first()
    if inv is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv.status == "cancelled":
        raise HTTPException(status_code=409, detail=f"Invoice {inv.invoice_number} is already cancelled")
    if paid_per_invoice(db, [inv.id]).get(inv.id, ZERO) > 0:
        raise HTTPException(status_code=409, detail=f"Invoice {inv.invoice_number} has payments: void them first, then cancel the invoice")
    uid = uid_of(db, user)
    inv.status, inv.cancelled_at, inv.cancelled_by, inv.cancel_reason = "cancelled", models.utcnow(), uid, reason
    postings.purchase_invoice_cancelled(db, inv, uid)
    record(db, user["sub"], "PURCHASE_INVOICE_CANCEL", details=f"Invoice {inv.invoice_number}: ₹{inv.total}", entity_type="purchase_invoice",
           entity_id=inv.id, old={"status": "posted"}, new={"status": "cancelled"}, reason=reason)
    return inv


def serialize_invoice(db: Session, inv: models.PurchaseInvoice, paid: Decimal | None = None, lines: bool = False) -> dict:
    paid = paid if paid is not None else paid_per_invoice(db, [inv.id]).get(inv.id, ZERO)
    t = finance.today_ist()
    cancelled = inv.status == "cancelled"
    out = {"id": inv.id, "vendor_id": inv.vendor_id, "invoice_number": inv.invoice_number, "invoice_date": inv.invoice_date.isoformat(),
           "due_date": inv.due_date.isoformat() if inv.due_date else None, "taxable_total": float(inv.taxable_total),
           "tax_total": float(inv.tax_total), "cgst": float(inv.cgst), "sgst": float(inv.sgst), "igst": float(inv.igst),
           "tax_treatment": inv.tax_treatment, "purchase_type": inv.purchase_type, "total": float(inv.total), "paid": float(paid),
           "outstanding": 0.0 if cancelled else float(money(inv.total) - paid),
           "status": "cancelled" if cancelled else invoice_status(money(inv.total), paid, inv.due_date, t), "invoice_status": inv.status,
           "notes": inv.notes, "cancel_reason": inv.cancel_reason, "cancelled_at": inv.cancelled_at.isoformat() if inv.cancelled_at else None,
           "created_at": inv.created_at.isoformat()}
    if lines:
        B = models.StockBatch
        rows = (db.query(PL, models.Product.name, models.Product.unit, B).join(models.Product, models.Product.id == PL.product_id)
                .join(B, B.id == PL.batch_id).filter(PL.invoice_id == inv.id).order_by(PL.id))
        out["lines"] = [{"product_id": ln.product_id, "product": name, "unit": unit, "batch_id": b.id, "batch_number": b.batch_number,
                         "grn_ref": grn_ref(b.movement_id), "received_on": b.received_on.isoformat(), "location": locations.name(b.location_id),
                         "quantity": ln.quantity, "unit_cost": float(ln.unit_cost),
                         "gst_rate": float(ln.gst_rate) if ln.gst_rate is not None else None, "taxable": float(ln.taxable), "tax": float(ln.tax),
                         "total": float(ln.taxable + ln.tax)} for ln, name, unit, b in rows]
    return out


def list_invoices(db: Session, vid: int, search: str = "", status: str | None = None, date_from: date | None = None,
                  date_to: date | None = None) -> list[dict]:
    q = db.query(PI).filter(PI.vendor_id == vid)
    if search.strip():
        q = q.filter(PI.invoice_number.ilike(f"%{search.strip()}%"))
    if date_from:
        q = q.filter(PI.invoice_date >= date_from)
    if date_to:
        q = q.filter(PI.invoice_date <= date_to)
    invs = q.order_by(PI.invoice_date.desc(), PI.id.desc()).all()
    paid = paid_per_invoice(db, [i.id for i in invs])
    out = [serialize_invoice(db, i, paid.get(i.id, ZERO), lines=True) for i in invs]
    if status == "open":
        return [x for x in out if x["status"] in ("unpaid", "partly_paid", "overdue")]
    return [x for x in out if x["status"] == status] if status else out


# ------------------------------------------------------------------------------------------------------- payments

def record_payment(db: Session, user: dict, vid: int, body) -> models.SupplierPayment:
    v = get_vendor(db, vid, lock=True)   # one payment at a time per vendor: allocations cannot overpay
    if body.client_request_id and (done := db.query(SP).filter(SP.client_request_id == body.client_request_id).first()):
        return done
    if body.payment_date > finance.today_ist():
        raise HTTPException(status_code=422, detail="Payment date: it cannot be in the future")
    allocs = [(a.invoice_id, money(a.amount)) for a in body.allocations if a.amount > 0]
    if not allocs:
        raise HTTPException(status_code=422, detail="Allocate the payment to at least one invoice (or the opening balance)")
    if len({i for i, _ in allocs}) != len(allocs):
        raise HTTPException(status_code=422, detail="Each invoice can be allocated once per payment")
    total = sum((a for _, a in allocs), ZERO)
    if total != money(body.amount):
        raise HTTPException(status_code=422, detail=f"The allocations (₹{total}) must add up to the payment (₹{money(body.amount)}).")
    inv_ids = [i for i, _ in allocs if i is not None]
    invs = {i.id: i for i in db.query(PI).filter(PI.id.in_(inv_ids or [-1])).with_for_update()}
    paid = paid_per_invoice(db, inv_ids)
    for inv_id, amt in allocs:
        if inv_id is None:
            left = money(v.opening_balance) - opening_paid(db, v.id)
            what = "the opening balance"
        else:
            inv = invs.get(inv_id)
            if inv is None or inv.vendor_id != v.id:
                raise HTTPException(status_code=422, detail="That invoice does not belong to this vendor")
            if inv.status != "posted":
                raise HTTPException(status_code=409, detail=f"Invoice {inv.invoice_number} is cancelled")
            left = money(inv.total) - paid.get(inv_id, ZERO)
            what = f"invoice {inv.invoice_number}"
        if amt > left:
            raise HTTPException(status_code=409, detail=f"Only ₹{left} is outstanding on {what}: ₹{amt} would overpay it.")
    p = SP(vendor_id=v.id, payment_date=body.payment_date, amount=total, method=body.method, reference=body.reference, notes=body.notes,
           created_by=uid_of(db, user), client_request_id=body.client_request_id)
    db.add(p)
    db.flush()
    for inv_id, amt in allocs:
        db.add(SPA(payment_id=p.id, invoice_id=inv_id, amount=amt))
    db.flush()
    postings.supplier_payment(db, p, v, p.created_by)
    record(db, user["sub"], "SUPPLIER_PAYMENT_ADD", details=f"{v.company_name}: ₹{total} by {body.method}", entity_type="supplier_payment",
           entity_id=p.id, new={"vendor_id": v.id, "amount": str(total), "allocations": {str(i): str(a) for i, a in allocs}})
    return p


def void_payment(db: Session, user: dict, payment_id: int, reason: str) -> models.SupplierPayment:
    p = db.query(SP).filter(SP.id == payment_id).with_for_update().first()
    if p is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    if p.voided_at is not None:
        raise HTTPException(status_code=409, detail=f"SPAY-{p.id:05d} is already voided")
    uid = uid_of(db, user)
    p.voided_at, p.voided_by, p.void_reason = models.utcnow(), uid, reason
    postings.supplier_payment_voided(db, p, uid)
    record(db, user["sub"], "SUPPLIER_PAYMENT_VOID", details=f"SPAY-{p.id:05d}: ₹{p.amount}", entity_type="supplier_payment", entity_id=p.id,
           old={"voided": False}, new={"voided": True}, reason=reason)
    return p


def serialize_payment(db: Session, p: models.SupplierPayment) -> dict:
    allocs = db.query(SPA, PI.invoice_number).outerjoin(PI, PI.id == SPA.invoice_id).filter(SPA.payment_id == p.id).all()
    return {"id": p.id, "ref": f"SPAY-{p.id:05d}", "vendor_id": p.vendor_id, "payment_date": p.payment_date.isoformat(), "amount": float(p.amount),
            "method": p.method, "reference": p.reference, "notes": p.notes, "voided": p.voided_at is not None,
            "voided_at": p.voided_at.isoformat() if p.voided_at else None, "void_reason": p.void_reason,
            "allocations": [{"invoice_id": a.invoice_id, "invoice_number": n or "Opening balance", "amount": float(a.amount)} for a, n in allocs]}


# ------------------------------------------------------------------------------------------------------- ledger

def statement(db: Session, v: models.Vendor, date_from: date | None = None, date_to: date | None = None) -> dict:
    """The vendor's account, payable side: Credit = we owe more (opening balance, invoices, voided payments),
    Debit = we owe less (payments, cancelled invoices). Balance = amount payable after each line. Cancelled invoices and
    voided payments appear twice (the original and its reversal), so the history is never rewritten."""
    rows = []
    if money(v.opening_balance) > 0:
        rows.append({"date": v.created_at.astimezone(finance.IST).date(), "type": "opening", "reference": vendor_ref(v.id),
                     "description": "Opening balance owed", "debit": ZERO, "credit": money(v.opening_balance)})
    for inv in db.query(PI).filter(PI.vendor_id == v.id):
        rows.append({"date": inv.invoice_date, "type": "invoice", "reference": inv.invoice_number,
                     "description": f"Purchase invoice (GST ₹{money(inv.tax_total)})" + (f", due {inv.due_date:%d %b %Y}" if inv.due_date else ""),
                     "debit": ZERO, "credit": money(inv.total)})
        if inv.status == "cancelled":
            rows.append({"date": inv.cancelled_at.astimezone(finance.IST).date(), "type": "invoice_cancelled", "reference": inv.invoice_number,
                         "description": f"Invoice cancelled: {inv.cancel_reason}", "debit": money(inv.total), "credit": ZERO})
    for p in db.query(SP).filter(SP.vendor_id == v.id):
        rows.append({"date": p.payment_date, "type": "payment", "reference": f"SPAY-{p.id:05d}",
                     "description": f"Payment by {p.method}" + (f" ({p.reference})" if p.reference else ""), "debit": money(p.amount), "credit": ZERO})
        if p.voided_at is not None:
            rows.append({"date": p.voided_at.astimezone(finance.IST).date(), "type": "payment_voided", "reference": f"SPAY-{p.id:05d}",
                         "description": f"Payment voided: {p.void_reason}", "debit": ZERO, "credit": money(p.amount)})
    order = {"opening": 0, "invoice": 1, "payment": 2, "invoice_cancelled": 3, "payment_voided": 4}
    rows.sort(key=lambda r: (r["date"], order[r["type"]]))
    bal = ZERO
    opening = ZERO
    out = []
    for r in rows:
        bal += r["credit"] - r["debit"]
        if date_from and r["date"] < date_from:
            opening = bal
            continue
        if date_to and r["date"] > date_to:
            continue
        out.append({**r, "date": r["date"].isoformat(), "debit": float(r["debit"]), "credit": float(r["credit"]), "balance": float(bal)})
    closing = out[-1]["balance"] if out else float(opening)
    return {"vendor": {"id": v.id, "ref": vendor_ref(v.id), "company_name": v.company_name}, "opening_balance": float(opening),
            "rows": out, "closing_balance": closing, "current_balance": float(bal), "general_ledger": gl_balance(db, v),
            "reconciled": gl_balance(db, v) == float(bal)}


def gl_balance(db: Session, v: models.Vendor) -> float:
    """This vendor's share of the Supplier Payables account in the general ledger (its documents' posted entries,
    reversals included): it must equal the vendor ledger's balance."""
    E, L = models.JournalEntry, models.JournalLine
    from app.services import ledger as gl
    pay = gl.account(db, "payables")
    inv_ids = [i for (i,) in db.query(PI.id).filter(PI.vendor_id == v.id)]
    pay_ids = [i for (i,) in db.query(SP.id).filter(SP.vendor_id == v.id)]
    conds = [and_(E.source_type == "vendor", E.source_id == v.id)]
    if inv_ids:
        conds.append(and_(E.source_type == "purchase_invoice", E.source_id.in_(inv_ids)))
    if pay_ids:
        conds.append(and_(E.source_type == "supplier_payment", E.source_id.in_(pay_ids)))
    d, c = db.query(func.coalesce(func.sum(L.debit), 0), func.coalesce(func.sum(L.credit), 0)).join(E, E.id == L.entry_id).filter(
        E.status == "posted", L.account_id == pay.id, or_(*conds)).one()
    return float(money(c) - money(d))


# ------------------------------------------------------------------------------------------------------- products

def vendor_products(db: Session, vid: int, search: str = "") -> list[dict]:
    """Products this vendor delivered (goods received from them) or invoiced: real records, never a typed-in list. A
    product bought from several vendors appears under each, from its own deliveries."""
    B, P = models.StockBatch, models.Product
    q = (db.query(B, P).join(P, P.id == B.product_id)
         .filter(B.source_batch_id.is_(None), B.movement_id.isnot(None),
                 (B.vendor_id == vid) | B.id.in_(db.query(PL.batch_id).join(PI, PI.id == PL.invoice_id).filter(PI.vendor_id == vid, _posted()))))
    if search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(P.name.ilike(term) | P.category.ilike(term) | P.barcode.ilike(term))
    per: dict[int, dict] = {}
    for b, p in q.order_by(B.received_on.desc(), B.id.desc()):
        x = per.get(p.id)
        if x is None:
            x = per[p.id] = {"product_id": p.id, "name": p.name, "image_url": p.image_url, "barcode": p.barcode, "category": p.category,
                             "unit": p.unit, "selling_price": float(p.price), "purchase_cost": float(b.unit_cost) if b.unit_cost is not None else None,
                             "store_stock": p.stock_quantity, "godown_stock": locations.quantity(db, p, models.GODOWN_ID),
                             "received_quantity": 0, "deliveries": 0, "last_batch": b.batch_number,
                             "last_manufactured_on": b.manufactured_on.isoformat() if b.manufactured_on else None,
                             "last_expires_on": b.expires_on.isoformat() if b.expires_on else None, "last_received_on": b.received_on.isoformat()}
        x["received_quantity"] += b.received_quantity
        x["deliveries"] += 1
    rows = list(per.values())
    last_cost = {pid: float(c) for pid, c in db.query(PL.product_id, PL.unit_cost).join(PI, PI.id == PL.invoice_id)
                 .filter(PI.vendor_id == vid, _posted(), PL.product_id.in_(list(per) or [-1])).order_by(PI.invoice_date, PL.id)}
    for r in rows:
        if r["product_id"] in last_cost:
            r["purchase_cost"] = last_cost[r["product_id"]]   # the latest invoiced cost wins over the delivery's recorded cost
    return sorted(rows, key=lambda r: r["name"].lower())


# ------------------------------------------------------------------------------------------------------- damage

def _unit_cost(b: models.StockBatch | None, p: models.Product) -> Decimal | None:
    if b is not None and b.unit_cost is not None:
        return money(b.unit_cost)
    return money(p.cost_price) if p.cost_price is not None else None


def report_damage(db: Session, user: dict, body) -> models.DamageReport:
    if user.get("role") not in ("Owner", "Store Manager"):
        raise HTTPException(status_code=403, detail="Only a Store Manager or the Owner can report damaged stock")
    p = db.query(models.Product).filter(models.Product.id == body.product_id).with_for_update().first()
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    loc = locations.CODE_TO_ID[body.location]
    b = None
    if body.batch_id is not None:
        b = db.get(models.StockBatch, body.batch_id)
        if b is None or b.product_id != p.id:
            raise HTTPException(status_code=422, detail="That batch does not belong to this product")
        if b.location_id != loc:
            raise HTTPException(status_code=422, detail=f"Batch {b.batch_number} is in the {locations.name(b.location_id)}, not the {locations.name(loc)}")
        if body.quantity > b.remaining_quantity:
            raise HTTPException(status_code=409, detail=f"Batch {b.batch_number} has only {b.remaining_quantity} unit(s) left")
    have = locations.quantity(db, p, loc)
    if have is None:
        raise HTTPException(status_code=409, detail=f"{p.name}'s {locations.name(loc)} stock was never counted")
    pending = db.query(func.coalesce(func.sum(DR.quantity), 0)).filter(DR.product_id == p.id, DR.location_id == loc, DR.status == "pending").scalar()
    if body.quantity + int(pending) > have:
        raise HTTPException(status_code=409, detail=f"Only {have} unit(s) of {p.name} in the {locations.name(loc)}"
                                                    + (f" ({pending} already reported and waiting)" if pending else ""))
    r = DR(product_id=p.id, batch_id=b.id if b else None, location_id=loc, quantity=body.quantity, unit_cost=_unit_cost(b, p),
           reason=body.reason, description=body.description, status="pending", reported_by=uid_of(db, user), reported_at=models.utcnow())
    db.add(r)
    db.flush()
    record(db, user["sub"], "DAMAGE_REPORT", details=f"{damage_ref(r.id)} {p.name} × {r.quantity} ({locations.name(loc)}): {DAMAGE_REASON_LABEL[r.reason]}",
           entity_type="damage_report", entity_id=r.id, new={"quantity": r.quantity, "reason": r.reason, "batch_id": r.batch_id})
    owners = [u for (u,) in db.query(models.User.id).filter(models.User.role == "Owner", models.User.is_active.is_(True))]
    notify(db, [u for u in owners if u != r.reported_by], kind="damage_report", title=f"Damaged stock {damage_ref(r.id)} needs your approval",
           body=f"{p.name} × {r.quantity} in the {locations.name(loc)}: {DAMAGE_REASON_LABEL[r.reason]}", link="/damage", priority="high")
    return r


def decide_damage(db: Session, user: dict, rid: int, approve: bool, note: str | None) -> models.DamageReport:
    if user.get("role") != "Owner":
        raise HTTPException(status_code=403, detail="Only the Owner can approve or reject damaged-stock write-offs")
    r = db.query(DR).filter(DR.id == rid).with_for_update().first()
    if r is None:
        raise HTTPException(status_code=404, detail="Damage report not found")
    if r.status != "pending":
        raise HTTPException(status_code=409, detail=f"{damage_ref(r.id)} was already {r.status}")
    uid = uid_of(db, user)
    p = db.query(models.Product).filter(models.Product.id == r.product_id).with_for_update().first()
    if approve:
        # one stock-ledger entry, keyed by the report: it can never be applied twice
        key = uuid.uuid5(uuid.NAMESPACE_URL, f"grozia:damage:{r.id}")
        from app.services.stock import apply_entry
        apply_entry(db, p, StockEntryIn(kind="adjustment", quantity=-r.quantity, reason=f"Damaged ({damage_ref(r.id)}): {DAMAGE_REASON_LABEL[r.reason]}",
                                        location="store" if r.location_id == models.STORE_ID else "godown", batch_id=r.batch_id,
                                        client_request_id=key), user["sub"])
        mv = db.query(models.StockMovement).filter(models.StockMovement.client_request_id == key).one()
        r.movement_id = mv.id
        b = db.get(models.StockBatch, r.batch_id) if r.batch_id else None
        r.unit_cost = _unit_cost(b, p) if r.unit_cost is None else r.unit_cost
        postings.damage_write_off(db, r, p, uid)
    r.status, r.decided_by, r.decided_at, r.decision_note = ("approved" if approve else "rejected"), uid, models.utcnow(), note
    record(db, user["sub"], "DAMAGE_APPROVE" if approve else "DAMAGE_REJECT", details=f"{damage_ref(r.id)} {p.name} × {r.quantity}",
           entity_type="damage_report", entity_id=r.id, old={"status": "pending"}, new={"status": r.status}, reason=note)
    notify(db, [r.reported_by] if r.reported_by != uid else [], kind="damage_report", link="/damage",
           title=f"Damaged stock {damage_ref(r.id)} {'approved' if approve else 'rejected'}",
           body=f"{p.name} × {r.quantity}" + (" removed from stock and written off." if approve else f". Reason: {note}"))
    return r


def serialize_damage(db: Session, r: models.DamageReport, names: dict | None = None) -> dict:
    p = db.get(models.Product, r.product_id)
    b = db.get(models.StockBatch, r.batch_id) if r.batch_id else None
    names = names or dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_([x for x in (r.reported_by, r.decided_by) if x])).all())
    value = money(r.unit_cost * r.quantity) if r.unit_cost is not None else None
    return {"id": r.id, "ref": damage_ref(r.id), "product": {"id": p.id, "name": p.name, "unit": p.unit, "image_url": p.image_url},
            "batch": {"id": b.id, "batch_number": b.batch_number, "expires_on": b.expires_on.isoformat() if b.expires_on else None} if b else None,
            "location": locations.name(r.location_id), "quantity": r.quantity, "unit_cost": float(r.unit_cost) if r.unit_cost is not None else None,
            "loss_value": float(value) if value is not None else None, "reason": r.reason, "reason_label": DAMAGE_REASON_LABEL[r.reason],
            "description": r.description, "status": r.status, "reported_by": names.get(r.reported_by), "reported_at": r.reported_at.isoformat(),
            "decided_by": names.get(r.decided_by), "decided_at": r.decided_at.isoformat() if r.decided_at else None, "decision_note": r.decision_note}


def damage_totals(db: Session) -> dict:
    t = finance.today_ist()
    start = finance.day_start(t.replace(day=1))
    q = db.query(DR).filter(DR.status == "approved")
    total = sum((money(r.unit_cost * r.quantity) for r in q if r.unit_cost is not None), ZERO)
    month = sum((money(r.unit_cost * r.quantity) for r in q.filter(DR.decided_at >= start) if r.unit_cost is not None), ZERO)
    counts = defaultdict(int, {s: n for s, n in db.query(DR.status, func.count(DR.id)).group_by(DR.status)})
    return {"approved_loss_total": float(total), "approved_loss_this_month": float(month), "pending": counts["pending"],
            "approved": counts["approved"], "rejected": counts["rejected"]}
