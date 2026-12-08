"""Code management: QR codes and barcodes as separate records (many per product, batch optional), editing (label, batch,
product), replacing a value without overwriting, deactivating / re-activating, per-code history, and permissions."""
from datetime import timedelta

import pytest

from app import models
from app.services import codes, finance

TODAY = finance.today_ist()


def ean(body: str) -> str:
    return body + str(codes.check_digit(body))


@pytest.fixture
def owner(login):
    return login("owner")


def new_product(owner, **kw):
    r = owner.post("/api/products", json={"name": "Dairy Milk", "category": "Snacks", "price": 40, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def add(owner, pid, **kw):
    return owner.post(f"/api/products/{pid}/codes", json=kw)


def test_qr_without_batch_and_both_codes_at_creation(owner, db):
    p = new_product(owner)                                            # workflow A: product + its codes, no batch
    assert sorted((c["kind"], c["batch_id"]) for c in p["codes"]) == [("barcode", None), ("qr", None)]
    assert db.query(models.StockBatch).count() == 0
    both = new_product(owner, name="Five Star", generate_qr=True, barcode=ean("890100000001"))
    assert sorted(c["kind"] for c in both["codes"]) == ["barcode", "qr"]


def test_many_qr_codes_and_barcodes_on_one_product(owner, db):
    p = new_product(owner)
    qrs = [add(owner, p["id"], kind="qr", generate=True, label=f"Shelf {i}") for i in range(4)]   # workflow B
    assert all(r.status_code == 201 for r in qrs)
    assert add(owner, p["id"], kind="qr", code="https://brand.example/dm/1").status_code == 201  # an existing QR registered
    for body in ("890100000101", "890100000118"):
        assert add(owner, p["id"], kind="barcode", code=ean(body)).status_code == 201
    assert add(owner, p["id"], kind="barcode", generate=True).status_code == 201
    rows = db.query(models.ProductCode).filter_by(product_id=p["id"]).all()
    assert len(rows) == 10 and {r.kind for r in rows} == {"qr", "barcode"} and db.query(models.Product).count() == 1
    assert [r.label for r in rows if r.label] == ["Shelf 0", "Shelf 1", "Shelf 2", "Shelf 3"]
    for r in rows:                                                     # every one of them scans to the same product
        assert owner.get("/api/codes/lookup", params={"code": r.code}).json()["product"]["id"] == p["id"]
    # duplicates are refused, nothing is saved twice
    assert add(owner, p["id"], kind="qr", code=rows[0].code).status_code == 409
    assert db.query(models.ProductCode).count() == 10
    assert owner.get("/api/codes/lookup", params={"code": "NOT-A-REGISTERED-QR"}).status_code == 404


def test_edit_label_and_batch_link(owner, login, db):
    p = new_product(owner, barcode=ean("890100000200"))
    owner.post(f"/api/inventory/products/{p['id']}/stock", json={"kind": "count", "quantity": 0})
    r = owner.post(f"/api/inventory/products/{p['id']}/stock", json={"kind": "received", "unit_cost": 10, "quantity": 20, "batch_number": "B1",
                   "manufactured_on": str(TODAY - timedelta(days=2)), "expires_on": str(TODAY + timedelta(days=30)),
                   "batch_code_kind": "qr", "generate_batch_code": True})
    assert r.status_code == 200 and r.json()["codes"][0]["kind"] == "qr"           # workflow C: the saved code is returned
    b1 = r.json()["batch"]["id"]
    owner.post(f"/api/inventory/products/{p['id']}/stock", json={"kind": "received", "unit_cost": 10, "quantity": 5, "batch_number": "B2"})
    b2 = db.query(models.StockBatch).filter_by(batch_number="B2").one().id
    qr = add(owner, p["id"], kind="qr", generate=True).json()
    r = owner.patch(f"/api/product-codes/{qr['id']}", json={"label": "Fridge door", "batch_id": b2})   # workflow D
    assert r.status_code == 200 and r.json()["changed"] == ["batch_id", "label"]
    assert owner.get("/api/codes/lookup", params={"code": qr["code"]}).json()["batch"]["batch_number"] == "B2"
    assert owner.patch(f"/api/product-codes/{qr['id']}", json={"batch_id": None}).json()["code"]["batch_id"] is None
    other = new_product(owner, name="Other")
    owner.post(f"/api/inventory/products/{other['id']}/stock", json={"kind": "count", "quantity": 0})
    owner.post(f"/api/inventory/products/{other['id']}/stock", json={"kind": "received", "unit_cost": 10, "quantity": 1, "batch_number": "X"})
    xb = db.query(models.StockBatch).filter_by(batch_number="X").one().id
    assert owner.patch(f"/api/product-codes/{qr['id']}", json={"batch_id": xb}).status_code == 422     # not this product's
    primary = db.query(models.ProductCode).filter_by(product_id=p["id"], is_primary=True).one()
    assert owner.patch(f"/api/product-codes/{primary.id}", json={"batch_id": b1}).status_code == 422  # stays product-level
    hist = owner.get(f"/api/product-codes/{qr['id']}").json()["history"]
    assert [h["action"] for h in hist] == ["PRODUCT_CODE_ADD", "PRODUCT_CODE_EDIT", "PRODUCT_CODE_EDIT"]
    assert hist[1]["old"] == {"batch_id": None, "label": None} and hist[1]["new"] == {"batch_id": b2, "label": "Fridge door"}


def test_move_to_another_product_is_owner_only_and_keeps_sales(owner, login, db):
    manager, cashier = login("manager"), login("cashier")
    a = new_product(owner, name="Atta 1kg", barcode=ean("890100000300"))
    b = new_product(owner, name="Atta 5kg")
    code = db.query(models.ProductCode).filter_by(product_id=a["id"], kind="barcode").one()
    assert manager.patch(f"/api/product-codes/{code.id}", json={"label": "Shelf 2"}).status_code == 200
    r = manager.patch(f"/api/product-codes/{code.id}", json={"product_id": b["id"]})
    assert r.status_code == 403 and "Only the Owner" in r.json()["detail"]
    assert cashier.patch(f"/api/product-codes/{code.id}", json={"label": "x"}).status_code == 403
    assert cashier.post(f"/api/product-codes/{code.id}/replace", json={"generate": True, "reason": "test"}).status_code == 403
    r = owner.patch(f"/api/product-codes/{code.id}", json={"product_id": b["id"]})
    assert r.status_code == 200 and r.json()["code"]["is_primary"] is False
    db.expire_all()
    assert db.get(models.Product, a["id"]).barcode is None                         # the old product's mirror is cleared
    assert owner.get("/api/codes/lookup", params={"code": code.code}).json()["product"]["id"] == b["id"]
    assert owner.get(f"/api/product-codes/{code.id}").json()["history"][-1]["old"] == {"product_id": a["id"]}


def test_replace_disables_the_old_record_instead_of_overwriting(owner, db):
    p = new_product(owner, barcode=ean("890100000400"))
    other = new_product(owner, name="Other", barcode=ean("890100000417"))
    old = db.query(models.ProductCode).filter_by(product_id=p["id"], kind="barcode").one()
    r = owner.post(f"/api/product-codes/{old.id}/replace", json={"code": ean("890100000417"), "reason": "New pack"})
    assert r.status_code == 409                                                    # taken by Other: nothing changes
    db.expire_all()
    assert db.get(models.ProductCode, old.id).is_active is True and db.query(models.ProductCode).count() == 4
    r = owner.post(f"/api/product-codes/{old.id}/replace", json={"code": ean("890100000424"), "reason": "New pack design"})
    assert r.status_code == 201
    db.expire_all()
    o, n = db.get(models.ProductCode, old.id), db.get(models.ProductCode, r.json()["code"]["id"])
    assert (o.is_active, o.disable_reason, n.is_active, n.is_primary) == (False, "New pack design", True, True)
    assert db.get(models.Product, p["id"]).barcode == n.code
    assert owner.get("/api/codes/lookup", params={"code": o.code}).status_code == 404
    # re-activate the old one: allowed while nobody else uses that value
    assert owner.post(f"/api/product-codes/{old.id}/activate").status_code == 200
    assert owner.post(f"/api/product-codes/{old.id}/activate").status_code == 409
    assert owner.get("/api/codes/lookup", params={"code": o.code}).json()["product"]["id"] == p["id"]
    dis = owner.post(f"/api/product-codes/{old.id}/disable", json={"reason": "Wrong again"})
    assert dis.status_code == 200
    assert owner.post(f"/api/products/{other['id']}/codes", json={"kind": "barcode", "code": o.code}).status_code == 201
    r = owner.post(f"/api/product-codes/{old.id}/activate")
    assert r.status_code == 409 and "Other" in r.json()["detail"]
    acts = [h["action"] for h in owner.get(f"/api/product-codes/{old.id}").json()["history"]]
    assert acts == ["PRODUCT_CODE_ADD", "PRODUCT_CODE_DISABLE", "PRODUCT_CODE_ACTIVATE", "PRODUCT_CODE_DISABLE"]
