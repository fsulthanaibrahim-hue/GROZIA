"""Purchases across vendors: cash / credit purchase register with sales tracking, the purchase summary, payment receipts
and the voucher register. Read-only: every figure comes from the invoices, payments, batches and journal entries.

Sales tracking of purchased stock is batch-level, from the stock ledger GROZIA already keeps: each sale takes units from
batches first-expiry-first-out and records which (batch_allocations). For an invoiced delivery (batch) we count units
sold from it and from its copies moved to the other location (transfers), net of refunds and cancellations, and the
units still on hand. Selling stock never settles a supplier invoice: payments are separate records."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.services import finance, vendors

PI, PL, SP, SPA, V, B = (models.PurchaseInvoice, models.PurchaseInvoiceLine, models.SupplierPayment, models.SupplierPaymentAllocation,
                         models.Vendor, models.StockBatch)
ZERO = Decimal("0.00")
money = vendors.money


def _families(db: Session, batch_ids) -> dict[int, set[int]]:
    """Each batch and every copy made of it by transfers (copies of copies included)."""
    fam = {b: {b} for b in batch_ids}
    frontier = {b: {b} for b in batch_ids}
    for _ in range(10):  # transfers chain at most a few times; bounded
        parents = {x for s in frontier.values() for x in s}
        if not parents:
            break
        kids = defaultdict(set)
        for kid, src in db.query(B.id, B.source_batch_id).filter(B.source_batch_id.in_(parents)):
            kids[src].add(kid)
        frontier = {root: {k for p in f for k in kids.get(p, ())} - fam[root] for root, f in frontier.items()}
        for root, new in frontier.items():
            fam[root] |= new
    return fam


def batch_sales(db: Session, batch_ids) -> dict[int, dict]:
    """Per delivery: units sold (net of refunds and cancellations) and units still on hand, across its transferred copies."""
    ids = list(set(batch_ids))
    if not ids:
        return {}
    fam = _families(db, ids)
    every = {x for s in fam.values() for x in s}
    A, M = models.BatchAllocation, models.StockMovement
    net = dict(db.query(A.batch_id, func.sum(A.quantity)).join(M, M.id == A.movement_id)
               .filter(A.batch_id.in_(every), M.movement_type.in_(("sale", "return", "cancellation"))).group_by(A.batch_id).all())
    left = dict(db.query(B.id, B.remaining_quantity).filter(B.id.in_(every)).all())
    return {b: {"sold": -int(sum(net.get(x, 0) for x in fam[b])), "remaining": int(sum(left.get(x, 0) for x in fam[b]))} for b in ids}


def sales_status(sold: int, remaining: int) -> str:
    if sold <= 0:
        return "not_sold"
    return "fully_sold" if remaining <= 0 else "partially_sold"


def _invoice_query(db: Session, purchase_type: str | None, vendor_id: int | None, date_from: date | None, date_to: date | None,
                   search: str = "", include_cancelled: bool = False):
    q = db.query(PI, V.company_name).join(V, V.id == PI.vendor_id)
    if not include_cancelled:
        q = q.filter(PI.status == "posted")
    if purchase_type:
        q = q.filter(PI.purchase_type == purchase_type)
    if vendor_id:
        q = q.filter(PI.vendor_id == vendor_id)
    if date_from:
        q = q.filter(PI.invoice_date >= date_from)
    if date_to:
        q = q.filter(PI.invoice_date <= date_to)
    if search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(or_(PI.invoice_number.ilike(term), V.company_name.ilike(term),
                         PI.id.in_(db.query(PL.invoice_id).join(models.Product, models.Product.id == PL.product_id).filter(models.Product.name.ilike(term)))))
    return q.order_by(PI.invoice_date.desc(), PI.id.desc())


def register(db: Session, purchase_type: str | None = None, vendor_id: int | None = None, date_from: date | None = None,
             date_to: date | None = None, search: str = "", payment_status: str | None = None, sale_status: str | None = None) -> list[dict]:
    """One row per invoiced delivery line: what was bought, how (cash / credit), paid / outstanding, and how much of the
    delivery has been sold."""
    invs = _invoice_query(db, purchase_type, vendor_id, date_from, date_to, search, include_cancelled=payment_status == "cancelled").all()
    paid = vendors.paid_per_invoice(db, [i.id for i, _ in invs])
    t = finance.today_ist()
    lines = defaultdict(list)
    for ln, name, unit, b in (db.query(PL, models.Product.name, models.Product.unit, B).join(models.Product, models.Product.id == PL.product_id)
                              .join(B, B.id == PL.batch_id).filter(PL.invoice_id.in_([i.id for i, _ in invs] or [-1])).order_by(PL.id)):
        lines[ln.invoice_id].append((ln, name, unit, b))
    sales = batch_sales(db, [ln.batch_id for rows in lines.values() for ln, *_ in rows])
    out = []
    for inv, vname in invs:
        p = paid.get(inv.id, ZERO)
        pstatus = "cancelled" if inv.status == "cancelled" else vendors.invoice_status(money(inv.total), p, inv.due_date, t)
        if payment_status and pstatus != payment_status and not (payment_status == "open" and pstatus in ("unpaid", "partly_paid", "overdue")):
            continue
        for ln, name, unit, b in lines[inv.id]:
            s = sales.get(ln.batch_id, {"sold": 0, "remaining": 0})
            sold, remaining = min(s["sold"], ln.quantity), min(s["remaining"], ln.quantity)
            sstatus = sales_status(s["sold"], s["remaining"])
            if sale_status and sstatus != sale_status:
                continue
            out.append({"invoice_id": inv.id, "invoice_number": inv.invoice_number, "invoice_date": inv.invoice_date.isoformat(),
                        "due_date": inv.due_date.isoformat() if inv.due_date else None, "vendor_id": inv.vendor_id, "vendor": vname,
                        "purchase_type": inv.purchase_type, "product_id": ln.product_id, "product": name, "unit": unit,
                        "batch_number": b.batch_number, "grn_ref": vendors.grn_ref(b.movement_id), "received_quantity": b.received_quantity,
                        "invoiced_quantity": ln.quantity, "unit_cost": float(ln.unit_cost), "gst_rate": float(ln.gst_rate) if ln.gst_rate is not None else None,
                        "taxable": float(ln.taxable), "tax": float(ln.tax), "line_total": float(ln.taxable + ln.tax),
                        "batch_sold": s["sold"], "batch_remaining": s["remaining"], "sold": sold, "remaining": remaining, "sales_status": sstatus,
                        "invoice_total": float(inv.total), "invoice_paid": float(p),
                        "invoice_outstanding": 0.0 if inv.status == "cancelled" else float(money(inv.total) - p), "payment_status": pstatus})
    return out


def summary(db: Session, date_from: date | None = None, date_to: date | None = None, vendor_id: int | None = None) -> dict:
    """Purchase figures for a period (purchases and payments by their own dates) and what is owed now."""
    invs = _invoice_query(db, None, vendor_id, date_from, date_to).all()
    cash = sum((money(i.total) for i, _ in invs if i.purchase_type == "cash"), ZERO)
    credit = sum((money(i.total) for i, _ in invs if i.purchase_type == "credit"), ZERO)
    pq = db.query(func.coalesce(func.sum(SP.amount), 0)).filter(SP.voided_at.is_(None))
    if vendor_id:
        pq = pq.filter(SP.vendor_id == vendor_id)
    if date_from:
        pq = pq.filter(SP.payment_date >= date_from)
    if date_to:
        pq = pq.filter(SP.payment_date <= date_to)
    # what is owed now (all dates)
    vq = db.query(V)
    if vendor_id:
        vq = vq.filter(V.id == vendor_id)
    outstanding = overdue = ZERO
    overdue_n = partly_n = unpaid_n = 0
    t = finance.today_ist()
    for v in vq:
        s = vendors.summary(db, v)
        outstanding += money(s["outstanding"])
        overdue += money(s["overdue_amount"])
        overdue_n += s["overdue_invoices"]
    all_open = db.query(PI).filter(PI.status == "posted", *([PI.vendor_id == vendor_id] if vendor_id else [])).all()
    paid = vendors.paid_per_invoice(db, [i.id for i in all_open])
    for i in all_open:
        st = vendors.invoice_status(money(i.total), paid.get(i.id, ZERO), i.due_date, t)
        if st == "unpaid" or (st == "overdue" and paid.get(i.id, ZERO) == 0):
            unpaid_n += 1
        elif st == "partly_paid" or (st == "overdue" and paid.get(i.id, ZERO) > 0):
            partly_n += 1
    credit_rows = register(db, "credit", vendor_id, date_from, date_to)
    return {"date_from": date_from.isoformat() if date_from else None, "date_to": date_to.isoformat() if date_to else None,
            "cash_purchases": float(cash), "credit_purchases": float(credit), "invoices": len(invs),
            "supplier_payments": float(money(pq.scalar())), "outstanding_payables": float(outstanding),
            "overdue_amount": float(overdue), "overdue_invoices": overdue_n, "partly_paid_invoices": partly_n, "unpaid_invoices": unpaid_n,
            "credit_stock_sold_units": sum(r["sold"] for r in credit_rows), "credit_stock_remaining_units": sum(r["remaining"] for r in credit_rows),
            "credit_stock_sold_value": float(sum((money(r["unit_cost"]) * r["sold"] for r in credit_rows), ZERO)),
            "credit_stock_remaining_value": float(sum((money(r["unit_cost"]) * r["remaining"] for r in credit_rows), ZERO)),
            "basis": "Purchases by invoice date and payments by payment date in the period; amounts owed are as of today. "
                     "Sold / remaining credit stock is counted per delivery (batch) from recorded sales, at the invoiced cost (excl. GST)."}


# ------------------------------------------------------------------------------------------------- receipts / vouchers

def paid_from(method: str) -> str:
    return "Cash in Hand" if method == "cash" else "Bank Account"


def receipts(db: Session, search: str = "", vendor_id: int | None = None, date_from: date | None = None, date_to: date | None = None) -> list[dict]:
    """Every supplier payment is its payment receipt / acknowledgement (number SPAY-#####)."""
    q = db.query(SP, V.company_name, models.User.email).join(V, V.id == SP.vendor_id).outerjoin(models.User, models.User.id == SP.created_by)
    if vendor_id:
        q = q.filter(SP.vendor_id == vendor_id)
    if date_from:
        q = q.filter(SP.payment_date >= date_from)
    if date_to:
        q = q.filter(SP.payment_date <= date_to)
    term = search.strip()
    if term:
        num = term.upper().removeprefix("SPAY-").removeprefix("PAY-").lstrip("0")
        conds = [V.company_name.ilike(f"%{term}%"), SP.reference.ilike(f"%{term}%"),
                 SP.id.in_(db.query(SPA.payment_id).join(PI, PI.id == SPA.invoice_id).filter(PI.invoice_number.ilike(f"%{term}%")))]
        if num.isdigit():
            conds.append(SP.id == int(num))
        q = q.filter(or_(*conds))
    out = []
    for p, vname, who in q.order_by(SP.payment_date.desc(), SP.id.desc()).limit(500):
        x = vendors.serialize_payment(db, p)
        x.update({"receipt_number": x["ref"], "voucher_number": f"PAY-{p.id:05d}", "vendor": vname, "paid_from": paid_from(p.method),
                  "created_by": who, "created_at": p.created_at.isoformat()})
        out.append(x)
    return out


def vouchers(db: Session, kind: str | None = None, search: str = "", vendor_id: int | None = None, date_from: date | None = None,
             date_to: date | None = None) -> list[dict]:
    """The voucher register, one numbered voucher per posted document, with the accounts it debits and credits:
      Purchase voucher (PV-)  a purchase invoice   Dr Inventory / Goods received not invoiced, Input GST   Cr Supplier Payables
      Payment voucher (PAY-)  a supplier payment   Dr Supplier Payables                                     Cr Cash / Bank
      Journal voucher (JV-)   a manual journal entry (Accounts > Ledger), with its own accounts.
    Cancelled invoices and voided payments stay listed with their reversal."""
    E = models.JournalEntry
    rows = []
    def in_range(d: date) -> bool:
        return (not date_from or d >= date_from) and (not date_to or d <= date_to)
    term = search.strip().lower()
    users = dict(db.query(models.User.id, models.User.email).all())
    if kind in (None, "purchase"):
        for inv, vname in _invoice_query(db, None, vendor_id, date_from, date_to, include_cancelled=True):
            je = db.query(E.id).filter(E.source_key == f"purchase_invoice:{inv.id}:post").scalar()
            rows.append({"voucher_number": f"PV-{inv.id:05d}", "type": "purchase", "type_label": f"Purchase voucher ({inv.purchase_type})",
                         "date": inv.invoice_date.isoformat(), "vendor_id": inv.vendor_id, "vendor": vname, "reference": inv.invoice_number,
                         "debit": "Inventory, Input GST", "credit": "Supplier Payables", "amount": float(inv.total),
                         "narration": f"{inv.purchase_type.title()} purchase, invoice {inv.invoice_number}",
                         "status": "reversed" if inv.status == "cancelled" else "posted", "journal": f"JE-{je:06d}" if je else None,
                         "created_by": users.get(inv.created_by)})
    if kind in (None, "payment"):
        for p in receipts(db, "", vendor_id, date_from, date_to):
            je = db.query(E.id).filter(E.source_key == f"supplier_payment:{p['id']}:post").scalar()
            rows.append({"voucher_number": p["voucher_number"], "type": "payment", "type_label": "Payment voucher", "date": p["payment_date"],
                         "vendor_id": p["vendor_id"], "vendor": p["vendor"], "reference": ", ".join(a["invoice_number"] for a in p["allocations"]),
                         "debit": "Supplier Payables", "credit": p["paid_from"], "amount": p["amount"],
                         "narration": f"Paid by {p['method']}" + (f" ({p['reference']})" if p["reference"] else ""),
                         "status": "reversed" if p["voided"] else "posted", "journal": f"JE-{je:06d}" if je else None, "created_by": p["created_by"]})
    if kind in (None, "journal") and not vendor_id:
        from app.services import ledger as gl
        for e in db.query(E).filter(E.source_type == "manual", E.status == "posted").order_by(E.entry_date.desc(), E.id.desc()):
            if not in_range(e.entry_date):
                continue
            x = gl.serialize_entry(db, e)
            rows.append({"voucher_number": f"JV-{e.id:06d}", "type": "journal", "type_label": "Journal voucher", "date": x["date"], "vendor_id": None,
                         "vendor": None, "reference": x["ref"], "debit": ", ".join(ln["account"] for ln in x["lines"] if ln["debit"]),
                         "credit": ", ".join(ln["account"] for ln in x["lines"] if ln["credit"]), "amount": x["total"], "narration": e.description,
                         "status": "reversed" if e.reversed_by_id else "posted", "journal": x["ref"], "created_by": users.get(e.created_by)})
    if term:
        rows = [r for r in rows if any(term in str(r.get(k) or "").lower() for k in ("voucher_number", "vendor", "reference", "narration"))]
    return sorted(rows, key=lambda r: (r["date"], r["voucher_number"]), reverse=True)

