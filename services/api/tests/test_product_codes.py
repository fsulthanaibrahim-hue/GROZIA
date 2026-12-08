"""Product codes and batch-aware selling: adding products with a barcode or QR code, many codes per product, batch
codes, scanning, duplicate prevention, disabling, and the sale deducting stock exactly once, first-expiry-first-out,
never from expired stock and from exactly the scanned batch."""
import re
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from app import models
from app.services import codes, finance

TODAY = finance.today_ist()


def product(owner, **kw):
    body = {"name": "Dairy Milk", "category": "Snacks", "price": 50, "gst_rate": 18, **kw}
    r = owner.post("/api/products", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def receive(owner, pid, qty, **kw):
    r = owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "quantity": qty, "unit_cost": "10", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def stock(db, pid):
    db.expire_all()
    return db.get(models.Product, pid).stock_quantity


def sell(cashier, items, **kw):
    return cashier.post("/api/billing/checkout", json={"customer_phone": "9876500001", "customer_name": "Asha", "items": items,
                                                       "payment_method": "cash", **kw})


@pytest.fixture
def owner(login):
    return login("owner")


def test_check_digits_and_generated_codes():
    assert codes.detect("8901234567890") == "ean13" and codes.detect("8901234567891") == "code128"
    assert codes.detect("96385074") == "ean8" and codes.detect("036000291452") == "upca"
    assert codes.validate("GRZ-QR-1", "qr", None) == ("GRZ-QR-1", "qr")


def test_add_product_with_qr_or_barcode_methods(owner, db):
    qr = product(owner, name="Paneer", generate_qr=True)
    assert qr["product_ref"] == f"GRZ-PROD-{qr['id']:05d}"
    [c] = [x for x in qr["codes"] if x["kind"] == "qr"]
    assert c["kind"] == "qr" and re.fullmatch(r"GRZ-QR-\d{5}", c["code"]) and c["generated"]
    bc = product(owner, name="Bread", generate_barcode=True)
    [b] = [x for x in bc["codes"] if x["kind"] == "barcode"]
    assert b["symbology"] == "ean13" and b["code"].startswith("200") and codes.detect(b["code"]) == "ean13" and b["is_primary"]
    assert db.get(models.Product, bc["id"]).barcode == b["code"]                       # mirrored as the primary barcode
    typed = product(owner, name="Biscuit", barcode="8901234567890", qr_code="https://brand.example/p/77")
    assert {x["kind"] for x in typed["codes"]} == {"barcode", "qr"}
    # scanning any of them opens the right product
    for code, pid in ((c["code"], qr["id"]), (b["code"], bc["id"]), ("8901234567890", typed["id"]),
                      ("https://brand.example/p/77", typed["id"]), (typed["product_ref"], typed["id"])):
        r = owner.get("/api/codes/lookup", params={"code": code})
        assert r.status_code == 200 and r.json()["product"]["id"] == pid, (code, r.text)
    assert owner.get("/api/codes/lookup", params={"code": "WIFI:S:x;;"}).status_code == 404


def test_many_codes_per_product_unique_and_disabled_with_history(owner, db):
    a = product(owner, name="Dairy Milk", barcode="8901234567890")
    other = product(owner, name="Five Star")
    for code in ("8901234567807", "8901234567814"):
        assert owner.post(f"/api/products/{a['id']}/codes", json={"kind": "barcode", "code": code}).status_code == 201
    q = owner.post(f"/api/products/{a['id']}/codes", json={"kind": "qr", "generate": True}).json()
    assert len(owner.get(f"/api/products/{a['id']}/codes").json()) == 5 and db.query(models.Product).count() == 2
    for code in ("8901234567890", "8901234567807", "8901234567814", q["code"]):
        assert owner.get("/api/codes/lookup", params={"code": code}).json()["product"]["id"] == a["id"]
    # the same active code can never identify two products (any capitalisation), and check digits are verified
    r = owner.post(f"/api/products/{other['id']}/codes", json={"kind": "barcode", "code": "8901234567807"})
    assert r.status_code == 409 and "Dairy Milk" in r.json()["detail"]
    assert owner.post(f"/api/products/{other['id']}/codes", json={"kind": "qr", "code": q["code"].lower()}).status_code == 409
    r = owner.post(f"/api/products/{other['id']}/codes", json={"kind": "barcode", "code": "8901234567891"})
    assert r.status_code == 422 and "check digit" in r.json()["detail"]
    with pytest.raises(Exception):                                                         # the database refuses it too
        db.add(models.ProductCode(product_id=other["id"], code="8901234567814", kind="barcode", symbology="ean13"))
        db.commit()
    db.rollback()
    # disable: no longer scans, history kept, and the code can then go to another product
    cid = next(c["id"] for c in owner.get(f"/api/products/{a['id']}/codes").json() if c["code"] == "8901234567807")
    assert owner.post(f"/api/product-codes/{cid}/disable", json={"reason": "Old pack design"}).status_code == 200
    assert owner.get("/api/codes/lookup", params={"code": "8901234567807"}).status_code == 404
    old = next(c for c in owner.get(f"/api/products/{a['id']}/codes").json() if c["id"] == cid)
    assert old["is_active"] is False and old["disable_reason"] == "Old pack design" and old["disabled_by"] == "owner@test.local"
    assert owner.post(f"/api/products/{other['id']}/codes", json={"kind": "barcode", "code": "8901234567807"}).status_code == 201
    assert db.query(models.AuditLog).filter_by(action="PRODUCT_CODE_DISABLE").count() == 1


def test_product_form_barcode_replaces_the_primary_and_keeps_history(owner, db):
    a = product(owner, name="Atta", barcode="8901234567890")
    body = {"name": "Atta", "category": "Grocery", "price": 50, "barcode": "8901234567807"}
    assert owner.put(f"/api/products/{a['id']}", json=body).status_code == 200
    rows = {c["code"]: c for c in owner.get(f"/api/products/{a['id']}/codes").json()}
    assert rows["8901234567807"]["is_primary"] and rows["8901234567807"]["is_active"]
    assert rows["8901234567890"]["is_active"] is False                                  # replaced, kept in history
    assert db.get(models.Product, a["id"]).barcode == "8901234567807"
    other = product(owner, name="Rice")
    r = owner.put(f"/api/products/{other['id']}", json={**body, "name": "Rice"})
    assert r.status_code == 409                                                           # already Atta's


def test_batch_codes_identify_the_exact_batch(owner, db):
    p = product(owner, name="Milk 1L", barcode="8901234567890")
    owner.post(f"/api/inventory/products/{p['id']}/stock", json={"kind": "count", "quantity": 0})
    receive(owner, p["id"], 100, batch_number="BATCH-001", manufactured_on=str(TODAY - timedelta(days=5)),
            expires_on=str(TODAY + timedelta(days=5)), unit_cost=40, supplier_reference="INV-881",
            batch_code_kind="qr", generate_batch_code=True)
    receive(owner, p["id"], 150, batch_number="BATCH-002", expires_on=str(TODAY + timedelta(days=10)),
            batch_code_kind="barcode", batch_code="8901234567807")
    receive(owner, p["id"], 200, batch_number="BATCH-003", expires_on=str(TODAY + timedelta(days=20)))   # option A: no batch code
    d = owner.get(f"/api/products/{p['id']}/detail").json()
    b1, b2, b3 = d["batches"]
    assert (b1["batch_number"], b1["unit_cost"], b1["supplier_reference"]) == ("BATCH-001", 40.0, "INV-881")
    assert [c["kind"] for c in b1["codes"]] == ["qr"] and b2["codes"][0]["code"] == "8901234567807" and b3["codes"] == []
    r = owner.get("/api/codes/lookup", params={"code": b1["codes"][0]["code"]}).json()
    assert r["match"] == "batch" and r["batch"]["batch_number"] == "BATCH-001" and r["product"]["id"] == p["id"]
    r = owner.get("/api/codes/lookup", params={"code": "8901234567807"}).json()
    assert r["batch"]["batch_number"] == "BATCH-002"
    r = owner.get("/api/codes/lookup", params={"code": "8901234567890"}).json()           # the product code never picks a batch
    assert r["match"] == "product" and r["batch"] is None
    assert owner.get("/api/codes/lookup", params={"code": b2["batch_ref"]}).json()["batch"]["id"] == b2["id"]
    bad = owner.post(f"/api/inventory/products/{p['id']}/stock", json={"kind": "received", "unit_cost": 10, "quantity": 5, "manufactured_on": str(TODAY),
                                                                       "expires_on": str(TODAY - timedelta(days=1))})
    assert bad.status_code == 422


def test_sale_deducts_exactly_once_fefo_and_never_expired(owner, login, db):
    c = login("cashier")
    p = product(owner, name="Milk 1L", price=60, barcode="8901234567890")
    pid = p["id"]
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0})
    receive(owner, pid, 6, batch_number="LATE", expires_on=str(TODAY + timedelta(days=9)))
    receive(owner, pid, 4, batch_number="EARLY", expires_on=str(TODAY + timedelta(days=2)), batch_code_kind="qr", generate_batch_code=True)
    assert stock(db, pid) == 10
    batch = lambda n: db.query(models.StockBatch).filter_by(batch_number=n).one()

    # 10 -> 9 -> 6, first expiry first out
    assert sell(c, [{"product_id": pid, "quantity": 1}], amount_tendered=60).status_code == 200
    assert stock(db, pid) == 9 and batch("EARLY").remaining_quantity == 3
    key = str(uuid.uuid4())
    r = sell(c, [{"product_id": pid, "quantity": 3}], amount_tendered=500, client_txn_id=key)
    assert r.status_code == 200 and stock(db, pid) == 6 and batch("EARLY").remaining_quantity == 0
    again = sell(c, [{"product_id": pid, "quantity": 3}], amount_tendered=500, client_txn_id=key)  # a retried completion
    assert again.json()["replayed"] is True and stock(db, pid) == 6
    assert db.query(models.StockMovement).filter_by(product_id=pid, movement_type="sale").count() == 2
    assert db.query(models.BatchAllocation).join(models.StockMovement, models.StockMovement.id == models.BatchAllocation.movement_id) \
        .filter(models.StockMovement.bill_id == r.json()["bill"]["id"]).one().batch_id == batch("EARLY").id

    # a failed sale changes nothing; a cancelled bill gives the units back
    assert sell(c, [{"product_id": pid, "quantity": 7}], amount_tendered=1000).status_code == 409
    assert stock(db, pid) == 6
    bid = sell(c, [{"product_id": pid, "quantity": 2}], amount_tendered=500).json()["bill"]["id"]
    assert stock(db, pid) == 4
    assert c.post(f"/api/bills/{bid}/cancel", json={"reason": "Wrong item billed"}).status_code == 200
    assert stock(db, pid) == 6 and batch("LATE").remaining_quantity == 6

    # expired stock is never sold: move EARLY's leftover into the past by receiving an already-expired shelf batch
    late = batch("LATE")
    late.expires_on = TODAY - timedelta(days=1)                                         # LATE has now expired
    db.commit()
    r = sell(c, [{"product_id": pid, "quantity": 1}], amount_tendered=60)
    assert r.status_code == 409 and "6 expired, not for sale" in r.json()["detail"]
    assert c.get("/api/billing/products/scan", params={"code": late.batch_number}).status_code == 404  # batch number is not a code
    assert stock(db, pid) == 6


