"""Books vs records: every figure the ledger holds, set against the same figure computed from the business records the
pages show (bills, refunds, stock batches, supplier invoices and payments, expenses, damage), with the reason for any
difference. Nothing here changes data: it is the check that the pages and the accounts tell the same story.

A difference is never hidden or forced to zero. Each section lists what explains it, from the records themselves:
records made before the ledger existed and not yet posted (Accounts > Ledger > Post history), stock without a recorded
purchase cost (not in the ledger's Inventory at all), and sales whose cost was taken from a product-wide figure while the
batch they came from has no cost.
"""
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import costing, damage, inventory_views, vendors
from app.services.customer_accounts import totals as customer_totals
from app.services.finance import money

ZERO = Decimal("0")
E, L, A = models.JournalEntry, models.JournalLine, models.LedgerAccount


def _balance(db: Session, *keys: str) -> Decimal:
    """Debit minus credit of posted lines on these accounts (all dates)."""
    v = (db.query(func.coalesce(func.sum(L.debit - L.credit), 0)).join(E, E.id == L.entry_id).join(A, A.id == L.account_id)
         .filter(E.status == "posted", A.system_key.in_(keys)).scalar())
    return money(v)


def _posted(db: Session, source_type: str) -> set[int]:
    return {i for (i,) in db.query(E.source_id).filter(E.source_type == source_type, E.status == "posted").distinct()}


def _section(key: str, title: str, records: Decimal, ledger: Decimal, explained: list[dict], note: str = "") -> dict:
    diff = money(records - ledger)
    rest = money(diff - sum((Decimal(str(x["amount"])) for x in explained), ZERO))
    return {"key": key, "title": title, "records": float(records), "ledger": float(ledger), "difference": float(diff),
            "matches": diff == 0, "explained": explained, "unexplained": float(rest), "note": note}


