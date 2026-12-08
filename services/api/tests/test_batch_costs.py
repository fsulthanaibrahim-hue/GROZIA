"""Purchase cost on every batch: required on goods received and opening stock, kept per batch (a second delivery at a
different cost never overwrites the first), carried across a Godown -> Store move with the value conserved, and an
authorised way to record a cost that was never captured (whole purchase lot, audit with old/new values, a labelled
ledger adjustment, nothing rewritten; refused for Cashiers and for batches on a posted supplier invoice)."""
from decimal import Decimal

import pytest
from sqlalchemy import func

from app import models
from app.services import finance

TODAY = finance.today_ist()


@pytest.fixture
def world(db, login):
    owner, manager, acc, cashier = login("owner"), login("manager"), login("accountant"), login("cashier")
    return {"owner": owner, "manager": manager, "acc": acc, "cashier": cashier}


def new_product(owner, name, **extra):
    r = owner.post("/api/products", json={"name": name, "category": "Grocery", "price": 100, "gst_rate": 5, **extra})
    return r


def receive(owner, pid, qty, cost, number, location="godown"):
    r = owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "quantity": qty, "unit_cost": cost,
                                                                "batch_number": number, "location": location})
    assert r.status_code == 200, r.text
    return r.json()["batch"]["id"]


def godown(owner, name):
    g = owner.get("/api/inventory/locations/godown", params={"page": 1, "page_size": 50}).json()
    return g, next(i for i in g["items"] if i["name"] == name)


def value(db, location_id, pid):
    B = models.StockBatch
    return sum(Decimal(b.unit_cost) * b.remaining_quantity
               for b in db.query(B).filter(B.product_id == pid, B.location_id == location_id, B.remaining_quantity > 0) if b.unit_cost is not None)


def test_cost_is_required_and_opening_stock_keeps_it(world, db):
    owner = world["owner"]
    r = new_product(owner, "Tea 250g", opening_stock={"quantity": 10, "location": "godown"})      # no cost anywhere
    assert r.status_code == 422 and "purchase cost" in r.json()["detail"]
    assert db.query(models.Product).filter_by(name="Tea 250g").count() == 0                     # nothing saved
    r = new_product(owner, "Tea 250g", cost_price=80, opening_stock={"quantity": 10, "location": "godown", "batch_number": "T-1"})
    assert r.status_code == 200, r.text
    assert db.get(models.StockBatch, r.json()["batch"]["id"]).unit_cost == Decimal("80.00")     # the form's purchase cost
    r = new_product(owner, "Coffee 200g", cost_price=150, opening_stock={"quantity": 4, "unit_cost": "145.50", "location": "godown"})
    assert db.get(models.StockBatch, r.json()["batch"]["id"]).unit_cost == Decimal("145.50")    # the delivery's own cost wins
    pid = r.json()["id"]
    r = owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "quantity": 5, "location": "godown"})
    assert r.status_code == 422 and "purchase cost" in r.text


def test_each_batch_keeps_its_cost_and_moves_conserve_value(world, db):
    owner = world["owner"]
    pid = new_product(owner, "Dal 1kg", cost_price=100, opening_stock={"quantity": 10, "location": "godown", "batch_number": "D1"}).json()["id"]
    d2 = receive(owner, pid, 20, "110", "D2")
    d1 = db.query(models.StockBatch.id).filter_by(batch_number="D1").scalar()
    db.expire_all()
    assert (db.get(models.StockBatch, d1).unit_cost, db.get(models.StockBatch, d2).unit_cost) == (Decimal("100.00"), Decimal("110.00"))
    g, row = godown(owner, "Dal 1kg")
    assert row["stock_value"] == 3200.0 and row["units_without_cost"] == 0 and row["batches_without_cost"] == 0
    assert sorted((b["batch_number"], b["unit_cost"], b["stock_value"]) for b in row["batches"]) == [("D1", 100.0, 1000.0), ("D2", 110.0, 2200.0)]
    before = value(db, models.GODOWN_ID, pid) + value(db, models.STORE_ID, pid)
    r = owner.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "reason": "Shelf", "move_now": True,
                                           "items": [{"product_id": pid, "quantity": 15, "batch_id": d2}]})
    assert r.status_code in (200, 201), r.text
    db.expire_all()
    g_val, s_val = value(db, models.GODOWN_ID, pid), value(db, models.STORE_ID, pid)
    assert g_val == Decimal("1550.00") and s_val == Decimal("1650.00") and g_val + s_val == before   # 15 x 110 moved, not doubled
    moved = db.query(models.StockBatch).filter_by(location_id=models.STORE_ID, product_id=pid).one()
    assert (moved.batch_number, moved.unit_cost, moved.source_batch_id) == ("D2", Decimal("110.00"), d2)
    _, row = godown(owner, "Dal 1kg")
    assert row["stock_value"] == 1550.0 and row["quantity"] == 15