def test_scanning_a_batch_code_sells_that_batch(owner, login, db):
    c = login("cashier")
    p = product(owner, name="Curd", price=30)
    pid = p["id"]
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0})
    receive(owner, pid, 5, batch_number="A", expires_on=str(TODAY + timedelta(days=2)))
    receive(owner, pid, 5, batch_number="B", expires_on=str(TODAY + timedelta(days=8)), batch_code_kind="qr", generate_batch_code=True)
    code_b = db.query(models.ProductCode).filter(models.ProductCode.batch_id.isnot(None)).one().code
    s = c.get("/api/billing/products/scan", params={"code": code_b}).json()
    assert s["product"]["id"] == pid and s["batch"]["batch_number"] == "B"
    r = sell(c, [{"product_id": pid, "quantity": 2, "batch_id": s["batch"]["id"]}], amount_tendered=100)
    assert r.status_code == 200 and r.json()["bill"]["items"][0]["batch_id"] == s["batch"]["id"]
    db.expire_all()
    rem = {b.batch_number: b.remaining_quantity for b in db.query(models.StockBatch).all()}
    assert rem == {"A": 5, "B": 3}                                                        # not FEFO: the scanned batch
    r = sell(c, [{"product_id": pid, "quantity": 4, "batch_id": s["batch"]["id"]}], amount_tendered=200)
    assert r.status_code == 409 and "has only 3" in r.json()["detail"]
    other = product(owner, name="Other")
    r = sell(c, [{"product_id": other["id"], "quantity": 1, "batch_id": s["batch"]["id"]}], amount_tendered=100)
    assert r.status_code == 422


