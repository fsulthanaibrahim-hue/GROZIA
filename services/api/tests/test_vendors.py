"""Vendors, purchase invoices (linked to goods received), supplier payments with allocation, the supplier ledger, and
internal damage with Owner approval: validation, exactly-once stock and ledger effects, balances, permissions."""
import uuid
from datetime import timedelta

import pytest

from app import models
from app.services import finance

TODAY = finance.today_ist()
GSTIN = "33ABCDE1234F1Z5"


@pytest.fixture
def world(db, login):
    owner, acc, manager, cashier = login("owner"), login("accountant"), login("manager"), login("cashier")
    r = owner.post("/api/products", json={"name": "Sunflower Oil 1L", "category": "Grocery", "price": 180, "gst_rate": 5, "cost_price": 140})
    pid = r.json()["id"]
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0})
    return {"owner": owner, "acc": acc, "manager": manager, "cashier": cashier, "pid": pid}


def vendor(client, **kw):
    r = client.post("/api/vendors", json={"company_name": "Fresh Oils Pvt Ltd", "gstin": GSTIN, "phone": "9876543210",
                                          "salesperson_name": "Ravi", "payment_terms_days": 15, "categories": ["Grocery", "Oils"], **kw})
    assert r.status_code == 201, r.text
    return r.json()


def receive(client, pid, qty, vendor_id=None, cost="140", **kw):
    r = client.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "quantity": qty, "unit_cost": cost,
                                                                 **({"vendor_id": vendor_id} if vendor_id else {}), **kw})
    assert r.status_code == 200, r.text
    return r.json()["batch"]["id"]


def je_lines(db, key):
    e = db.query(models.JournalEntry).filter_by(source_key=key).one()
    acc = {a.id: a.system_key for a in db.query(models.LedgerAccount)}
    return {(acc[ln.account_id], float(ln.debit), float(ln.credit)) for ln in db.query(models.JournalLine).filter_by(entry_id=e.id)}


def test_vendor_profile_validation_and_audit(world, db):
    acc, owner = world["acc"], world["owner"]
    v = vendor(acc)
    assert v["ref"] == f"GRZ-VEN-{v['id']:05d}" and v["categories"] == ["Grocery", "Oils"] and v["summary"]["outstanding"] == 0
    assert acc.post("/api/vendors", json={"company_name": "fresh oils pvt ltd"}).status_code == 409          # same name, any case
    assert acc.post("/api/vendors", json={"company_name": "Other", "gstin": GSTIN}).status_code == 409
    assert acc.post("/api/vendors", json={"company_name": "Bad", "gstin": "12345"}).status_code == 422
    assert acc.post("/api/vendors", json={"company_name": "Bad", "phone": "12345"}).status_code == 422
    r = acc.post("/api/vendors", json={"company_name": "Old Debts Co", "opening_balance": "5000"})
    assert r.status_code == 403 and "Only the Owner" in r.json()["detail"]
    o = vendor(owner, company_name="Old Debts Co", gstin=None, opening_balance="5000")
    assert o["summary"]["outstanding"] == 5000.0
    assert je_lines(db, f"vendor:{o['id']}:opening") == {("opening_balance", 5000.0, 0.0), ("payables", 0.0, 5000.0)}
    body = {k: v[k] for k in ("company_name", "gstin", "phone", "salesperson_name", "payment_terms_days", "categories")}
    r = acc.put(f"/api/vendors/{v['id']}", json={**body, "salesperson_name": "Kumar", "bank_ifsc": "HDFC0001234"})
    assert r.status_code == 200 and r.json()["salesperson_name"] == "Kumar"
    log = db.query(models.AuditLog).filter_by(action="SUPPLIER_EDIT").one()
    assert log.old_value["salesperson_name"] == "Ravi" and log.new_value["salesperson_name"] == "Kumar"


