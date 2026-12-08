"""One source of truth: the cost of goods sold follows the batches that actually left the shelf, every page that shows
the same figure agrees, the ledger agrees with the records (GET /api/ledger/reconciliation), and each role sees only
what it may.

Sunflower Oil 1L (tests.test_vendors.world): selling price ₹180 incl. 5% GST, product purchase cost ₹140, Store
counted at 0. Every expected value is worked out by hand from the batches each test creates."""
import uuid
from decimal import Decimal

import pytest

from app import models
from app.services import finance, inventory_views
from tests.test_damage import account_balance, report, line, approve
from tests.test_vendors import receive, vendor, world  # noqa: F401  (fixture)

TODAY = finance.today_ist().isoformat()


def sell(cashier, pid, qty, batch_id=None, method="cash"):
    item = {"product_id": pid, "quantity": qty, **({"batch_id": batch_id} if batch_id else {})}
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "items": [item],
                                                    "payment_method": method, "client_txn_id": str(uuid.uuid4())})
    assert r.status_code == 200, r.text
    return r.json()["bill"]


def stock_value(db, pid=None):
    db.expire_all()
    total = Decimal(0)
    for loc in (models.STORE_ID, models.GODOWN_ID):
        for k, v in inventory_views.valuation(db, loc, [pid] if pid else None).items():
            total += Decimal(str(v["value"]))
    return float(round(total, 2))


def item_of(db, bill_id):
    db.expire_all()
    return db.query(models.BillItem).filter_by(bill_id=bill_id).one()


def rec(client):
    r = client.get("/api/ledger/reconciliation")
    assert r.status_code == 200, r.text
    return {s["key"]: s for s in r.json()["sections"]}, r.json()


@pytest.fixture
def oil(world, db):
    """Store: batch A 10 @ ₹120 expiring first, batch B 10 @ ₹150 (product cost ₹140 is neither)."""
    owner, pid = world["owner"], world["pid"]
    a = receive(owner, pid, 10, cost="120", batch_number="A-1", expires_on="2030-01-01")
    b = receive(owner, pid, 10, cost="150", batch_number="B-1", expires_on="2030-06-01")
    return {**world, "a": a, "b": b}


def test_sale_cost_is_the_cost_of_the_batches_taken_not_the_product_cost(oil, db):
    """12 units FEFO: 10 of A @ ₹120 + 2 of B @ ₹150 = ₹1,500 (the product-wide ₹140 would say ₹1,680)."""
    bill = sell(oil["cashier"], oil["pid"], 12)
    it = item_of(db, bill["id"])
    assert (float(it.cost_total), float(it.unit_cost)) == (1500.0, 125.0)
    assert account_balance(db, "cogs") == 1500.0
    # the ledger's Inventory fell by exactly what the valuation lost: 2,700 received - 1,500 sold = 1,200 = 8 left x ₹150
    assert account_balance(db, "inventory") == stock_value(db, oil["pid"]) == 1200.0
    # P&L, product profit and the ledger P&L all carry ₹1,500 cost of goods
    pnl = oil["acc"].get("/api/accounts/pnl", params={"date_from": TODAY, "date_to": TODAY}).json()["totals"]
    assert (pnl["cogs"], pnl["cogs_complete"]) == (1500.0, True)
    assert oil["acc"].get("/api/ledger/pnl").json()["cost_of_sales"] == 1500.0
    from app.services import insights_data      # product profit (Accounts > Insights, the finance assistant)
    pl = insights_data.product_lines(db, finance.today_ist(), finance.today_ist())[f"p{oil['pid']}"]
    assert (float(pl.cost), pl.cost_known) == (1500.0, True)


def test_scanned_batch_line_takes_that_batch_cost(oil, db):
    bill = sell(oil["cashier"], oil["pid"], 3, batch_id=oil["b"])
    it = item_of(db, bill["id"])
    assert (float(it.cost_total), float(it.unit_cost), it.batch_id) == (450.0, 150.0, oil["b"])


def test_mixed_cost_line_stores_the_exact_total(world, db):
    owner, pid = world["owner"], world["pid"]
    receive(owner, pid, 1, cost="10.00", batch_number="X-1", expires_on="2030-01-01")
    receive(owner, pid, 2, cost="10.01", batch_number="X-2", expires_on="2030-02-01")
    bill = sell(world["cashier"], pid, 3)
    it = item_of(db, bill["id"])
    assert float(it.cost_total) == 30.02 and float(it.unit_cost) == 10.01        # the average is rounded, the total is not
    assert account_balance(db, "cogs") == 30.02 and account_balance(db, "inventory") == 0.0 == stock_value(db, pid)


