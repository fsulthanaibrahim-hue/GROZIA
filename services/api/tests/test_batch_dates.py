"""Batch dates: the expiry date must be strictly later than the manufacturing date - on every way a batch gets its dates
(shelf batch, goods received, opening stock of a new product, editing a batch) and in the database itself. Either date
may still be left empty."""
from datetime import date, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app import models
from tests.conftest import TODAY

MSG = "Expiry date must be later than manufacturing date."
MFG = date(2026, 11, 1)
CASES = [(date(2026, 11, 2), True), (date(2026, 11, 1), False), (date(2026, 10, 31), False)]  # (expiry, accepted)


@pytest.fixture
def shop(db, login):
    owner = login("owner")
    pid = owner.post("/api/products", json={"name": "Milk 1L", "category": "Dairy", "price": 60}).json()["id"]
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 30})
    return {"owner": owner, "pid": pid}


@pytest.mark.parametrize("expiry,ok", CASES)
def test_shelf_batch(shop, expiry, ok):
    r = shop["owner"].post(f"/api/inventory/products/{shop['pid']}/batches",
                           json={"quantity": 2, "manufactured_on": str(MFG), "expires_on": str(expiry)})
    assert r.status_code == (201 if ok else 422), r.text
    if not ok:
        assert MSG in r.text


@pytest.mark.parametrize("expiry,ok", CASES)
def test_edit_batch(shop, expiry, ok):
    o = shop["owner"]
    bid = o.post(f"/api/inventory/products/{shop['pid']}/batches",
                 json={"quantity": 2, "batch_number": "B1", "manufactured_on": str(MFG), "expires_on": "2026-12-31"}).json()["id"]
    r = o.patch(f"/api/inventory/batches/{bid}", json={"batch_number": "B1", "manufactured_on": str(MFG), "expires_on": str(expiry)})
    assert r.status_code == (200 if ok else 422), r.text
    if not ok:
        assert MSG in r.text


def test_received_stock_and_opening_stock(shop):
    o = shop["owner"]
    mfg = TODAY - timedelta(days=3)
    for expiry, ok in ((TODAY + timedelta(days=30), True), (mfg, False), (mfg - timedelta(days=1), False)):
        r = o.post(f"/api/inventory/products/{shop['pid']}/stock",
                   json={"kind": "received", "unit_cost": 10, "quantity": 5, "manufactured_on": str(mfg), "expires_on": str(expiry)})
        assert r.status_code == (200 if ok else 422), (expiry, r.text)
    r = o.post("/api/products", json={"name": "Curd", "category": "Dairy", "price": 30,
                                      "opening_stock": {"quantity": 5, "manufactured_on": str(mfg), "expires_on": str(mfg)}})
    assert r.status_code == 422 and MSG in r.text


def test_either_date_may_be_empty(shop):
    o = shop["owner"]
    assert o.post(f"/api/inventory/products/{shop['pid']}/batches", json={"quantity": 1, "manufactured_on": str(MFG)}).status_code == 201
    assert o.post(f"/api/inventory/products/{shop['pid']}/batches", json={"quantity": 1, "expires_on": "2026-12-31"}).status_code == 201


def test_the_database_refuses_it_too(shop, db):
    b = models.StockBatch(product_id=shop["pid"], batch_number="RAW", manufactured_on=MFG, expires_on=MFG,
                          received_quantity=1, remaining_quantity=1, received_on=TODAY)
    db.add(b)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_rejected_batches_change_no_stock(shop, db):
    o = shop["owner"]
    before = o.get(f"/api/inventory/products/{shop['pid']}/batches").json()
    o.post(f"/api/inventory/products/{shop['pid']}/batches", json={"quantity": 2, "manufactured_on": str(MFG), "expires_on": str(MFG)})
    db.expire_all()
    assert db.get(models.Product, shop["pid"]).stock_quantity == 30
    assert o.get(f"/api/inventory/products/{shop['pid']}/batches").json() == before