def test_purchase_invoice_from_goods_received_and_its_ledger_entry(world, db):
    acc, owner, pid = world["acc"], world["owner"], world["pid"]
    v = vendor(acc)
    b1 = receive(owner, pid, 20, v["id"], cost="140", location="godown", supplier_reference="INV-9")
    b2 = receive(owner, pid, 10, cost="140")                                    # no vendor recorded yet
    other = vendor(acc, company_name="Other Foods", gstin=None)
    b3 = receive(owner, pid, 5, other["id"])
    listed = {x["batch_id"] for x in acc.get(f"/api/vendors/{v['id']}/received-batches").json()}
    assert listed == {b1, b2}                                                    # not the other vendor's delivery
    body = {"invoice_number": "FO/2026/118", "invoice_date": str(TODAY),
            "lines": [{"batch_id": b1, "quantity": 20, "unit_cost": "142.50", "gst_rate": "5"},
                      {"batch_id": b2, "quantity": 10, "unit_cost": "140", "gst_rate": "5"}]}
    r = acc.post(f"/api/vendors/{v['id']}/invoices", json=body)
    assert r.status_code == 201, r.text
    inv = r.json()
    assert (inv["taxable_total"], inv["tax_total"], inv["total"], inv["status"]) == (4250.0, 212.5, 4462.5, "unpaid")
    assert inv["due_date"] == str(TODAY + timedelta(days=15))                   # from the payment terms
    # delivered at 140 (Inventory / GRNI already posted); invoiced at 142.50 for b1: the 50.00 difference goes to Inventory
    assert je_lines(db, f"purchase_invoice:{inv['id']}:post") == {("grni", 4200.0, 0.0), ("inventory", 50.0, 0.0),
                                                                  ("input_gst", 212.5, 0.0), ("payables", 0.0, 4462.5)}
    assert db.get(models.StockBatch, b2).vendor_id == v["id"]                    # now linked to its vendor
    stock_before = db.get(models.Product, pid).stock_quantity
    assert acc.post(f"/api/vendors/{v['id']}/invoices", json=body).status_code == 409                       # same number
    assert acc.post(f"/api/vendors/{v['id']}/invoices", json={**body, "invoice_number": "X1"}).status_code == 409   # batches invoiced
    r = acc.post(f"/api/vendors/{v['id']}/invoices", json={"invoice_number": "X2", "invoice_date": str(TODAY),
                                                         "lines": [{"batch_id": b3, "quantity": 5, "unit_cost": "1"}]})
    assert r.status_code == 422 and "another vendor" in r.json()["detail"]
    db.expire_all()
    assert db.get(models.Product, pid).stock_quantity == stock_before           # an invoice never changes stock