def test_resellable_refund_restores_the_line_cost_and_the_books_still_agree(oil, db):
    c, owner = oil["cashier"], oil["owner"]
    bill = sell(c, oil["pid"], 12)
    lines = c.get(f"/api/returns/bills/{bill['id']}").json()["lines"]
    rid = c.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": lines[0]["bill_item_id"], "quantity": 2,
                                       "reason": "not_needed", "item_condition": "resellable"}).json()["id"]
    assert owner.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert c.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    # 2 of the line's 12 units back at the line's cost: 1,500 x 2/12 = ₹250 (they went back into batch B @ ₹150 = ₹300:
    # the line mixed two costs, so a share is used - the same share in the P&L and the ledger)
    assert account_balance(db, "cogs") == 1250.0
    pnl = oil["acc"].get("/api/accounts/pnl", params={"date_from": TODAY, "date_to": TODAY}).json()["totals"]
    assert pnl["cogs"] == 1250.0


def test_batch_without_cost_leaves_the_sale_uncosted_then_catches_up_when_the_cost_is_recorded(world, db):
    owner, pid = world["owner"], world["pid"]
    # a batch received before costs were required (as in the live data): no cost
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0})
    mv = models.StockMovement(product_id=pid, movement_type="received", quantity_change=6, quantity_after=6, location_id=models.STORE_ID)
    db.add(mv)
    db.flush()
    b = models.StockBatch(product_id=pid, batch_number="OLD-1", received_quantity=6, remaining_quantity=6, received_on=finance.today_ist(),
                          movement_id=mv.id, location_id=models.STORE_ID)
    db.add(b)
    db.query(models.Product).filter_by(id=pid).update({"stock_quantity": 6})
    db.commit()
    bill = sell(world["cashier"], pid, 4)
    it = item_of(db, bill["id"])
    assert (it.cost_total, it.unit_cost) == (None, None)               # never the product's ₹140, never zero
    assert account_balance(db, "cogs") == 0.0
    pnl = world["acc"].get("/api/accounts/pnl", params={"date_from": TODAY, "date_to": TODAY}).json()
    assert (pnl["totals"]["cogs_complete"], pnl["totals"]["uncosted_lines"]) == (False, 1)
    assert [p["name"] for p in pnl["products_without_cost"]] == ["Sunflower Oil 1L"]
    assert world["acc"].get("/api/accounts/overview").json()["products_without_cost"] == 1
    # the Owner records the verified cost: the delivery (6 x ₹130) and the 4 sold units (4 x ₹130) are posted, labelled
    r = owner.put(f"/api/inventory/batches/{b.id}/cost", json={"unit_cost": "130", "reason": "Supplier bill 77 found"})
    assert r.status_code == 200, r.text
    it = item_of(db, bill["id"])
    assert (float(it.cost_total), float(it.unit_cost)) == (520.0, 130.0)
    assert account_balance(db, "cogs") == 520.0
    assert account_balance(db, "inventory") == 260.0 == stock_value(db, pid)       # 2 left x 130
    e = db.query(models.JournalEntry).filter(models.JournalEntry.source_key.like(f"bill_item:{it.id}:cost:%")).one()
    assert "recorded after the sale" in e.description and e.entry_date == finance.today_ist()
    assert world["acc"].get("/api/accounts/overview").json()["products_without_cost"] == 0


def test_correcting_a_batch_cost_moves_the_sold_units_cost_by_the_difference(oil, db):
    owner = oil["owner"]
    bill = sell(oil["cashier"], oil["pid"], 4)                     # 4 of A @ 120 = 480
    r = owner.put(f"/api/inventory/batches/{oil['a']}/cost", json={"unit_cost": "125", "reason": "Invoice said 125"})
    assert r.status_code == 200, r.text
    it = item_of(db, bill["id"])
    assert float(it.cost_total) == 500.0 and account_balance(db, "cogs") == 500.0
    assert account_balance(db, "inventory") == stock_value(db, oil["pid"]) == 6 * 125.0 + 10 * 150.0


