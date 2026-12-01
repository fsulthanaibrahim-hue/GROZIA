"""Automatic codes: every new product is saved together with one unique QR code and one unique barcode (both real
product_codes rows), each scans to that product in inventory and at the POS, and nothing is saved when either fails."""
import pytest

from app import models
from app.services import codes


@pytest.fixture
def owner(login):
    return login("owner")


def create(client, **kw):
    return client.post("/api/products", json={"name": "Dairy Milk", "category": "Snacks", "price": 40, **kw})


def test_new_product_gets_a_qr_code_and_a_barcode(owner, login, db):
    r = create(owner)
    assert r.status_code == 200, r.text
    p = r.json()
    by_kind = {c["kind"]: c for c in p["codes"]}
    assert set(by_kind) == {"qr", "barcode"} and len(p["codes"]) == 2
    qr, bc = by_kind["qr"], by_kind["barcode"]
    assert qr["code"].startswith("GRZ-QR-") and qr["generated"] and qr["batch_id"] is None
    assert bc["symbology"] == "ean13" and codes.detect(bc["code"]) == "ean13" and bc["is_primary"] and bc["batch_id"] is None
    # saved as rows in PostgreSQL (not only drawn), linked to the product, and mirrored as its barcode
    db.expire_all()
    rows = db.query(models.ProductCode).filter_by(product_id=p["id"], is_active=True).all()
    assert sorted((r.kind, r.code) for r in rows) == sorted([("qr", qr["code"]), ("barcode", bc["code"])])
    assert db.get(models.Product, p["id"]).barcode == bc["code"]
    # both identify the same product: inventory lookup and POS scan
    cashier = login("cashier")
    for code in (qr["code"], bc["code"]):
        assert owner.get("/api/codes/lookup", params={"code": code}).json()["product"]["id"] == p["id"]
        s = cashier.get("/api/billing/products/scan", params={"code": code})
        assert s.status_code == 200 and s.json()["product"]["id"] == p["id"], s.text
    # a second product gets different codes
    other = {c["kind"]: c["code"] for c in create(owner, name="Five Star").json()["codes"]}
    assert other["qr"] != qr["code"] and other["barcode"] != bc["code"]
    assert db.query(models.Product).count() == 2


def test_codes_on_the_pack_are_used_instead_of_generated_ones(owner):
    p = create(owner, barcode="8901234567890", qr_code="https://brand.example/p/77").json()
    assert sorted((c["kind"], c["code"], c["generated"]) for c in p["codes"]) == [
        ("barcode", "8901234567890", False), ("qr", "https://brand.example/p/77", False)]
    # only the barcode given: the QR code is still generated
    q = create(owner, name="Bread", barcode="8901234567807").json()
    assert {c["kind"]: c["generated"] for c in q["codes"]} == {"barcode": False, "qr": True}


def test_nothing_is_saved_when_a_code_cannot_be_saved(owner, db):
    first = create(owner).json()
    taken_qr = next(c["code"] for c in first["codes"] if c["kind"] == "qr")
    products, code_rows = db.query(models.Product).count(), db.query(models.ProductCode).count()
    r = create(owner, name="Copy", qr_code=taken_qr)                  # the QR code already belongs to Dairy Milk
    assert r.status_code == 409 and "Dairy Milk" in r.json()["detail"]
    r = create(owner, name="Copy", barcode="8901234567891")           # wrong check digit
    assert r.status_code == 422
    db.expire_all()
    assert db.query(models.Product).count() == products and db.query(models.ProductCode).count() == code_rows
    assert db.query(models.AuditLog).filter_by(action="CREATE_PRODUCT").count() == 1


def test_cashier_cannot_add_products(login):
    assert create(login("cashier")).status_code == 403