def test_payments_allocations_ledger_and_balances(world, db):
    acc, owner, pid = world["acc"], world["owner"], world["pid"]
    v = vendor(owner, opening_balance="1000")
    b = receive(owner, pid, 10, v["id"], cost="100")
    inv = acc.post(f"/api/vendors/{v['id']}/invoices", json={"invoice_number": "A-1", "invoice_date": str(TODAY),
                                                            "lines": [{"batch_id": b, "quantity": 10, "unit_cost": "100"}]}).json()
    pay = lambda amount, allocs, **kw: acc.post(f"/api/vendors/{v['id']}/payments", json={  # noqa: E731
        "payment_date": str(TODAY), "amount": amount, "method": "bank", "allocations": allocs, **kw})
    r = pay("500", [{"invoice_id": inv["id"], "amount": "400"}])
    assert r.status_code == 422 and "must add up" in r.json()["detail"]
    r = pay("1500", [{"invoice_id": inv["id"], "amount": "1500"}])
    assert r.status_code == 409 and "would overpay" in r.json()["detail"]
    key = str(uuid.uuid4())
    r = pay("1600", [{"invoice_id": inv["id"], "amount": "600"}, {"invoice_id": None, "amount": "1000"}], reference="UTR778", client_request_id=key)
    assert r.status_code == 201, r.text
    again = pay("1600", [{"invoice_id": inv["id"], "amount": "600"}, {"invoice_id": None, "amount": "1000"}], client_request_id=key)
    assert again.json()["id"] == r.json()["id"] and db.query(models.SupplierPayment).count() == 1           # double click: one payment
    assert je_lines(db, f"supplier_payment:{r.json()['id']}:post") == {("payables", 1600.0, 0.0), ("bank", 0.0, 1600.0)}
    invs = acc.get(f"/api/vendors/{v['id']}/invoices").json()
    assert (invs[0]["paid"], invs[0]["outstanding"], invs[0]["status"]) == (600.0, 400.0, "partly_paid")
    assert pay("1", [{"invoice_id": None, "amount": "1"}]).status_code == 409                                 # opening already settled
    assert pay("400", [{"invoice_id": inv["id"], "amount": "400"}], method="cash").status_code == 201
    assert acc.get(f"/api/vendors/{v['id']}/invoices").json()[0]["status"] == "paid"
    st = acc.get(f"/api/vendors/{v['id']}/ledger").json()
    assert [r["balance"] for r in st["rows"]] == [1000.0, 2000.0, 400.0, 0.0] and st["closing_balance"] == 0.0
    assert acc.get(f"/api/vendors/{v['id']}").json()["summary"]["outstanding"] == 0.0
    bs = acc.get("/api/ledger/balance-sheet").json()
    payables = next((r["amount"] for r in bs["liabilities"] if r["code"] == "2010"), 0)
    assert bs["balanced"] and payables == 0.0
    products = acc.get(f"/api/vendors/{v['id']}/products").json()
    item = products["items"][0]
    assert (item["received_quantity"], item["purchase_cost"], item["deliveries"]) == (10, 100.0, 1)


