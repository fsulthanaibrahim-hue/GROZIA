"""Credit sales and customer receipts: credit limit / credit days / overdue checks at the till, the receivable in the
ledger, receipts allocated to bills (oldest due first or named), idempotent saves, voids (reversed, never deleted),
statements and receivables ageing, the shift and daily cash including cash receipts, and the guards on cancelling or
refunding a bill that is still owed."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func

from app import models
from app.services import finance

TODAY = finance.today_ist()
PHONE = "9876543210"


@pytest.fixture
def shop(db, login):
    rice = models.Product(name="Rice 5kg", category="Grocery", price=500, gst_rate=5, cost_price=400, stock_quantity=100)
    db.add(rice)
    db.commit()
    cashier, owner, acc = login("cashier"), login("owner"), login("accountant")

    def sell(qty=1, phone=PHONE, **pay):
        return cashier.post("/api/billing/checkout", json={"customer_phone": phone, "customer_name": "Priya",
                                                           "items": [{"product_id": rice.id, "quantity": qty}], **pay})

    return {"cashier": cashier, "owner": owner, "acc": acc, "sell": sell, "rice": rice}


def customer(db, phone=PHONE):
    db.expire_all()
    return db.query(models.Customer).filter_by(phone=phone).one()


def give_credit(shop, db, limit=2000, days=15):
    assert shop["sell"](payment_method="cash").status_code == 200  # creates the customer (walk-in)
    c = customer(db)
    r = shop["owner"].patch(f"/api/customers/{c.id}", json={"credit_limit": limit, "credit_days": days})
    assert r.status_code == 200, r.text
    return c


def balances(db):
    """(sum debit, sum credit, receivables balance) over posted and reversed entries alike: reversals offset."""
    L, A = models.JournalLine, models.LedgerAccount
    dr, cr = db.query(func.coalesce(func.sum(L.debit), 0), func.coalesce(func.sum(L.credit), 0)).one()
    ar = (db.query(func.coalesce(func.sum(L.debit - L.credit), 0)).join(A, A.id == L.account_id)
          .filter(A.system_key == "receivables").scalar())
    return Decimal(dr), Decimal(cr), Decimal(ar)


def test_no_credit_without_a_limit_and_cashiers_cannot_set_one(shop, db):
    r = shop["sell"](payment_method="credit")
    assert r.status_code == 409 and "has no credit limit" in r.json()["detail"]
    assert db.query(models.Bill).count() == 0                          # nothing saved, not even the customer
    c = give_credit(shop, db)
    r = shop["cashier"].patch(f"/api/customers/{c.id}", json={"credit_days": 60})
    assert r.status_code == 403
    r = shop["cashier"].patch(f"/api/customers/{c.id}", json={"credit_limit": 9000})
    assert r.status_code == 403
    assert customer(db).credit_days == 15 and customer(db).credit_limit == 2000


def test_full_and_part_credit_sales_post_the_receivable(shop, db):
    give_credit(shop, db)
    r = shop["sell"](payment_method="credit")
    assert r.status_code == 200, r.text
    b = r.json()["bill"]
    assert b["payment_method"] == "credit" and b["payments"] == [] and b["credit_amount"] == 500.0
    assert b["balance_due"] == 500.0 and b["amount_paid"] == 0.0 and b["due_date"] == str(TODAY + timedelta(days=15))
    r = shop["sell"](2, payments=[{"method": "cash", "amount": 300, "tendered": 500}], credit_amount=700)
    assert r.status_code == 200, r.text
    b2 = r.json()["bill"]
    assert b2["payment_method"] == "cash" and b2["credit_amount"] == 700.0 and b2["balance_due"] == 700.0 and b2["amount_paid"] == 300.0
    dr, cr, ar = balances(db)
    assert dr == cr and ar == Decimal("1200.00")
    acc = {a.id: a.system_key for a in db.query(models.LedgerAccount)}
    e = db.query(models.JournalEntry).filter_by(source_key=f"bill:{b2['id']}:sale").one()
    lines = {(acc[ln.account_id], float(ln.debit), float(ln.credit)) for ln in db.query(models.JournalLine).filter_by(entry_id=e.id)}
    assert ("cash", 300.0, 0.0) in lines and ("receivables", 700.0, 0.0) in lines
    # the part on account does not count as cash in the drawer
    shift = shop["cashier"].get("/api/shifts/current").json()
    live = (shift.get("shift") or shift)["live"]
    assert live["cash_sales"] == 800.0 and live["expected_cash"] == 800.0   # 500 walk-in + 300 cash part
    # customers page: the bills show as unpaid / partial with the balance
    rows = {x["bill_id"]: x for x in shop["owner"].get("/api/customers/purchases").json()}
    assert rows[b["id"]]["status"] == "unpaid" and rows[b["id"]]["balance"] == 500.0
    assert rows[b2["id"]]["status"] == "partial" and rows[b2["id"]]["balance"] == 700.0
    # a payment part plus credit must add up
    r = shop["sell"](payments=[{"method": "cash", "amount": 100}], credit_amount=300)
    assert r.status_code == 422 and "add up" in r.json()["detail"]


def test_limit_and_overdue_are_enforced(shop, db):
    give_credit(shop, db, limit=1000)
    assert shop["sell"](payment_method="credit").status_code == 200
    r = shop["sell"](2, payment_method="credit")                       # 500 owed + 1000 > 1000
    assert r.status_code == 409 and "Over the credit limit" in r.json()["detail"] and "at most ₹500.00" in r.json()["detail"]
    n = db.query(models.Bill).count()
    db.query(models.Bill).filter(models.Bill.credit_amount > 0).update({"due_date": TODAY - timedelta(days=3)})
    db.commit()
    r = shop["sell"](payment_method="credit")
    assert r.status_code == 409 and "overdue" in r.json()["detail"]
    assert db.query(models.Bill).count() == n
    r = shop["sell"](payment_method="cash")                            # paying in full is always fine
    assert r.status_code == 200


def test_receipts_allocate_oldest_first_post_and_are_idempotent(shop, db):
    c = give_credit(shop, db, limit=5000)
    b1 = shop["sell"](payment_method="credit").json()["bill"]
    b2 = shop["sell"](2, payment_method="credit").json()["bill"]
    key = str(uuid.uuid4())
    body = {"amount": 700, "method": "cash", "client_txn_id": key}
    r = shop["cashier"].post(f"/api/customers/{c.id}/receipts", json=body)
    assert r.status_code == 201, r.text
    rc = r.json()
    assert rc["number"] == f"RCP-{rc['id']:05d}" and rc["status"] == "posted"
    assert rc["allocations"] == [{"bill_id": b1["id"], "bill_number": f"GZ-{b1['id']}", "amount": 500.0},
                                 {"bill_id": b2["id"], "bill_number": f"GZ-{b2['id']}", "amount": 200.0}]
    again = shop["cashier"].post(f"/api/customers/{c.id}/receipts", json=body).json()
    assert again["id"] == rc["id"] and again["replayed"] is True
    assert db.query(models.CustomerReceipt).count() == 1
    acct = shop["acc"].get(f"/api/customers/{c.id}/account").json()
    assert acct["totals"]["outstanding"] == 800.0 and acct["totals"]["available_credit"] == 4200.0
    assert [(x["bill_id"], x["outstanding"]) for x in acct["open_bills"]] == [(b2["id"], 800.0)]
    assert shop["cashier"].get(f"/api/bills/{b1['id']}").json()["balance_due"] == 0.0
    dr, cr, ar = balances(db)
    assert dr == cr and ar == Decimal("800.00")
    shift = shop["cashier"].get("/api/shifts/current").json()
    live = (shift.get("shift") or shift)["live"]
    assert live["cash_receipts"] == 700.0 and live["expected_cash"] == 1200.0  # 500 walk-in sale + 700 received
    assert finance.cash_figures(db, TODAY)["cash_receipts"] == Decimal("700.00")
    # too much, a bill that is not theirs / owes less, references for non-cash
    r = shop["cashier"].post(f"/api/customers/{c.id}/receipts", json={"amount": 801, "method": "cash"})
    assert r.status_code == 422 and "owes ₹800.00" in r.json()["detail"]
    r = shop["cashier"].post(f"/api/customers/{c.id}/receipts", json={"amount": 100, "method": "cash",
                                                                     "allocations": [{"bill_id": b1["id"], "amount": 100}]})
    assert r.status_code == 422 and "not an open bill" in r.json()["detail"]
    r = shop["cashier"].post(f"/api/customers/{c.id}/receipts", json={"amount": 100, "method": "upi"})
    assert r.status_code == 422 and "reference" in r.json()["detail"]
    r = shop["acc"].post(f"/api/customers/{c.id}/receipts", json={"amount": 800, "method": "bank", "reference": "NEFT-77",
                                                                 "allocations": [{"bill_id": b2["id"], "amount": 800}]})
    assert r.status_code == 201, r.text
    assert shop["acc"].get(f"/api/customers/{c.id}/account").json()["totals"]["outstanding"] == 0.0
    r = shop["acc"].post(f"/api/customers/{c.id}/receipts", json={"amount": 1, "method": "cash"})
    assert r.status_code == 409 and "owes nothing" in r.json()["detail"]
    audit = db.query(models.AuditLog).filter_by(action="CREATE_CUSTOMER_RECEIPT").count()
    assert audit == 2


def test_void_reverses_and_guards_cancel_and_refund(shop, db):
    c = give_credit(shop, db)
    b = shop["sell"](payment_method="credit").json()["bill"]
    # a refund cannot be paid on a bill the customer has not paid
    r = shop["cashier"].get(f"/api/returns/bills/{b['id']}").json()
    req = shop["cashier"].post("/api/returns", json={"bill_id": b["id"], "bill_item_id": r["lines"][0]["bill_item_id"], "quantity": 1,
                                                     "reason": "not_needed", "customer_email": "p@example.com"})
    assert req.status_code == 409 and "unpaid on the customer's account" in req.json()["detail"]
    rc = shop["cashier"].post(f"/api/customers/{c.id}/receipts", json={"amount": 500, "method": "cash"}).json()
    # cannot cancel a bill with a receipt applied
    r = shop["owner"].post(f"/api/bills/{b['id']}/cancel", json={"reason": "wrong customer"})
    assert r.status_code == 409 and "Void that receipt first" in r.json()["detail"]
    # cashiers cannot void; the accountant can, once, with a reason
    assert shop["cashier"].post(f"/api/customer-receipts/{rc['id']}/void", json={"reason": "typed twice"}).status_code == 403
    r = shop["acc"].post(f"/api/customer-receipts/{rc['id']}/void", json={"reason": "typed twice"})
    assert r.status_code == 200 and r.json()["status"] == "voided" and r.json()["void"]["reason"] == "typed twice"
    assert shop["acc"].post(f"/api/customer-receipts/{rc['id']}/void", json={"reason": "again"}).status_code == 409
    assert db.query(models.CustomerReceipt).count() == 1                       # kept, not deleted
    rev = db.query(models.JournalEntry).filter_by(source_key=f"customer_receipt:{rc['id']}:void").one()
    assert rev.reverses_id is not None
    dr, cr, ar = balances(db)
    assert dr == cr and ar == Decimal("500.00")
    st = shop["acc"].get(f"/api/customers/{c.id}/statement").json()
    assert [x["kind"] for x in st["lines"]] == ["sale", "receipt", "receipt_voided"] and st["closing_balance"] == 500.0
    # now the bill can be cancelled, and the receivable goes with it
    r = shop["owner"].post(f"/api/bills/{b['id']}/cancel", json={"reason": "wrong customer"})
    assert r.status_code == 200, r.text
    assert balances(db)[2] == Decimal("0.00")
    st = shop["acc"].get(f"/api/customers/{c.id}/statement").json()
    assert st["lines"][-1]["kind"] == "bill_cancelled" and st["closing_balance"] == 0.0


def test_refund_allowed_once_paid_and_reports(shop, db):
    c = give_credit(shop, db)
    b = shop["sell"](payment_method="credit").json()["bill"]
    shop["cashier"].post(f"/api/customers/{c.id}/receipts", json={"amount": 500, "method": "cash"})
    line = shop["cashier"].get(f"/api/returns/bills/{b['id']}").json()["lines"][0]
    r = shop["cashier"].post("/api/returns", json={"bill_id": b["id"], "bill_item_id": line["bill_item_id"], "quantity": 1,
                                                   "reason": "not_needed", "customer_email": "p@example.com"})
    assert r.status_code == 201, r.text
    # receivables ageing, CSV, statement PDF / CSV, receipt PDF
    b2 = shop["sell"](payment_method="credit").json()["bill"]
    db.query(models.Bill).filter_by(id=b2["id"]).update({"due_date": TODAY - timedelta(days=40)})
    db.commit()
    rec = shop["acc"].get("/api/receivables").json()
    assert rec["rows"][0]["customer"]["id"] == c.id and rec["rows"][0]["d31_60"] == 500.0 and rec["totals"]["total"] == 500.0
    csv = shop["acc"].get("/api/receivables?format=csv")
    assert csv.status_code == 200 and "31-60 days overdue" in csv.text and "Priya" in csv.text
    pdf = shop["acc"].get(f"/api/customers/{c.id}/statement?format=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "Opening balance" in shop["acc"].get(f"/api/customers/{c.id}/statement?format=csv").text
    rid = db.query(models.CustomerReceipt.id).scalar()
    assert shop["acc"].get(f"/api/customer-receipts/{rid}/pdf").content.startswith(b"%PDF")
    assert shop["acc"].get("/api/customer-receipts?status=posted").json()[0]["id"] == rid
    # the printed bill says it was sold on account
    assert shop["cashier"].get(f"/api/bills/{b2['id']}/pdf").status_code == 200


def test_statement_period_opening_balance(shop, db):
    c = give_credit(shop, db)
    b = shop["sell"](payment_method="credit").json()["bill"]
    db.query(models.Bill).filter_by(id=b["id"]).update({"created_at": models.utcnow() - timedelta(days=10)})
    db.commit()
    shop["cashier"].post(f"/api/customers/{c.id}/receipts", json={"amount": 200, "method": "cash"})
    st = shop["acc"].get(f"/api/customers/{c.id}/statement?date_from={TODAY - timedelta(days=2)}").json()
    assert st["opening_balance"] == 500.0 and [x["kind"] for x in st["lines"]] == ["receipt"] and st["closing_balance"] == 300.0
