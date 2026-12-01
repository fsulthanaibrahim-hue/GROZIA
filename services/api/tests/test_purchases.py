"""Cash and credit purchases: a cash purchase is invoiced and paid together; a credit purchase stays payable until paid
(partly or in full), and selling its stock never settles it. Sales of each invoiced delivery are tracked from the stock
ledger. Receipts, the voucher register, the purchase summary and permissions."""
import uuid

import pytest

from app import models
from app.services import finance

TODAY = finance.today_ist()


@pytest.fixture
def shop(db, login):
    owner, acc, cashier = login("owner"), login("accountant"), login("cashier")
    pid = owner.post("/api/products", json={"name": "Rice 1kg", "category": "Grocery", "price": 120, "gst_rate": 5, "cost_price": 100}).json()["id"]
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0})
    v = acc.post("/api/vendors", json={"company_name": "Malabar Food Distributors", "phone": "04972701234", "payment_terms_days": 15}).json()
    return {"owner": owner, "acc": acc, "cashier": cashier, "pid": pid, "vid": v["id"]}


def receive(shop, qty, number):
    r = shop["owner"].post(f"/api/inventory/products/{shop['pid']}/stock", json={"kind": "received", "quantity": qty, "unit_cost": "100",
                                                                             "batch_number": number, "vendor_id": shop["vid"]})
    assert r.status_code == 200, r.text
    return r.json()["batch"]["id"]


def invoice(shop, number, batch, qty, purchase_type="credit", payment=None, **kw):
    return shop["acc"].post(f"/api/vendors/{shop['vid']}/invoices", json={
        "invoice_number": number, "invoice_date": str(TODAY), "purchase_type": purchase_type, "payment": payment,
        "lines": [{"batch_id": batch, "quantity": qty, "unit_cost": "100"}], **kw})


def je(db, key):
    e = db.query(models.JournalEntry).filter_by(source_key=key).one()
    acc = {a.id: a.system_key for a in db.query(models.LedgerAccount)}
    return {(acc[ln.account_id], float(ln.debit), float(ln.credit)) for ln in db.query(models.JournalLine).filter_by(entry_id=e.id)}


def test_cash_purchase_is_invoiced_and_paid_together(shop, db):
    b = receive(shop, 50, "R-CASH")
    r = invoice(shop, "MFD/CASH/1", b, 50, "cash")
    assert r.status_code == 422 and "Cash purchase" in r.json()["detail"]                        # how was it paid?
    r = invoice(shop, "MFD/CASH/1", b, 50, "cash", {"amount": "4000", "method": "cash"})
    assert r.status_code == 422 and "full invoice total" in r.json()["detail"]
    assert db.query(models.PurchaseInvoice).count() == 0                                         # nothing half-saved
    r = invoice(shop, "MFD/CASH/1", b, 50, "cash", {"amount": "5000", "method": "cash", "reference": "Till"})
    assert r.status_code == 201, r.text
    inv = r.json()
    assert (inv["purchase_type"], inv["total"], inv["paid"], inv["outstanding"], inv["status"]) == ("cash", 5000.0, 5000.0, 0.0, "paid")
    pay = db.query(models.SupplierPayment).one()
    assert db.query(models.SupplierPaymentAllocation).filter_by(payment_id=pay.id, invoice_id=inv["id"]).count() == 1
    assert je(db, f"purchase_invoice:{inv['id']}:post") >= {("payables", 0.0, 5000.0)}
    assert je(db, f"supplier_payment:{pay.id}:post") == {("payables", 5000.0, 0.0), ("cash", 0.0, 5000.0)}   # cash leaves the till
    receipt = shop["acc"].get(f"/api/supplier-receipts/{pay.id}").json()
    assert (receipt["receipt_number"], receipt["voucher_number"], receipt["paid_from"], receipt["vendor"]) == (
        f"SPAY-{pay.id:05d}", f"PAY-{pay.id:05d}", "Cash in Hand", "Malabar Food Distributors")
    assert receipt["allocations"][0]["invoice_number"] == "MFD/CASH/1"
    vouchers = {v["voucher_number"]: v for v in shop["acc"].get("/api/vouchers").json()}
    assert vouchers[f"PV-{inv['id']:05d}"]["type_label"] == "Purchase voucher (cash)" and vouchers[f"PAY-{pay.id:05d}"]["credit"] == "Cash in Hand"
    st = shop["acc"].get(f"/api/vendors/{shop['vid']}/ledger").json()
    assert [r["balance"] for r in st["rows"]] == [5000.0, 0.0] and st["reconciled"]