def test_code_permissions(owner, login, db):
    p = product(owner, name="Milk", cost_price=40, barcode="8901234567890")
    cashier, accountant, manager = login("cashier"), login("accountant"), login("manager")
    r = cashier.get("/api/codes/lookup", params={"code": "8901234567890"})
    assert r.status_code == 200 and r.json()["product"]["cost_price"] is None and r.json()["can_manage"] is False
    assert manager.get("/api/codes/lookup", params={"code": "8901234567890"}).json()["product"]["cost_price"] == 40.0
    assert accountant.get("/api/codes/lookup", params={"code": "8901234567890"}).status_code == 403
    assert cashier.post(f"/api/products/{p['id']}/codes", json={"kind": "qr", "generate": True}).status_code == 403
    cid = db.query(models.ProductCode.id).filter_by(kind="barcode").scalar()
    assert cashier.post(f"/api/product-codes/{cid}/disable", json={"reason": "Trying"}).status_code == 403
    assert manager.post(f"/api/products/{p['id']}/codes", json={"kind": "qr", "generate": True}).status_code == 201
    assert Decimal(1)  # noqa: B015 - keeps the Decimal import meaningful for readers of the money checks above


def test_a_barcode_held_only_in_the_legacy_mirror_is_taken(owner, db):
    """A product saved outside the codes service has its barcode only in products.barcode (no product_codes row). The
    till still sells that product when the code is scanned (resolve), so the duplicate check must treat the code as
    taken by it - and must not block that same product from getting the code properly registered."""
    legacy = models.Product(name="Old Import Tea", category="Beverages", price=Decimal("120"), barcode="8901234500002")
    db.add(legacy)
    db.commit()
    assert codes.resolve(db, "8901234500002")[0].id == legacy.id               # the till sells it

    other = product(owner, name="New Tea")
    chk = owner.get("/api/product-codes/check", params={"code": "8901234500002", "kind": "barcode", "product_id": other["id"]})
    assert chk.status_code == 200 and chk.json()["free"] is False, chk.text
    assert chk.json()["owner"]["id"] == legacy.id and chk.json()["same_product"] is False
    # ignoring capitals, and for a QR code with the same text, as with registered barcodes
    assert owner.get("/api/product-codes/check", params={"code": "8901234500002", "kind": "qr"}).json()["free"] is False

    r = owner.post(f"/api/products/{other['id']}/codes", json={"kind": "barcode", "code": "8901234500002"})
    assert r.status_code == 409 and "Old Import Tea" in r.json()["detail"], r.text
    r = owner.post("/api/products", json={"name": "Copy Tea", "category": "Beverages", "price": 99, "barcode": "8901234500002"})
    assert r.status_code == 409, r.text
    db.expire_all()
    assert db.query(models.ProductCode).filter(models.ProductCode.code == "8901234500002").count() == 0   # nothing saved

    # its own product may register it: that creates the missing product_codes record
    own = owner.get("/api/product-codes/check", params={"code": "8901234500002", "kind": "barcode", "product_id": legacy.id})
    assert own.json()["free"] is True, own.text
    r = owner.post(f"/api/products/{legacy.id}/codes", json={"kind": "barcode", "code": "8901234500002", "primary": True})
    assert r.status_code == 201, r.text
    db.expire_all()
    rows = db.query(models.ProductCode).filter(models.ProductCode.code == "8901234500002").all()
    assert [(c.product_id, c.is_active, c.is_primary) for c in rows] == [(legacy.id, True, True)]

