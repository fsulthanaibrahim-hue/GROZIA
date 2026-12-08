"""Journal entries for GROZIA's business records (called in the same transaction as the record, so both are saved or
neither is). Each event has a unique source_key: posting it again does nothing.

  bill:{id}:sale        sale on a paid bill      Dr Cash / UPI Clearing / Card Clearing (per payment, split bills split)
                                                 Cr GST Payable (GST in the bill lines)   Cr Sales Revenue (the rest)
                        Revenue is recorded net of discounts (the bill total); discounts are reported from the bills.
  bill:{id}:cogs        cost of the goods sold   Dr Cost of Goods Sold  Cr Inventory  (quantity x the purchase cost recorded
                                                 on the bill line at the time of sale; lines without a cost are not posted
                                                 and are listed as missing costs, never guessed)
                        A credit sale debits Customer Receivables for the part on account (bills.credit_amount).
  bill cancelled        both entries reversed on the cancellation date
  customer_receipt:{id}:post  payment from a customer on account
                                                 Dr Cash / UPI Clearing / Card Clearing / Bank  Cr Customer Receivables
                        (a void reverses it)
  refund:{id}:paid      refund handed over       Dr Sales Returns (refund less its GST)  Dr GST Payable (the refund's GST)
                                                 Cr Cash / UPI / Card Clearing (refund method)
  refund:{id}:restock   unopened item back       Dr Inventory  Cr Cost of Goods Sold (its recorded cost)
  expense:{id}:post:N   operating expense paid   Dr the category's expense account  Cr Cash in Hand (cash) / Bank Account
                        (bank, UPI, card). An edit reverses the current posting and posts the new figures; a void reverses it.
  cash_movement:{id}    cash put in / taken out  in: Dr Cash  Cr Owner Capital     out: Dr Owner Drawings  Cr Cash
                        (a void reverses it; a movement that was really a bank deposit can be reclassified with a
                        manual entry)
  stock_movement:{id}:receipt  goods received with a purchase cost
                                                 Dr Inventory  Cr Goods Received Not Invoiced (cleared by the supplier
                                                 invoice once purchasing is recorded)

Dates are shop business dates (IST)."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app import models
from app.core.config import IST
from app.services import costing, ledger

PAY_ACCOUNT = {"cash": "cash", "upi": "upi_clearing", "card": "card_clearing"}
EXPENSE_PAY_ACCOUNT = {"cash": "cash", "bank": "bank", "upi": "bank", "card": "bank"}
EXPENSE_ACCOUNT = {"rent": "exp_rent", "salaries": "exp_salaries", "utilities": "exp_utilities", "transport": "exp_transport",
                   "maintenance": "exp_maintenance", "marketing": "exp_marketing", "supplies": "exp_supplies",
                   "bank_charges": "exp_bank_charges", "taxes_fees": "exp_taxes_fees", "other": "exp_other"}
D0 = Decimal("0")


def ist_date(dt: datetime) -> date:
    return dt.astimezone(IST).date()


def bill_number(bid: int) -> str:
    return f"GZ-{bid}"


# ------------------------------------------------------------------------------------------------------------ sales

def bill_sale(db: Session, bill: models.Bill, actor_id: int | None, historical: bool = False) -> None:
    credit = ledger.money(bill.credit_amount or 0)
    pays = [(p.method, ledger.money(p.amount)) for p in bill.payments]
    if not pays and not credit:  # bills from before itemised payments
        pays = [(bill.payment_method, ledger.money(bill.total))]
    tax = ledger.money(sum((i.tax_amount or D0) for i in bill.items))
    total = ledger.money(bill.total)
    when = ist_date(bill.created_at)
    lines = [(PAY_ACCOUNT[m], amt, D0, f"{m.upper()} received") for m, amt in pays]
    if credit > 0:  # sold on account: the customer owes it (cleared by their receipts)
        lines.append(("receivables", credit, D0, f"On account: {bill.customer.name if bill.customer else 'customer'}, due {bill.due_date}"))
    lines += [("gst_payable", D0, tax, "GST collected"), ("sales", D0, total - tax, "Sales (net of discounts)")]
    if total > 0:   # a bill discounted to ₹0 takes no money: there is no sale to record (its cost of goods still is)
        ledger.post(db, entry_date=when, description=f"Sale {bill_number(bill.id)}", source_type="bill", source_id=bill.id,
                    lines=lines, source_key=f"bill:{bill.id}:sale", actor_id=actor_id, historical=historical)
    cost = ledger.money(sum((c for c in map(costing.line_cost, bill.items) if c is not None), D0))
    if cost > 0:
        ledger.post(db, entry_date=when, description=f"Cost of goods sold, {bill_number(bill.id)}", source_type="bill",
                    source_id=bill.id, lines=[("cogs", cost, D0), ("inventory", D0, cost)], source_key=f"bill:{bill.id}:cogs",
                    actor_id=actor_id, historical=historical)


def bill_cancelled(db: Session, bill: models.Bill, actor_id: int | None, historical: bool = False) -> None:
    on = ist_date(bill.cancelled_at)
    for event in ("sale", "cogs"):
        e = db.query(models.JournalEntry).filter(models.JournalEntry.source_key == f"bill:{bill.id}:{event}").first()
        if e is not None:
            ledger.reverse(db, e, on=on, reason=f"bill {bill_number(bill.id)} cancelled", actor_id=actor_id,
                           source_key=f"bill:{bill.id}:cancel:{event}")


def customer_receipt(db: Session, r: models.CustomerReceipt, c: models.Customer, actor_id: int | None) -> None:
    from app.services.customer_accounts import RECEIPT_PAY_ACCOUNT, receipt_number
    amt = ledger.money(r.amount)
    ledger.post(db, entry_date=r.receipt_date, description=f"Receipt {receipt_number(r.id)} from {c.name}" + (f" ({r.reference})" if r.reference else ""),
                source_type="customer_receipt", source_id=r.id,
                lines=[(RECEIPT_PAY_ACCOUNT[r.method], amt, D0, f"Received by {r.method.upper()}"), ("receivables", D0, amt, c.name)],
                source_key=f"customer_receipt:{r.id}:post", actor_id=actor_id)


def customer_receipt_voided(db: Session, r: models.CustomerReceipt, actor_id: int | None) -> None:
    from app.services.customer_accounts import receipt_number
    e = db.query(models.JournalEntry).filter(models.JournalEntry.source_key == f"customer_receipt:{r.id}:post").first()
    if e is not None:
        ledger.reverse(db, e, on=ist_date(r.voided_at), reason=f"{receipt_number(r.id)} voided: {r.void_reason}",
                       actor_id=actor_id, source_key=f"customer_receipt:{r.id}:void")


# ---------------------------------------------------------------------------------------------------------- refunds

def refund_paid(db: Session, r: models.ReturnRequest, actor_id: int | None, historical: bool = False) -> None:
    amount, tax = ledger.money(r.refund_amount), ledger.money(r.refund_tax)
    when = ist_date(r.refunded_at)
    num = f"RR-{r.id:06d}"
    ledger.post(db, entry_date=when, description=f"Refund {num} on {bill_number(r.bill_id)}", source_type="refund", source_id=r.id,
                lines=[("sales_returns", amount - tax, D0, "Goods returned"), ("gst_payable", tax, D0, "GST on the refund"),
                       (PAY_ACCOUNT[r.refund_method or "cash"], D0, amount, f"Refund paid by {(r.refund_method or 'cash').upper()}")],
                source_key=f"refund:{r.id}:paid", actor_id=actor_id, historical=historical)
    if r.item_condition in models.RESTOCKABLE_CONDITIONS:
        item = db.get(models.BillItem, r.bill_item_id)
        cost = costing.returned_cost(item, r.quantity) if item is not None else None
        if cost is not None:
            if cost > 0:
                ledger.post(db, entry_date=when, description=f"{num}: unopened item back in stock", source_type="refund",
                            source_id=r.id, lines=[("inventory", cost, D0), ("cogs", D0, cost)],
                            source_key=f"refund:{r.id}:restock", actor_id=actor_id, historical=historical)


# --------------------------------------------------------------------------------------------------------- expenses

def _expense_lines(e: models.Expense):
    amt = ledger.money(e.amount)
    return [(EXPENSE_ACCOUNT.get(e.category, "exp_other"), amt, D0, e.description[:300]),
            (EXPENSE_PAY_ACCOUNT.get(e.payment_mode, "bank"), D0, amt, f"Paid by {e.payment_mode}")]


def expense_posted(db: Session, e: models.Expense, actor_id: int | None, historical: bool = False) -> None:
    n = db.query(models.JournalEntry).filter(models.JournalEntry.source_type == "expense", models.JournalEntry.source_id == e.id,
                                             models.JournalEntry.reverses_id.is_(None)).count() + 1
    ledger.post(db, entry_date=e.expense_date, description=f"Expense: {e.description}"[:300], source_type="expense",
                source_id=e.id, lines=_expense_lines(e), source_key=f"expense:{e.id}:post:{n}", actor_id=actor_id,
                historical=historical)


def expense_reversed(db: Session, e: models.Expense, on: date, reason: str, actor_id: int | None) -> None:
    current = ledger.active_entry(db, "expense", e.id, "post")
    if current is not None:
        ledger.reverse(db, current, on=on, reason=reason, actor_id=actor_id)


# ---------------------------------------------------------------------------------------------------- cash movements

def cash_movement(db: Session, m: models.CashMovement, actor_id: int | None, historical: bool = False) -> None:
    amt = ledger.money(m.amount)
    lines = ([("cash", amt, D0, m.reason), ("capital", D0, amt, "Cash put into the till")] if m.direction == "in"
             else [("drawings", amt, D0, m.reason), ("cash", D0, amt, "Cash taken out of the till")])
    ledger.post(db, entry_date=m.movement_date, description=f"Cash {'in' if m.direction == 'in' else 'out'}: {m.reason}"[:300],
                source_type="cash_movement", source_id=m.id, lines=lines, source_key=f"cash_movement:{m.id}:post",
                actor_id=actor_id, historical=historical)


def cash_movement_voided(db: Session, m: models.CashMovement, on: date, actor_id: int | None) -> None:
    e = db.query(models.JournalEntry).filter(models.JournalEntry.source_key == f"cash_movement:{m.id}:post").first()
    if e is not None and e.reversed_by_id is None:
        ledger.reverse(db, e, on=on, reason=f"cash entry voided: {m.void_reason or ''}", actor_id=actor_id)


# ---------------------------------------------------------------------------------------------------- goods received

def goods_received(db: Session, mv: models.StockMovement, batch: models.StockBatch | None, product: models.Product,
                   actor_id: int | None, historical: bool = False) -> None:
    if batch is None or batch.unit_cost is None or mv.quantity_change <= 0:
        return
    value = ledger.money(batch.unit_cost * mv.quantity_change)
    if value <= 0:
        return
    where = "Godown" if mv.location_id == models.GODOWN_ID else "Store"
    ledger.post(db, entry_date=ist_date(mv.created_at), description=f"Goods received: {product.name} × {mv.quantity_change} ({where})",
                source_type="stock_receipt", source_id=mv.id,
                lines=[("inventory", value, D0, f"Batch {batch.batch_number}"),
                       ("grni", D0, value, batch.supplier_reference or "Supplier invoice to be recorded")],
                source_key=f"stock_movement:{mv.id}:receipt", actor_id=actor_id, historical=historical)


# ----------------------------------------------------------------------------------------- history (Owner, preview)

def post_history(db: Session, actor_id: int | None) -> dict:
    """Post the records made before the ledger existed (or any record still without its entry), each from its own
    source record, dated on its own date and marked historical. Idempotent (source keys). The caller decides whether to
    commit (post) or roll back (preview). Records that cannot be posted (closed period) are listed, never forced."""
    stats = {k: {"records": 0, "entries": 0} for k in ("bills", "cancellations", "refunds", "expenses", "expense_voids",
                                                        "cash_movements", "cash_voids", "goods_received")}
    problems: list[str] = []
    E = models.JournalEntry

    def run(kind: str, label: str, fn) -> None:
        before = db.query(E.id).count()
        sp = db.begin_nested()
        try:
            fn()
            sp.commit()
        except Exception as exc:  # noqa: BLE001 - reported per record, nothing forced
            sp.rollback()
            problems.append(f"{label}: {getattr(exc, 'detail', exc)}")
            return
        made = db.query(E.id).count() - before
        if made:
            stats[kind]["records"] += 1
            stats[kind]["entries"] += made

    B = models.Bill
    for b in db.query(B).filter(B.payment_status.in_(("paid", "cancelled"))).order_by(B.id):
        run("bills", bill_number(b.id), lambda b=b: bill_sale(db, b, actor_id, historical=True))
        if b.payment_status == "cancelled" and b.cancelled_at is not None:
            run("cancellations", f"{bill_number(b.id)} cancellation", lambda b=b: bill_cancelled(db, b, actor_id, historical=True))
    R = models.ReturnRequest
    for r in db.query(R).filter(R.status == "completed", R.refunded_at.isnot(None)).order_by(R.id):
        run("refunds", f"RR-{r.id:06d}", lambda r=r: refund_paid(db, r, actor_id, historical=True))
    X = models.Expense
    for e in db.query(X).order_by(X.id):
        if ledger.active_entry(db, "expense", e.id, "post") is None and not db.query(E.id).filter(E.source_type == "expense", E.source_id == e.id).first():
            run("expenses", f"Expense #{e.id}", lambda e=e: expense_posted(db, e, actor_id, historical=True))
            if e.voided_at is not None:
                run("expense_voids", f"Expense #{e.id} void",
                    lambda e=e: expense_reversed(db, e, ist_date(e.voided_at), f"voided: {e.void_reason or ''}", actor_id))
    C = models.CashMovement
    for m in db.query(C).order_by(C.id):
        run("cash_movements", f"Cash entry #{m.id}", lambda m=m: cash_movement(db, m, actor_id, historical=True))
        if m.voided_at is not None:
            run("cash_voids", f"Cash entry #{m.id} void", lambda m=m: cash_movement_voided(db, m, ist_date(m.voided_at), actor_id))
    M, SB = models.StockMovement, models.StockBatch
    for mv, b, p in (db.query(M, SB, models.Product).join(SB, SB.movement_id == M.id).join(models.Product, models.Product.id == M.product_id)
                     .filter(M.movement_type == "received").order_by(M.id)):
        run("goods_received", f"Goods received #{mv.id}", lambda mv=mv, b=b, p=p: goods_received(db, mv, b, p, actor_id, historical=True))
    I = models.BillItem
    missing_cost = (db.query(I).join(B, B.id == I.bill_id).filter(B.payment_status == "paid", costing.LINE_COST.is_(None)).count())
    return {"stats": stats, "entries": sum(v["entries"] for v in stats.values()), "problems": problems,
            "bill_lines_without_cost": missing_cost}


# ---------------------------------------------------------------------------------------------- vendors & damage

SUPPLIER_PAY_ACCOUNT = {"cash": "cash"}   # bank, UPI, card and cheque payments leave the bank account


def vendor_opening(db: Session, v: models.Vendor, actor_id: int | None) -> None:
    """Money already owed to a vendor when it was added (Owner-only): Dr Opening Balance Equity  Cr Supplier Payables."""
    amt = ledger.money(v.opening_balance)
    if amt > 0:
        ledger.post(db, entry_date=ist_date(v.created_at), description=f"Opening balance owed to {v.company_name}", source_type="vendor",
                    source_id=v.id, lines=[("opening_balance", amt, D0), ("payables", D0, amt, v.company_name)],
                    source_key=f"vendor:{v.id}:opening", actor_id=actor_id)


def purchase_invoice(db: Session, inv: models.PurchaseInvoice, actor_id: int | None) -> None:
    """The goods were already put into Inventory at their delivery cost (Cr Goods Received Not Invoiced). The invoice
    clears that, books any difference between invoiced and delivery cost to Inventory, the input GST, and the payable:
      Dr Goods Received Not Invoiced (delivery cost)  Dr/Cr Inventory (difference)  Dr Input GST  Cr Supplier Payables."""
    received = D0
    for ln in db.query(models.PurchaseInvoiceLine).filter_by(invoice_id=inv.id):
        b = db.get(models.StockBatch, ln.batch_id)
        if b.unit_cost is not None:
            received += ledger.money(b.unit_cost * ln.quantity)
    taxable, tax, total = ledger.money(inv.taxable_total), ledger.money(inv.tax_total), ledger.money(inv.total)
    diff = taxable - received
    vendor = db.get(models.Vendor, inv.vendor_id)
    if inv.tax_treatment == "intra_state":
        gst_lines = [("input_gst", ledger.money(inv.cgst), D0, "Input CGST"), ("input_gst", ledger.money(inv.sgst), D0, "Input SGST")]
    elif inv.tax_treatment == "inter_state":
        gst_lines = [("input_gst", ledger.money(inv.igst), D0, "Input IGST")]
    else:
        gst_lines = [("input_gst", tax, D0, "Input GST (CGST/SGST or IGST not determined: a GSTIN is missing)")]
    lines = [("grni", received, D0, "Goods received, now invoiced"),
             ("inventory", diff if diff > 0 else D0, -diff if diff < 0 else D0, "Invoiced cost differs from delivery cost"),
             *gst_lines, ("payables", D0, total, vendor.company_name)]
    ledger.post(db, entry_date=inv.invoice_date, description=f"Purchase invoice {inv.invoice_number}, {vendor.company_name}",
                source_type="purchase_invoice", source_id=inv.id, lines=lines, source_key=f"purchase_invoice:{inv.id}:post", actor_id=actor_id)


def purchase_invoice_cancelled(db: Session, inv: models.PurchaseInvoice, actor_id: int | None) -> None:
    e = db.query(models.JournalEntry).filter(models.JournalEntry.source_key == f"purchase_invoice:{inv.id}:post").first()
    if e is not None:
        ledger.reverse(db, e, on=ist_date(inv.cancelled_at), reason=f"invoice {inv.invoice_number} cancelled: {inv.cancel_reason}",
                       actor_id=actor_id, source_key=f"purchase_invoice:{inv.id}:cancel")


def supplier_payment_voided(db: Session, p: models.SupplierPayment, actor_id: int | None) -> None:
    e = db.query(models.JournalEntry).filter(models.JournalEntry.source_key == f"supplier_payment:{p.id}:post").first()
    if e is not None:
        ledger.reverse(db, e, on=ist_date(p.voided_at), reason=f"payment SPAY-{p.id:05d} voided: {p.void_reason}",
                       actor_id=actor_id, source_key=f"supplier_payment:{p.id}:void")


def supplier_payment(db: Session, p: models.SupplierPayment, v: models.Vendor, actor_id: int | None) -> None:
    amt = ledger.money(p.amount)
    ledger.post(db, entry_date=p.payment_date, description=f"Payment to {v.company_name}" + (f" ({p.reference})" if p.reference else ""),
                source_type="supplier_payment", source_id=p.id,
                lines=[("payables", amt, D0, v.company_name), (SUPPLIER_PAY_ACCOUNT.get(p.method, "bank"), D0, amt, f"Paid by {p.method}")],
                source_key=f"supplier_payment:{p.id}:post", actor_id=actor_id)


def ledger_today() -> date:
    from app.services import finance
    return finance.today_ist()