def test_credit_purchase_sales_do_not_settle_it_payments_do(shop, db):
    b = receive(shop, 50, "R-CREDIT")
    key = str(uuid.uuid4())
    inv = invoice(shop, "MFD/CR/1", b, 50, client_request_id=key).json()
    assert (inv["purchase_type"], inv["status"], inv["outstanding"]) == ("credit", "unpaid", 5000.0)
    assert invoice(shop, "MFD/CR/1", b, 50, client_request_id=key).json()["id"] == inv["id"]    # double submit: one invoice
    assert shop["acc"].get(f"/api/vendors/{shop['vid']}").json()["summary"]["outstanding"] == 5000.0
    # sell 20 of the credit-purchased rice: tracked per delivery, the supplier invoice stays unpaid
    c = shop["cashier"]
    r = c.post("/api/billing/checkout", json={"customer_phone": "9876500001", "customer_name": "Asha", "payment_method": "cash",
                                              "amount_tendered": 5000, "items": [{"product_id": shop["pid"], "quantity": 20}]})
    assert r.status_code == 200, r.text
    row = shop["acc"].get("/api/purchases", params={"purchase_type": "credit"}).json()[0]
    assert (row["sold"], row["remaining"], row["sales_status"], row["payment_status"], row["invoice_outstanding"]) == (
        20, 30, "partially_sold", "unpaid", 5000.0)
    # pay 2000, then the remaining 3000
    pay = lambda amt: shop["acc"].post(f"/api/vendors/{shop['vid']}/payments", json={  # noqa: E731
        "payment_date": str(TODAY), "amount": amt, "method": "upi", "reference": f"UTR-{amt}", "allocations": [{"invoice_id": inv["id"], "amount": amt}]})
    assert pay("2000").status_code == 201
    i = shop["acc"].get(f"/api/vendors/{shop['vid']}/invoices/{inv['id']}").json()
    assert (i["status"], i["outstanding"]) == ("partly_paid", 3000.0)
    assert pay("3001").status_code == 409                                                         # never overpaid
    assert pay("3000").status_code == 201
    i = shop["acc"].get(f"/api/vendors/{shop['vid']}/invoices/{inv['id']}").json()
    assert (i["status"], i["outstanding"], i["paid"]) == ("paid", 0.0, 5000.0)
    receipts = shop["acc"].get("/api/supplier-receipts", params={"search": "MFD/CR/1"}).json()
    assert sorted(r["amount"] for r in receipts) == [2000.0, 3000.0] and all(r["paid_from"] == "Bank Account" for r in receipts)
    st = shop["acc"].get(f"/api/vendors/{shop['vid']}/ledger").json()
    assert [r["balance"] for r in st["rows"]] == [5000.0, 3000.0, 0.0] and st["reconciled"]
    assert shop["acc"].get("/api/ledger/trial-balance").json()["balanced"]


def test_initial_part_payment_and_summary(shop, db):
    b1, b2 = receive(shop, 10, "R-A"), receive(shop, 20, "R-B")
    cash = invoice(shop, "C-1", b1, 10, "cash", {"amount": "1000", "method": "bank"}).json()
    credit = invoice(shop, "K-1", b2, 20, "credit", {"amount": "500", "method": "cash"}).json()
    assert (credit["status"], credit["paid"], credit["outstanding"]) == ("partly_paid", 500.0, 1500.0)
    assert invoice(shop, "K-2", b2, 1, "credit", {"amount": "999", "method": "cash"}).status_code == 409   # batch fully invoiced
    s = shop["acc"].get("/api/purchases/summary").json()
    assert (s["cash_purchases"], s["credit_purchases"], s["supplier_payments"], s["outstanding_payables"]) == (1000.0, 2000.0, 1500.0, 1500.0)
    assert (s["partly_paid_invoices"], s["unpaid_invoices"], s["credit_stock_remaining_units"], s["credit_stock_sold_units"]) == (1, 0, 20, 0)
    assert s["credit_stock_remaining_value"] == 2000.0
    assert [r["invoice_number"] for r in shop["acc"].get("/api/purchases", params={"purchase_type": "cash"}).json()] == ["C-1"]
    assert [r["invoice_number"] for r in shop["acc"].get("/api/purchases", params={"payment_status": "open"}).json()] == ["K-1"]
    assert shop["acc"].get(f"/api/vendors/{shop['vid']}/invoices", params={"purchase_type": "cash"}).json()[0]["id"] == cash["id"]



def test_permissions(shop, login):
    for client in (shop["cashier"], login("manager")):
        for path in ("/api/purchases", "/api/purchases/summary", "/api/supplier-receipts", "/api/vouchers"):
            assert client.get(path).status_code == 403, path