def test_internal_damage_owner_approval_removes_stock_once_and_writes_off(world, db):
    owner, manager, acc, pid = world["owner"], world["manager"], world["acc"], world["pid"]
    b = receive(owner, pid, 12, cost="140", batch_number="OIL-7")               # Store: 12, batch OIL-7
    bad = {"product_id": pid, "batch_id": b, "location": "store", "quantity": 13, "reason": "leakage"}
    r = manager.post("/api/damage", json=bad)
    assert r.status_code == 409 and "only 12" in r.json()["detail"]
    r = manager.post("/api/damage", json={**bad, "location": "godown", "quantity": 1})
    assert r.status_code == 422 and "in the Store" in r.json()["detail"]
    d = manager.post("/api/damage", json={**bad, "quantity": 3, "description": "Cap cracked in the rack"}).json()
    assert d["status"] == "pending" and d["loss_value"] == 420.0 and d["ref"] == f"DMG-{d['id']:05d}"
    r = manager.post("/api/damage", json={"product_id": pid, "location": "store", "quantity": 1, "reason": "storage_damage"})
    assert r.status_code == 422 and "Choose the batch" in r.json()["detail"]    # the Store holds it in a batch with its own cost
    r = manager.post("/api/damage", json={**bad, "quantity": 10, "reason": "storage_damage"})
    assert r.status_code == 409 and "already reported" in r.json()["detail"]   # 3 waiting + 10 > 12
    assert acc.post("/api/damage", json={**bad, "quantity": 1}).status_code == 403
    assert manager.post(f"/api/damage/{d['id']}/approve", json={}).status_code == 403
    assert db.get(models.Product, pid).stock_quantity == 12                     # nothing leaves stock before approval
    r = owner.post(f"/api/damage/{d['id']}/approve", json={"note": "Checked"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    db.expire_all()
    assert db.get(models.Product, pid).stock_quantity == 9 and db.get(models.StockBatch, b).remaining_quantity == 9
    mv = db.query(models.StockMovement).filter(models.StockMovement.reason.like("Damaged (DMG-%")).one()
    assert mv.quantity_change == -3 and db.get(models.DamageReport, d["id"]).movement_id == mv.id
    assert je_lines(db, f"damage:{d['id']}:write_off") == {("write_off", 420.0, 0.0), ("inventory", 0.0, 420.0)}
    assert owner.post(f"/api/damage/{d['id']}/approve", json={}).status_code == 409   # never twice
    db.expire_all()
    assert db.get(models.Product, pid).stock_quantity == 9
    # rejection: needs a reason, stock untouched
    d2 = manager.post("/api/damage", json={**bad, "quantity": 2, "reason": "handling_damage"}).json()
    assert owner.post(f"/api/damage/{d2['id']}/reject", json={}).status_code == 422
    assert owner.post(f"/api/damage/{d2['id']}/reject", json={"note": "Units found intact"}).json()["status"] == "rejected"
    db.expire_all()
    assert db.get(models.Product, pid).stock_quantity == 9
    listing = acc.get("/api/damage").json()
    assert listing["totals"]["approved_loss_total"] == 420.0 and listing["can_decide"] is False
    pl = acc.get("/api/ledger/pnl").json()
    assert any(x["name"] == "Inventory Write-offs" and x["amount"] == 420.0 for x in pl["cost_lines"])


def test_permissions(world):
    c, m, acc = world["cashier"], world["manager"], world["acc"]
    v = vendor(acc)
    for path in ("/api/vendors", f"/api/vendors/{v['id']}", f"/api/vendors/{v['id']}/ledger", "/api/damage"):
        assert c.get(path).status_code == 403, path
    assert m.get(f"/api/vendors/{v['id']}").status_code == 200                  # the Manager can look up vendors
    assert m.post("/api/vendors", json={"company_name": "Nope"}).status_code == 403
    assert m.post(f"/api/vendors/{v['id']}/payments", json={"payment_date": str(TODAY), "amount": "1", "method": "cash",
                                                            "allocations": [{"invoice_id": None, "amount": "1"}]}).status_code == 403


def test_vendor_form_inputs_from_real_shops(world, db):
    """The 422 seen in the app: a company's office landline was checked as a mobile number. Landlines with an STD code,
    +91 / spaced numbers, lower-case codes, formatted amounts and blank optional fields are accepted; real mistakes are
    refused with a message that names the field."""
    acc = world["acc"]
    full = {"company_name": "Aavin Dairy", "gstin": "33aaact1234a1z5", "registration_number": "U15209TN2015PTC123456",
            "phone": "044 2345 6789", "email": "sales@aavin.in", "address": "12, Anna Salai, Chennai", "salesperson_name": "Ravi",
            "salesperson_phone": "+91 98765 43210", "salesperson_email": "", "alternative_contact": "", "bank_account_name": "Aavin",
            "bank_account_number": "5020 0012 3456 78", "bank_ifsc": "hdfc0001234", "bank_name": "HDFC", "upi_id": "",
            "payment_terms_days": 30, "credit_limit": "1,00,000", "logo_url": "www.aavin.com/logo.png", "categories": ["Dairy"],
            "notes": "", "is_active": True}
    r = acc.post("/api/vendors", json=full)
    assert r.status_code == 201, r.text
    v = acc.get(f"/api/vendors/{r.json()['id']}").json()                         # saved and read back from PostgreSQL
    assert (v["phone"], v["salesperson_phone"], v["gstin"], v["bank_ifsc"], v["bank_account_number"]) == (
        "04423456789", "9876543210", "33AAACT1234A1Z5", "HDFC0001234", "50200012345678")
    assert v["credit_limit"] == 100000.0 and v["logo_url"] == "https://www.aavin.com/logo.png"
    assert v["salesperson_email"] is None and v["upi_id"] is None and v["notes"] is None   # blank optional fields: empty
    for phone, ok in (("9876501234", True), ("4423456789", True), ("12345", False), ("0000000000", False)):
        r = acc.post("/api/vendors", json={"company_name": f"Phone {phone}", "phone": phone})
        assert (r.status_code == 201) is ok, (phone, r.text)
    cases = {"company_name": ("", "company_name"), "email": ("sales@", "Company email"), "salesperson_phone": ("044 2345 6789", "Salesperson phone"),
             "bank_ifsc": ("HDFC1234", "IFSC"), "gstin": ("33ABC", "GSTIN")}
    for field, (value, label) in cases.items():
        r = acc.post("/api/vendors", json={"company_name": "Some Vendor", **{field: value}})
        assert r.status_code == 422, (field, r.text)
        err = r.json()["detail"][0]
        assert err["loc"][-1] == field and (label in err["msg"] or field == "company_name"), err
    assert acc.post("/api/vendors", json=full).status_code == 409                 # the same vendor twice
    assert db.query(models.Vendor).filter(models.Vendor.company_name == "Aavin Dairy").count() == 1
    r = acc.put(f"/api/vendors/{v['id']}", json={**full, "phone": "9876511111"})
    assert r.status_code == 200 and r.json()["phone"] == "9876511111"


def test_partial_invoicing_gst_split_cancel_void_overdue_and_reconciliation(world, db):
    from app.services import settings as shop_settings
    acc, owner, pid = world["acc"], world["owner"], world["pid"]
    shop_settings.save(db, "profile", {**shop_settings.load(db)["profile"], "gstin": "32AAAAA0000A1Z5"}, "owner@test.local", None)
    db.commit()
    kerala = vendor(acc, company_name="Malabar Food Distributors", gstin="32ABCDE1234F1Z5", phone="04972701234")
    tamil = vendor(acc, company_name="Chennai Traders", gstin=GSTIN, phone="9876501234")
    b = receive(owner, pid, 15, cost="100")                                    # a delivery recorded without a vendor
    inv = lambda vid, number, qty, **kw: acc.post(f"/api/vendors/{vid}/invoices", json={  # noqa: E731
        "invoice_number": number, "invoice_date": kw.pop("date", str(TODAY)),
        "lines": [{"batch_id": b, "quantity": qty, "unit_cost": "100", "gst_rate": "12"}], **kw})
    r = inv(kerala["id"], " ", 5)
    assert r.status_code == 422 and "Invoice number" in r.json()["detail"][0]["msg"]
    key = str(uuid.uuid4())
    r = inv(kerala["id"], "MFD/1", 10, client_request_id=key)                  # 10 of the 15 received
    assert r.status_code == 201, r.text
    first = r.json()
    assert (first["taxable_total"], first["tax_total"], first["cgst"], first["sgst"], first["igst"], first["tax_treatment"]) == (
        1000.0, 120.0, 60.0, 60.0, 0.0, "intra_state")                          # Kerala vendor, Kerala shop
    assert first["lines"][0]["grn_ref"].startswith("GRN-")
    assert inv(kerala["id"], "MFD/1", 10, client_request_id=key).json()["id"] == first["id"]   # double submit: one invoice
    pending = {x["batch_id"]: x for x in acc.get(f"/api/vendors/{kerala['id']}/received-batches").json()}
    assert (pending[b]["invoiced_quantity"], pending[b]["invoiceable_quantity"]) == (10, 5)
    r = inv(kerala["id"], "MFD/2", 6)
    assert r.status_code == 409 and "only 5 of the 15" in r.json()["detail"]   # never beyond what was received
    assert inv(kerala["id"], "MFD/1", 1).status_code == 409                   # same number again
    assert inv(tamil["id"], "CT/1", 5).status_code == 422                      # the delivery is now Malabar's
    old = (TODAY - timedelta(days=40)).isoformat()
    second = inv(kerala["id"], "MFD/2", 5, date=old).json()                    # the rest, dated 40 days ago (terms 15): overdue
    assert second["status"] == "overdue"
    assert b not in {x["batch_id"] for x in acc.get(f"/api/vendors/{kerala['id']}/received-batches").json()}
    e = db.query(models.JournalEntry).filter_by(source_key=f"purchase_invoice:{first['id']}:post").one()
    notes = {ln.description for ln in db.query(models.JournalLine).filter_by(entry_id=e.id)}
    assert {"Input CGST", "Input SGST"} <= notes
    s = acc.get(f"/api/vendors/{kerala['id']}").json()["summary"]
    assert (s["total_purchases"], s["outstanding"], s["overdue_amount"], s["overdue_invoices"]) == (1680.0, 1680.0, 560.0, 1)
    # pay part of the first, void it, cancel the second; history kept, totals follow
    p1 = acc.post(f"/api/vendors/{kerala['id']}/payments", json={"payment_date": str(TODAY), "amount": "500", "method": "bank",
                                                                 "allocations": [{"invoice_id": first["id"], "amount": "500"}]}).json()
    assert acc.post(f"/api/purchase-invoices/{first['id']}/cancel", json={"reason": "Wrong items"}).status_code == 409   # has a payment
    assert acc.post(f"/api/supplier-payments/{p1['id']}/void", json={"reason": "Bank bounced it"}).json()["voided"] is True
    assert acc.post(f"/api/supplier-payments/{p1['id']}/void", json={"reason": "again"}).status_code == 409
    r = acc.post(f"/api/purchase-invoices/{second['id']}/cancel", json={"reason": "Vendor sent a corrected invoice"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    s = acc.get(f"/api/vendors/{kerala['id']}").json()["summary"]
    assert (s["total_purchases"], s["total_paid"], s["outstanding"], s["overdue_amount"]) == (1120.0, 0.0, 1120.0, 0.0)
    assert b in {x["batch_id"] for x in acc.get(f"/api/vendors/{kerala['id']}/received-batches").json()}       # 5 free again
    st = acc.get(f"/api/vendors/{kerala['id']}/ledger").json()
    assert [(r["type"], r["balance"]) for r in st["rows"]] == [
        ("invoice", 560.0), ("invoice", 1680.0), ("payment", 1180.0), ("invoice_cancelled", 620.0), ("payment_voided", 1120.0)]
    assert st["reconciled"] and st["general_ledger"] == 1120.0                 # vendor ledger = its share of Supplier Payables
    assert acc.get("/api/ledger/trial-balance").json()["balanced"]
    # Tamil Nadu vendor: inter-state, IGST
    b2 = receive(owner, pid, 2, tamil["id"], cost="50")
    r = acc.post(f"/api/vendors/{tamil['id']}/invoices", json={"invoice_number": "CT/9", "invoice_date": str(TODAY),
                                                              "lines": [{"batch_id": b2, "quantity": 2, "unit_cost": "50", "gst_rate": "5"}]})
    assert (r.json()["igst"], r.json()["cgst"], r.json()["tax_treatment"]) == (5.0, 0.0, "inter_state")


def test_a_failed_invoice_saves_nothing(world, db, monkeypatch):
    acc, owner, pid = world["acc"], world["owner"], world["pid"]
    v = vendor(acc)
    b = receive(owner, pid, 4, v["id"], cost="10")
    from app.services import postings
    def boom(*a, **k):
        raise RuntimeError("ledger down")
    monkeypatch.setattr(postings, "purchase_invoice", boom)
    from fastapi.testclient import TestClient
    safe = TestClient(acc.app, raise_server_exceptions=False)
    safe.cookies = acc.cookies
    r = safe.post(f"/api/vendors/{v['id']}/invoices", json={"invoice_number": "X-1", "invoice_date": str(TODAY),
                                                           "lines": [{"batch_id": b, "quantity": 4, "unit_cost": "10"}]})
    assert r.status_code == 500
    db.expire_all()
    assert db.query(models.PurchaseInvoice).count() == 0 and db.query(models.PurchaseInvoiceLine).count() == 0   # all or nothing
    assert db.get(models.StockBatch, b).vendor_id == v["id"]
