"""Several QR codes (and barcodes) on one product: a second and third QR code are accepted, the same code again on the same
product is a clear duplicate, another product's code is refused naming its owner, QR links are compared exactly
(case-sensitive) while barcodes ignore capitals, and the database index enforces the same rule."""
import pytest
from sqlalchemy.exc import IntegrityError

from app import models
from app.services import codes

QR1, QR2, QR3 = "https://q.me-qr.com/s4l451w2", "https://q.me-qr.com/k9TzQ1", "https://q.me-qr.com/p0Lx77"


@pytest.fixture
def owner(login):
    return login("owner")


def product(owner, name, **kw):
    r = owner.post("/api/products", json={"name": name, "category": "Snacks", "price": 20, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def add_qr(client, pid, code):
    return client.post(f"/api/products/{pid}/codes", json={"kind": "qr", "code": code})


def test_three_qr_codes_on_lays_then_duplicate_and_other_product(owner, login, db):
    lays = product(owner, "Lays", qr_code=QR1)                          # 1. the first QR code (with the product)
    assert add_qr(owner, lays["id"], QR2).status_code == 201            # 2. a different second one
    assert add_qr(owner, lays["id"], QR3).status_code == 201            # 3. a third
    qrs = [c["code"] for c in owner.get(f"/api/products/{lays['id']}/codes").json() if c["kind"] == "qr"]
    assert sorted(qrs) == sorted([QR1, QR2, QR3])
    assert db.query(models.Product).count() == 1                        # no extra product, nothing overwritten

    r = add_qr(owner, lays["id"], QR2)                                  # 4. the same one again on Lays
    assert r.status_code == 409 and r.json()["detail"].startswith("Duplicate:") and "Lays's QR codes" in r.json()["detail"]
    assert db.query(models.ProductCode).filter_by(product_id=lays["id"], kind="qr").count() == 3

    kurkure = product(owner, "Kurkure")
    r = add_qr(owner, kurkure["id"], QR1)                               # 5. Lays' code on another product
    assert r.status_code == 409 and "already registered to Lays" in r.json()["detail"]
    r = owner.post("/api/products", json={"name": "Copy", "category": "Snacks", "price": 5, "qr_code": QR3})
    assert r.status_code == 409 and "Lays" in r.json()["detail"]
    assert db.query(models.Product).count() == 2                        # the refused new product was not saved

    cashier = login("cashier")                                          # 6. every code scans to Lays, inventory and POS
    for code in (QR1, QR2, QR3):
        assert owner.get("/api/codes/lookup", params={"code": code}).json()["product"]["id"] == lays["id"]
        s = cashier.get("/api/billing/products/scan", params={"code": code})
        assert s.status_code == 200 and s.json()["product"]["id"] == lays["id"], s.text


def test_check_endpoint_tells_duplicate_from_another_products_code(owner, login):
    lays = product(owner, "Lays", qr_code=QR1)
    other = product(owner, "Kurkure")
    chk = lambda **p: owner.get("/api/product-codes/check", params=p).json()  # noqa: E731
    assert chk(code=QR2, kind="qr", product_id=lays["id"]) == {"free": True, "same_product": False, "owner": None, "existing": None}
    same = chk(code=QR1, kind="qr", product_id=lays["id"])
    assert same["free"] is False and same["same_product"] is True and same["owner"]["name"] == "Lays"
    theirs = chk(code=QR1, kind="qr", product_id=other["id"])
    assert theirs["same_product"] is False and theirs["owner"]["id"] == lays["id"]
    assert chk(code=QR1, kind="qr")["owner"]["name"] == "Lays"                 # a new product (Add product form)
    assert login("cashier").get("/api/product-codes/check", params={"code": QR1, "kind": "qr"}).status_code == 403


def test_qr_links_are_case_sensitive_barcodes_are_not(owner, db):
    lays = product(owner, "Lays", qr_code=QR1)
    upper = "https://q.me-qr.com/S4L451W2"                              # a different short link: a different QR code
    assert add_qr(owner, lays["id"], upper).status_code == 201
    other = product(owner, "Kurkure", qr_code="https://q.me-qr.com/S4l451w2")
    for code, pid in ((QR1, lays["id"]), (upper, lays["id"]), ("https://q.me-qr.com/S4l451w2", other["id"])):
        assert owner.get("/api/codes/lookup", params={"code": code}).json()["product"]["id"] == pid
    # barcodes (Code 128 text) still ignore capitals, and a QR code may not shadow a barcode's text
    assert owner.post(f"/api/products/{lays['id']}/codes", json={"kind": "barcode", "code": "LAYS-50G", "symbology": "code128"}).status_code == 201
    r = owner.post(f"/api/products/{other['id']}/codes", json={"kind": "barcode", "code": "lays-50g", "symbology": "code128"})
    assert r.status_code == 409 and "Lays" in r.json()["detail"]
    assert add_qr(owner, other["id"], "lays-50g").status_code == 409
    # the database enforces it too, not only the API
    with pytest.raises(IntegrityError):
        db.add(models.ProductCode(product_id=other["id"], code=QR1, kind="qr", symbology="qr"))
        db.flush()
    db.rollback()
    with pytest.raises(IntegrityError):
        db.add(models.ProductCode(product_id=other["id"], code="Lays-50g", kind="barcode", symbology="code128"))
        db.flush()
    db.rollback()


def test_disabled_code_can_be_added_again_and_generation_skips_taken_values(owner, db):
    lays = product(owner, "Lays", qr_code=QR1)
    row = db.query(models.ProductCode).filter_by(code=QR1).one()
    assert owner.post(f"/api/product-codes/{row.id}/disable", json={"reason": "Sticker torn"}).status_code == 200
    assert add_qr(owner, lays["id"], QR1).status_code == 201           # an inactive record never blocks the value
    assert codes.check(db, QR1, "qr", lays["id"])["same_product"] is True