def test_every_page_shows_the_same_sales_and_the_books_reconcile(oil, db):
    """The 12-step day: product, stock, transfer, sales, purchase, partial payment, return + refund, damage, recovery,
    expense. Then the same figure on every page, for every role allowed to see it, and books vs records."""
    owner, acc, m, c, pid = oil["owner"], oil["acc"], oil["manager"], oil["cashier"], oil["pid"]
    v = vendor(acc)
    # Godown stock and a transfer to the Store (total stock conserved)
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0, "location": "godown"})
    g = receive(owner, pid, 8, cost="100", batch_number="G-1", location="godown", vendor_id=v["id"])
    before = stock_value(db, pid)
    t = owner.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "move_now": True, "reason": "Shelf refill",
                                           "items": [{"product_id": pid, "quantity": 3}]})
    assert t.status_code in (200, 201), t.text
    assert stock_value(db, pid) == before                       # moving stock changes where it is, not what it is worth
    # sales: 2 bills
    b1 = sell(c, pid, 5)                                         # 5 of A @ 120 = 600 ; ₹900
    b2 = sell(c, pid, 2, method="upi")                           # 2 of A @ 120 = 240 ; ₹360
    # purchase invoice for the Godown delivery (8 x ₹100 + 5% GST = ₹840) and a partial payment of ₹300
    inv = acc.post(f"/api/vendors/{v['id']}/invoices", json={"invoice_number": "FO/77", "invoice_date": TODAY,
                                                            "lines": [{"batch_id": g, "quantity": 8, "unit_cost": "100", "gst_rate": "5"}]})
    assert inv.status_code == 201, inv.text
    assert inv.json()["total"] == 840.0
    pay = acc.post(f"/api/vendors/{v['id']}/payments", json={"payment_date": TODAY, "method": "bank", "amount": "300",
                                                            "client_request_id": str(uuid.uuid4()),
                                                            "allocations": [{"invoice_id": inv.json()["id"], "amount": "300"}]})
    assert pay.status_code == 201, pay.text
    # return + refund (1 unit of bill 1, resellable)
    lines = c.get(f"/api/returns/bills/{b1['id']}").json()["lines"]
    rid = c.post("/api/returns", json={"bill_id": b1["id"], "bill_item_id": lines[0]["bill_item_id"], "quantity": 1,
                                       "reason": "not_needed", "item_condition": "resellable"}).json()["id"]
    assert owner.post(f"/api/returns/{rid}/approve", json={}).status_code == 200
    assert c.post(f"/api/returns/{rid}/complete", json={"refund_method": "cash"}).status_code == 200
    # damage of 1 unit of B @ 150, approved
    d = report(m, line(pid, oil["b"], 1))["items"][0]
    approve(owner, d["id"])
    # expense
    assert acc.post("/api/accounts/expenses", json={"expense_date": TODAY, "category": "utilities", "description": "Electricity",
                                                    "amount": "500", "payment_mode": "bank"}).status_code == 201

    # ---- the same figures everywhere
    gross = 900.0 + 360.0
    dash_o, dash_m = owner.get("/api/dashboard/stats").json(), m.get("/api/dashboard/stats").json()
    assert dash_o["sales_today"] == dash_m["sales_today"] == gross
    ov = acc.get("/api/accounts/overview").json()["today"]
    pnl_o = owner.get("/api/accounts/pnl", params={"date_from": TODAY, "date_to": TODAY}).json()["totals"]
    pnl_a = acc.get("/api/accounts/pnl", params={"date_from": TODAY, "date_to": TODAY}).json()["totals"]
    rep = acc.get("/api/accounts/reports", params={"period": "daily", "report_date": TODAY}).json()
    assert ov["gross_sales"] == pnl_o["gross_sales"] == pnl_a["gross_sales"] == gross
    assert pnl_o == pnl_a                                        # the Owner and the Accountant see the same P&L
    assert ov["cogs"] == pnl_a["cogs"] == 840.0 - 120.0          # 7 units of A @ 120, 1 returned to stock
    assert ov["refunds"] == pnl_a["refunds"] == 180.0 and pnl_a["operating_expenses"] == 500.0
    assert (rep["summary"]["gross_sales"], rep["summary"]["net_profit"]) == (gross, pnl_a["net_profit"])   # report = P&L
    assert c.get("/api/shifts/current").json()["shift"]["live"]["sales"] == gross                          # the cashier's shift
    today = c.get("/api/cashier/today").json()
    assert (today["sales"], today["refunds_paid"], today["net_sales"]) == (gross, 180.0, gross - 180.0)
    # the vendor's balance on its page, the purchases summary and the ledger say the same: 840 - 300 = 540
    assert acc.get(f"/api/vendors/{v['id']}").json()["summary"]["outstanding"] == 540.0
    assert owner.get(f"/api/vendors/{v['id']}").json()["summary"]["outstanding"] == 540.0
    # ---- the ledger agrees with the records, section by section
    s, whole = rec(acc)
    for key in ("sales", "refunds", "expenses", "inventory", "payables", "receivables", "write_off"):
        assert s[key]["matches"], (key, s[key])
    assert whole["stock"]["problems"] == [] and whole["all_match"] is True
    assert rec(owner)[0]["inventory"]["records"] == stock_value(db)
    # damage page totals = ledger write-offs
    assert owner.get("/api/damage").json()["totals"]["ledger_matches"] is True


