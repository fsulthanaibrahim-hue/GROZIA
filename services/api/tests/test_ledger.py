"""Double-entry ledger: balanced posting rules, immutability (database guard), reversals, automatic entries for sales
(cash / UPI / card / split, GST, COGS), cancellations, refunds, expenses (edit / void), cash movements and goods
received, exactly-once posting, the statements reconciling with the Accounts figures, closed periods, posting older
records (preview / Owner-only), and access."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import models
from app.services import finance, ledger, postings

TODAY = finance.today_ist()
LAST_MONTH = TODAY.replace(day=1) - timedelta(days=1)


@pytest.fixture
def shop(db, login):
    milk = models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5, cost_price=50)
    rice = models.Product(name="Rice 5kg", category="Grocery", price=549, gst_rate=18, cost_price=480)
    bread = models.Product(name="Bread", category="Bakery", price=45)
    db.add_all([milk, rice, bread])
    db.commit()
    cashier, acc, owner = login("cashier"), login("accountant"), login("owner")

    def bill(items, method="cash", **extra):
        r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya",
                                                       "items": items, **({"payment_method": method} if method else {}), **extra})
        assert r.status_code == 200, r.text
        return r.json()["bill"]

    return {"cashier": cashier, "acc": acc, "owner": owner, "bill": bill, "milk": milk, "rice": rice, "bread": bread}


def by_key(db, key):
    e = db.query(models.JournalEntry).filter_by(source_key=key).one()
    acc = {a.id: a.system_key for a in db.query(models.LedgerAccount)}
    return {(acc[ln.account_id], float(ln.debit), float(ln.credit)) for ln in db.query(models.JournalLine).filter_by(entry_id=e.id)}


def acct(db, key):
    ledger.ensure_chart(db)
    db.commit()
    return db.query(models.LedgerAccount).filter_by(system_key=key).one().id


# ----------------------------------------------------------------------------------------------- posting rules

def test_manual_entries_must_balance_and_cannot_be_edited(shop, db):
    acc = shop["acc"]
    cash, capital = acct(db, "cash"), acct(db, "capital")
    good = {"entry_date": str(TODAY), "description": "Owner brought in capital",
            "lines": [{"account_id": cash, "debit": "5000"}, {"account_id": capital, "credit": "5000"}]}
    r = acc.post("/api/ledger/journals", json=good)
    assert r.status_code == 201, r.text
    je = r.json()
    assert je["status"] == "posted" and je["total"] == 5000.0 and je["ref"] == f"JE-{je['id']:06d}"
    bad = {**good, "lines": [{"account_id": cash, "debit": "5000"}, {"account_id": capital, "credit": "4999.99"}]}
    r = acc.post("/api/ledger/journals", json=bad)
    assert r.status_code == 422 and "does not balance" in r.json()["detail"]
    assert acc.post("/api/ledger/journals", json={**good, "lines": [{"account_id": cash, "debit": "-5"}, {"account_id": capital, "credit": "-5"}]}).status_code == 422
    r = acc.post("/api/ledger/journals", json={**good, "lines": [{"account_id": cash, "debit": "5", "credit": "5"}, {"account_id": capital, "credit": "0"}]})
    assert r.status_code == 422
    heading = db.query(models.LedgerAccount).filter_by(code="1000").one().id
    assert acc.post("/api/ledger/journals", json={**good, "lines": [{"account_id": heading, "debit": "5"}, {"account_id": capital, "credit": "5"}]}).status_code == 422
    # the database refuses edits and deletes of a posted entry, even bypassing the API
    for sql in (f"UPDATE journal_lines SET debit = 1 WHERE entry_id = {je['id']}", f"DELETE FROM journal_entries WHERE id = {je['id']}",
                f"UPDATE journal_entries SET description = 'x' WHERE id = {je['id']}"):
        with pytest.raises(Exception):
            db.execute(text(sql))
            db.flush()
        db.rollback()
    # corrected by reversal (once)
    r = acc.post(f"/api/ledger/journals/{je['id']}/reverse", json={"reason": "Entered twice"})
    assert r.status_code == 201 and r.json()["reverses"] == je["ref"]
    assert {(ln["debit"], ln["credit"]) for ln in r.json()["lines"]} == {(0.0, 5000.0), (5000.0, 0.0)}
    assert acc.post(f"/api/ledger/journals/{je['id']}/reverse", json={"reason": "again"}).status_code == 409
    tb = acc.get("/api/ledger/trial-balance").json()
    assert tb["balanced"] and tb["total_debit"] == tb["total_credit"] == 0.0


# ------------------------------------------------------------------------------------------------- sales & COGS

def test_sales_by_payment_method_with_gst_and_cogs(shop, db):
    b = shop["bill"]
    cash = b([{"product_id": shop["milk"].id, "quantity": 2}], amount_tendered=200)            # 125.00 incl 5% GST
    upi = b([{"product_id": shop["bread"].id, "quantity": 2}], method="upi")                  # 90.00, no GST, no cost
    card = b([{"product_id": shop["rice"].id, "quantity": 1}], method="card")                 # 549.00 incl 18%
    split = b([{"product_id": shop["milk"].id, "quantity": 1}], method=None,
              payments=[{"method": "cash", "amount": 40, "tendered": 40}, {"method": "upi", "amount": 22.5}])
    assert by_key(db, f"bill:{cash['id']}:sale") == {("cash", 125.0, 0.0), ("gst_payable", 0.0, 5.95), ("sales", 0.0, 119.05)}
    assert by_key(db, f"bill:{cash['id']}:cogs") == {("cogs", 100.0, 0.0), ("inventory", 0.0, 100.0)}
    assert by_key(db, f"bill:{upi['id']}:sale") == {("upi_clearing", 90.0, 0.0), ("sales", 0.0, 90.0)}
    assert not db.query(models.JournalEntry).filter_by(source_key=f"bill:{upi['id']}:cogs").first()   # no cost recorded: not guessed
    assert by_key(db, f"bill:{card['id']}:sale") == {("card_clearing", 549.0, 0.0), ("gst_payable", 0.0, 83.75), ("sales", 0.0, 465.25)}
    assert by_key(db, f"bill:{split['id']}:sale") == {("cash", 40.0, 0.0), ("upi_clearing", 22.5, 0.0),
                                                      ("gst_payable", 0.0, 2.98), ("sales", 0.0, 59.52)}
    # posting the same sale again does nothing
    n = db.query(models.JournalEntry).count()
    postings.bill_sale(db, db.get(models.Bill, cash["id"]), None)
    db.commit()
    assert db.query(models.JournalEntry).count() == n


def test_ledger_reconciles_with_the_accounts_figures(shop, db, login):
    b = shop["bill"]
    b([{"product_id": shop["milk"].id, "quantity": 2, "discount": 5}, {"product_id": shop["rice"].id, "quantity": 1}],
      bill_discount=10, amount_tendered=700)
    b([{"product_id": shop["bread"].id, "quantity": 2}], method="upi")
    b([{"product_id": shop["milk"].id, "quantity": 1}], method="card")
    acc = shop["acc"]
    for e in ({"category": "rent", "description": "Shop rent", "amount": 1000, "payment_mode": "bank"},
              {"category": "supplies", "description": "Tea for staff", "amount": 100, "payment_mode": "cash"}):
        assert acc.post("/api/accounts/expenses", json={**e, "expense_date": TODAY.isoformat()}).status_code == 201
    old = acc.get("/api/accounts/pnl").json()["totals"]                     # the existing Accounts figures
    pl = acc.get("/api/ledger/pnl").json()
    assert (pl["net_revenue"], pl["cost_of_sales"], pl["gross_profit"]) == (old["net_revenue"], old["cogs"], old["gross_profit"]) == (720.4, 630.0, 90.4)
    assert (pl["operating_expenses"], pl["net_profit"]) == (1100.0, -1009.6) == (old["operating_expenses"], old["net_profit"])
    assert pl["completeness"]["complete"] and pl["completeness"]["bill_lines_without_cost"] == 1
    bs = acc.get("/api/ledger/balance-sheet").json()
    assert bs["balanced"] and bs["current_earnings"] == -1009.6
    gst = next(r for r in bs["liabilities"] if r["code"] == "2100")
    assert gst["amount"] == old["gst_collected"] == 91.1                     # GST is owed, never income
    cash = next(r for r in bs["assets"] if r["code"] == "1010")
    assert cash["amount"] == 659.0 - 100.0                                   # cash sales less the cash expense
    assert "Inventory is negative" in " ".join(bs["warnings"])               # sold stock that was never valued
    gl = acc.get("/api/ledger/general-ledger", params={"account_id": acct(db, "cash")}).json()
    assert gl["closing_balance"] == 559.0 and [r["balance"] for r in gl["items"]][-1] == 559.0


def test_cancelled_bill_and_refund_are_reversed_in_the_ledger(shop, db, login):
    b = shop["bill"]
    gone = b([{"product_id": shop["milk"].id, "quantity": 1}], amount_tendered=100)
    r = shop["cashier"].post(f"/api/bills/{gone['id']}/cancel", json={"reason": "Customer left"})
    assert r.status_code == 200, r.text
    rev = db.query(models.JournalEntry).filter_by(source_key=f"bill:{gone['id']}:cancel:sale").one()
    orig = db.query(models.JournalEntry).filter_by(source_key=f"bill:{gone['id']}:sale").one()
    assert rev.reverses_id == orig.id and orig.reversed_by_id == rev.id
    kept = b([{"product_id": shop["milk"].id, "quantity": 2}], amount_tendered=200)
    lines = shop["cashier"].get(f"/api/returns/bills/{kept['id']}").json()["lines"]
    rid = shop["cashier"].post("/api/returns", json={"bill_id": kept["id"], "bill_item_id": lines[0]["bill_item_id"], "quantity": 1,
                                                     "reason": "not_needed", "item_condition": "resellable"}).json()["id"]
    assert shop["owner"].post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    r = shop["cashier"].post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"})
    assert r.status_code == 200, r.text
    assert by_key(db, f"refund:{rid}:paid") == {("sales_returns", 59.52, 0.0), ("gst_payable", 2.98, 0.0), ("cash", 0.0, 62.5)}
    assert by_key(db, f"refund:{rid}:restock") == {("inventory", 50.0, 0.0), ("cogs", 0.0, 50.0)}
    pl = shop["acc"].get("/api/ledger/pnl").json()
    assert (pl["sales_revenue"], pl["sales_returns"], pl["net_revenue"], pl["cost_of_sales"]) == (119.05, 59.52, 59.53, 50.0)
    assert shop["acc"].get("/api/ledger/trial-balance").json()["balanced"]


def test_expense_edit_and_void_reverse_instead_of_editing(shop, db):
    acc = shop["acc"]
    e = acc.post("/api/accounts/expenses", json={"category": "utilities", "description": "Electricity", "amount": 1200,
                                                 "payment_mode": "cash", "expense_date": str(TODAY)}).json()
    assert by_key(db, f"expense:{e['id']}:post:1") == {("exp_utilities", 1200.0, 0.0), ("cash", 0.0, 1200.0)}
    r = acc.put(f"/api/accounts/expenses/{e['id']}", json={"category": "utilities", "description": "Electricity", "amount": 1250,
                                                           "payment_mode": "bank", "expense_date": str(TODAY)})
    assert r.status_code == 200
    assert by_key(db, f"expense:{e['id']}:post:2") == {("exp_utilities", 1250.0, 0.0), ("bank", 0.0, 1250.0)}
    assert db.query(models.JournalEntry).filter_by(source_key=f"expense:{e['id']}:post:1").one().reversed_by_id is not None
    assert acc.get("/api/ledger/pnl").json()["operating_expenses"] == 1250.0
    acc.post(f"/api/accounts/expenses/{e['id']}/void", json={"reason": "Duplicate bill"})
    assert acc.get("/api/ledger/pnl").json()["operating_expenses"] == 0.0
    # cash movements
    m = acc.post("/api/accounts/cash-movements", json={"direction": "in", "amount": 2000, "reason": "Float top-up",
                                                       "movement_date": str(TODAY)}).json()
    assert by_key(db, f"cash_movement:{m['id']}:post") == {("cash", 2000.0, 0.0), ("capital", 0.0, 2000.0)}
    acc.post(f"/api/accounts/cash-movements/{m['id']}/void", json={"reason": "Typed twice"})
    bs = acc.get("/api/ledger/balance-sheet").json()
    assert bs["balanced"] and all(r["amount"] == 0 for r in bs["assets"] if r["code"] in ("1010", "1020"))


def test_goods_received_at_cost_go_to_inventory(shop, db):
    owner = shop["owner"]
    pid = shop["rice"].id
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0})
    r = owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "unit_cost": 10, "quantity": 10, "location": "godown",
                                                                "unit_cost": "455.50", "supplier_reference": "INV-77"})
    assert r.status_code == 200
    mv = db.query(models.StockMovement).filter_by(product_id=pid, movement_type="received").one()
    assert by_key(db, f"stock_movement:{mv.id}:receipt") == {("inventory", 4555.0, 0.0), ("grni", 0.0, 4555.0)}


def test_closed_periods_and_owner_only_actions(shop, db):
    acc, owner = shop["acc"], shop["owner"]
    assert acc.post(f"/api/ledger/periods/{LAST_MONTH:%Y-%m}/close").status_code == 403
    assert owner.post(f"/api/ledger/periods/{TODAY:%Y-%m}/close").status_code == 409          # the month is not over
    assert owner.post(f"/api/ledger/periods/{LAST_MONTH:%Y-%m}/close").json()["status"] == "closed"
    r = acc.post("/api/accounts/expenses", json={"category": "rent", "description": "Late rent", "amount": 500,
                                                 "payment_mode": "bank", "expense_date": str(LAST_MONTH)})
    assert r.status_code == 409 and "is closed" in r.json()["detail"]
    assert db.query(models.Expense).count() == 0                                             # nothing half-saved
    assert owner.post(f"/api/ledger/periods/{LAST_MONTH:%Y-%m}/reopen").json()["status"] == "open"
    assert db.query(models.AuditLog).filter(models.AuditLog.action.in_(("PERIOD_CLOSE", "PERIOD_REOPEN"))).count() == 2


def test_older_records_are_previewed_then_posted_by_the_owner_once(shop, db):
    # records saved before the ledger existed (no journal entries)
    e = models.Expense(expense_date=TODAY, category="rent", description="March rent", amount=Decimal("3000"), payment_mode="bank",
                       created_by=db.query(models.User.id).filter_by(email="accountant@test.local").scalar())
    db.add(e)
    db.commit()
    acc, owner = shop["acc"], shop["owner"]
    pl = acc.get("/api/ledger/pnl").json()
    assert pl["completeness"]["unposted"]["expenses"] == 1 and not pl["completeness"]["complete"]
    preview = acc.get("/api/ledger/history").json()
    assert preview["stats"]["expenses"] == {"records": 1, "entries": 1} and preview["trial_balance_after"]["balanced"]
    assert preview["can_post"] is False and db.query(models.JournalEntry).count() == 0      # a preview saves nothing
    assert acc.post("/api/ledger/history").status_code == 403
    out = owner.post("/api/ledger/history").json()
    assert out["entries"] == 1
    je = db.query(models.JournalEntry).one()
    assert je.is_historical and je.source_type == "expense" and je.source_id == e.id
    assert owner.post("/api/ledger/history").json()["entries"] == 0                         # never twice
    assert acc.get("/api/ledger/pnl").json()["completeness"]["complete"]


def test_access(shop, login):
    for c in (login("manager"), shop["cashier"]):
        who = "manager" if c is not shop["cashier"] else "cashier"
        for path in ("/api/ledger/accounts", "/api/ledger/journals", "/api/ledger/trial-balance", "/api/ledger/pnl"):
            assert c.get(path).status_code == 403, (who, path)
    chart = shop["acc"].get("/api/ledger/accounts").json()
    assert {a["code"] for a in chart} >= {"1010", "2100", "4010", "5010", "6010"}
    r = shop["acc"].post("/api/ledger/accounts", json={"code": "6095", "name": "Internet & Phone", "parent_code": "6000"})
    assert r.status_code == 201 and r.json()["type"] == "expense"
    sys_cash = next(a for a in chart if a["code"] == "1010")
    assert shop["acc"].patch(f"/api/ledger/accounts/{sys_cash['id']}", json={"is_active": False}).status_code == 409