def run(db: Session) -> dict:
    B, I, R, X = models.Bill, models.BillItem, models.ReturnRequest, models.Expense
    sections = []

    # ---- sales revenue: paid bills (net of the GST in them) vs Sales Revenue
    bills = db.query(B).filter(B.payment_status == "paid").all()
    tax = dict(db.query(I.bill_id, func.coalesce(func.sum(I.tax_amount), 0)).group_by(I.bill_id).all())
    posted_bills = _posted(db, "bill")
    net = {b.id: money(b.total) - money(tax.get(b.id, 0)) for b in bills}
    unposted = [b for b in bills if b.id not in posted_bills and money(b.total) > 0]
    sections.append(_section(
        "sales", "Sales revenue (paid bills, excluding GST)", sum(net.values(), ZERO), -_balance(db, "sales"),
        [{"label": f"{len(unposted)} bill(s) from before the ledger, not posted yet", "amount": float(sum((net[b.id] for b in unposted), ZERO)),
          "action": "post_history"}] if unposted else []))

    # ---- refunds paid vs Sales Returns
    refunds = db.query(R).filter(R.status == "completed", R.refunded_at.isnot(None)).all()
    posted_ref = _posted(db, "refund")
    rnet = {r.id: money(r.refund_amount) - money(r.refund_tax or 0) for r in refunds}
    unposted_r = [r for r in refunds if r.id not in posted_ref]
    sections.append(_section(
        "refunds", "Refunds paid (excluding GST)", sum(rnet.values(), ZERO), _balance(db, "sales_returns"),
        [{"label": f"{len(unposted_r)} refund(s) from before the ledger, not posted yet", "amount": float(sum((rnet[r.id] for r in unposted_r), ZERO)),
          "action": "post_history"}] if unposted_r else []))

    # ---- expenses (not voided) vs the expense accounts
    exp_keys = [k for (k,) in db.query(A.system_key).filter(A.system_key.like("exp_%"))]
    live = db.query(X).filter(X.voided_at.is_(None)).all()
    posted_x = {i for (i,) in db.query(E.source_id).filter(E.source_type == "expense", E.status == "posted", E.reverses_id.is_(None),
                                                         E.reversed_by_id.is_(None)).distinct()}
    unposted_x = [x for x in live if x.id not in posted_x]
    sections.append(_section(
        "expenses", "Expenses (not voided)", sum((money(x.amount) for x in live), ZERO), _balance(db, *exp_keys),
        [{"label": f"{len(unposted_x)} expense(s) from before the ledger, not posted yet", "amount": float(sum((money(x.amount) for x in unposted_x), ZERO)),
          "action": "post_history"}] if unposted_x else []))

    # ---- inventory: stock valuation (both locations, batch costs) vs Inventory
    units_without_cost, value = 0, ZERO
    for loc in (models.STORE_ID, models.GODOWN_ID):
        for v in inventory_views.valuation(db, loc).values():
            value += Decimal(str(v["value"]))
            units_without_cost += v["units_without_cost"]
    value = money(value)
    # sales posted at a product-wide cost while the batch they took units from has no cost: those units never entered the
    # ledger's Inventory (their delivery had no cost to post), yet their cost left it
    Al, M, SB = models.BatchAllocation, models.StockMovement, models.StockBatch
    legacy = ZERO
    rows = (db.query(I).join(M, (M.bill_id == I.bill_id) & (M.product_id == I.product_id) & (M.movement_type == "sale"))
            .join(Al, Al.movement_id == M.id).join(SB, SB.id == Al.batch_id)
            .filter(SB.unit_cost.is_(None), I.bill_id.in_(posted_bills or {-1})).distinct().all())
    for item in rows:
        c = costing.line_cost(item)
        if c is not None:
            legacy += c
    explained = []
    if legacy:
        explained.append({"label": "Cost of goods sold posted for units whose batch has no purchase cost (their delivery was never "
                                   "in the ledger). Recording those batches' costs posts the deliveries and corrects this.",
                          "amount": float(legacy), "action": "record_costs"})
    sections.append(_section(
        "inventory", "Inventory value (stock valuation at purchase cost)", value, _balance(db, "inventory"), explained,
        note=(f"{units_without_cost} unit(s) in stock have no purchase cost: they are in neither figure until "
              "their cost is recorded." if units_without_cost else "")))

    # ---- supplier payables: vendor balances vs Supplier Payables
    owed = sum((money(vendors.summary(db, v)["outstanding"]) for v in db.query(models.Vendor).all()), ZERO)
    sections.append(_section("payables", "Owed to suppliers (vendor balances)", owed, -_balance(db, "payables"), []))

    # ---- customer credit: open bills vs Receivables
    due = sum((money(customer_totals(db, c)["outstanding"]) for c in db.query(models.Customer).all()), ZERO)
    sections.append(_section("receivables", "Owed by customers (credit bills)", due, _balance(db, "receivables"), []))

    # ---- damage: net loss vs Inventory Write-offs
    t = damage.totals(db)
    sections.append(_section("write_off", "Damage & loss (net of confirmed recovery)", money(t["net_loss_total"]), _balance(db, "write_off"),
                             [], note=(f"{t['approved_missing_cost']} approved report(s) have no purchase cost yet."
                                       if t.get("approved_missing_cost") else "")))

    # ---- stock quantities: on hand vs the movement history, batches never above on hand
    stock = stock_checks(db)
    cash = _balance(db, "cash")
    return {"sections": sections, "stock": stock,
            "all_match": all(s["matches"] for s in sections) and not stock["problems"],
            "cash_in_hand_ledger": float(cash),
            "cash_note": ("The ledger's cash is below zero: cash that was already in the till when the ledger started was never "
                          "recorded. Record it as a cash-in entry (Accounts > Cash)." if cash < 0 else "")}


def stock_checks(db: Session) -> dict:
    """Per product and location: the on-hand quantity equals the last movement's quantity_after, and batches never hold
    more than is on hand."""
    M, SB, P, LS = models.StockMovement, models.StockBatch, models.Product, models.LocationStock
    last = {}
    for pid, loc, after in (db.query(M.product_id, func.coalesce(M.location_id, models.STORE_ID), M.quantity_after)
                            .order_by(M.id)):
        last[(pid, loc)] = after
    on_hand = {(p.id, models.STORE_ID): p.stock_quantity for p in db.query(P)}
    on_hand.update({(r.product_id, r.location_id): r.quantity for r in db.query(LS)})
    batched = {(pid, loc): int(n) for pid, loc, n in db.query(SB.product_id, SB.location_id, func.sum(SB.remaining_quantity))
               .group_by(SB.product_id, SB.location_id)}
    names = dict(db.query(P.id, P.name))
    problems = []
    for (pid, loc), after in last.items():
        held = on_hand.get((pid, loc), 0 if loc != models.STORE_ID else None)
        if after != held:
            problems.append(f"{names.get(pid)} ({'Store' if loc == models.STORE_ID else 'Godown'}): {held} on hand, history says {after}")
    for (pid, loc), n in batched.items():
        held = on_hand.get((pid, loc)) or 0
        if n > held:
            problems.append(f"{names.get(pid)} ({'Store' if loc == models.STORE_ID else 'Godown'}): batches hold {n}, only {held} on hand")
    return {"checked": len(last), "problems": problems}