def test_record_a_missing_cost_for_the_whole_lot(world, db):
    owner, acc, manager, cashier = world["owner"], world["acc"], world["manager"], world["cashier"]
    # as in the existing records: the lot was received while the cost was optional (no cost, so no ledger posting)
    from app.schemas.inventory import StockEntryIn
    from app.services.stock import apply_entry
    pid = new_product(owner, "Salt 1kg", cost_price=20).json()["id"]
    p = db.get(models.Product, pid)
    apply_entry(db, p, StockEntryIn(kind="count", quantity=0, location="godown"), "owner@test.local")
    legacy = StockEntryIn.model_construct(**{**StockEntryIn(kind="count", quantity=0).model_dump(), "kind": "received", "quantity": 30,
                                             "location": "godown", "batch_number": "S1", "unit_cost": None})
    apply_entry(db, p, legacy, "owner@test.local")
    db.commit()
    s1 = db.query(models.StockBatch.id).filter_by(batch_number="S1").scalar()
    assert db.query(models.JournalEntry).filter_by(source_type="stock_receipt").count() == 0
    r = owner.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "reason": "Shelf", "move_now": True,
                                           "items": [{"product_id": pid, "quantity": 10, "batch_id": s1}]})
    assert r.status_code in (200, 201), r.text
    g, row = godown(owner, "Salt 1kg")
    assert row["stock_value"] == 0 and row["units_without_cost"] == 20 and row["purchase_cost"] is None and row["batches_without_cost"] == 1
    assert g["totals"]["units_without_cost"] >= 20
    # Cashiers cannot; the Accountant (and Owner / Store Manager) can, with a reason
    assert cashier.put(f"/api/inventory/batches/{s1}/cost", json={"unit_cost": "18", "reason": "Invoice found"}).status_code == 403
    assert acc.put(f"/api/inventory/batches/{s1}/cost", json={"unit_cost": "18", "reason": "x"}).status_code == 422
    r = acc.put(f"/api/inventory/batches/{s1}/cost", json={"unit_cost": "18", "reason": "Supplier bill 4471 found"})
    assert r.status_code == 200, r.text
    out = r.json()
    store_batch = db.query(models.StockBatch.id).filter_by(product_id=pid, location_id=models.STORE_ID).scalar()
    assert sorted(out["updated_batches"]) == sorted([s1, store_batch]) and out["previous_cost"] is None and len(out["journal_entries"]) == 1
    db.expire_all()
    assert {b.unit_cost for b in db.query(models.StockBatch).filter_by(product_id=pid)} == {Decimal("18.00")}
    _, row = godown(owner, "Salt 1kg")
    assert row["stock_value"] == 360.0 and row["units_without_cost"] == 0                      # 20 left x 18
    # ledger: one labelled adjustment for the original delivery (30 x 18), balanced; nothing else rewritten
    e = db.query(models.JournalEntry).filter(models.JournalEntry.source_key.like(f"batch:{s1}:cost:%")).one()
    acc_key = {a.id: a.system_key for a in db.query(models.LedgerAccount)}
    lines = {(acc_key[ln.account_id], float(ln.debit), float(ln.credit)) for ln in db.query(models.JournalLine).filter_by(entry_id=e.id)}
    assert lines == {("inventory", 540.0, 0.0), ("grni", 0.0, 540.0)} and e.entry_date == TODAY
    dr, cr = db.query(func.sum(models.JournalLine.debit), func.sum(models.JournalLine.credit)).one()
    assert dr == cr
    log = db.query(models.AuditLog).filter_by(action="BATCH_COST_SET").one()
    assert log.old_value["unit_cost"] is None and log.new_value["unit_cost"] == "18.00" and log.reason == "Supplier bill 4471 found"
    # a correction later: only the difference is posted, as a new entry
    r = manager.put(f"/api/inventory/batches/{s1}/cost", json={"unit_cost": "19", "reason": "Freight per unit added"})
    assert r.status_code == 200 and r.json()["previous_cost"] == 18.0
    e2 = db.query(models.JournalEntry).filter(models.JournalEntry.source_key == f"batch:{s1}:cost:2").one()
    assert {float(ln.debit) for ln in db.query(models.JournalLine).filter_by(entry_id=e2.id)} == {30.0, 0.0}
    assert manager.put(f"/api/inventory/batches/{s1}/cost", json={"unit_cost": "19", "reason": "again"}).status_code == 409


def test_invoiced_batch_cost_is_corrected_through_the_invoice(world, db):
    owner, acc = world["owner"], world["acc"]
    v = acc.post("/api/vendors", json={"company_name": "Grain Traders"}).json()
    pid = new_product(owner, "Rice 5kg", cost_price=400).json()["id"]
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0, "location": "godown"})
    r = owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "received", "quantity": 10, "unit_cost": "400",
                                                                "vendor_id": v["id"], "location": "godown"})
    bid = r.json()["batch"]["id"]
    inv = acc.post(f"/api/vendors/{v['id']}/invoices", json={"invoice_number": "GT-1", "invoice_date": str(TODAY),
                                                            "lines": [{"batch_id": bid, "quantity": 10, "unit_cost": "400", "gst_rate": "5"}]})
    assert inv.status_code == 201, inv.text
    entries = db.query(models.JournalEntry).count()
    r = acc.put(f"/api/inventory/batches/{bid}/cost", json={"unit_cost": "390", "reason": "cheaper"})
    assert r.status_code == 409 and "invoice GT-1" in r.json()["detail"]
    assert db.query(models.JournalEntry).count() == entries and db.get(models.StockBatch, bid).unit_cost == Decimal("400.00")