def test_books_vs_records_is_for_the_accounts_page_only(world):
    assert world["manager"].get("/api/ledger/reconciliation").status_code == 403
    assert world["cashier"].get("/api/ledger/reconciliation").status_code == 403


def test_vendor_opening_balance_left_is_computed_by_the_server(world, db):
    owner = world["owner"]
    v = vendor(owner, company_name="Old Debts Co", gstin=None, opening_balance="5000")
    r = owner.post(f"/api/vendors/{v['id']}/payments", json={"payment_date": TODAY, "method": "bank", "amount": "1200", "client_request_id": str(uuid.uuid4()),
                                                             "allocations": [{"invoice_id": None, "amount": "1200"}]})
    assert r.status_code == 201, r.text
    s = owner.get(f"/api/vendors/{v['id']}").json()["summary"]
    assert (s["opening_outstanding"], s["outstanding"]) == (3800.0, 3800.0)


# ------------------------------------------------------------------------------------------- what each role sees

COST_KEYS = {"unit_cost", "cost_price", "cost_value", "cost_total", "stock_value", "purchase_cost", "gross_profit", "cogs", "net_profit"}


def _keys(x, out=None):
    out = set() if out is None else out
    if isinstance(x, dict):
        for k, v in x.items():
            if v is not None:          # a cost field blanked to null for this role is not a leak
                out.add(k)
            _keys(v, out)
    elif isinstance(x, list):
        for v in x:
            _keys(v, out)
    return out


def test_cashier_never_receives_purchase_costs_or_profit(oil, db):
    """Every read a Cashier can make either refuses (403) or carries no purchase cost / profit field."""
    c, pid = oil["cashier"], oil["pid"]
    bill = sell(c, pid, 1)
    allowed = ["/api/billing/products?q=Sun", f"/api/bills/{bill['id']}", "/api/bills", "/api/cashier/today", "/api/customers/purchases", "/api/billing/held",
               "/api/shifts/current", "/api/products", "/api/inventory/locations/store", "/api/returns",
               f"/api/returns/bills/{bill['id']}", "/api/notifications", "/api/customers"]
    refused = ["/api/accounts/overview", "/api/accounts/pnl", "/api/accounts/sales", "/api/ledger/trial-balance", "/api/ledger/reconciliation",
               "/api/inventory/overview", "/api/inventory/locations/godown", "/api/vendors", "/api/damage", f"/api/damage/product/{pid}",
               "/api/transfers", "/api/dashboard/operations", "/api/audit-logs", "/api/purchases"]
    for url in refused:
        assert c.get(url).status_code in (403, 404), url
    for url in allowed:
        r = c.get(url)
        if r.status_code in (403, 404):
            continue
        assert r.status_code == 200, (url, r.status_code, r.text[:200])
        leaked = _keys(r.json()) & COST_KEYS
        assert not leaked, (url, leaked)


def test_manager_sees_operations_but_not_the_books(world):
    m = world["manager"]
    for url in ("/api/accounts/overview", "/api/accounts/pnl", "/api/ledger/trial-balance", "/api/ledger/balance-sheet"):
        assert m.get(url).status_code == 403, url
    for url in ("/api/inventory/overview", "/api/inventory/locations/godown", "/api/transfers", "/api/damage", "/api/dashboard/stats"):
        assert m.get(url).status_code == 200, url


def test_accountant_reads_the_books_but_cannot_bill_or_move_stock(world):
    a, pid = world["acc"], world["pid"]
    for url in ("/api/accounts/overview", "/api/accounts/pnl", "/api/ledger/trial-balance", "/api/ledger/reconciliation", "/api/vendors"):
        assert a.get(url).status_code == 200, url
    assert a.post("/api/billing/checkout", json={}).status_code == 403
    assert a.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 5}).status_code == 403
