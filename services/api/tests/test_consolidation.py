"""Moving all Store stock to the Godown: preview first (nothing changes), then one Owner-confirmed transfer that moves
every eligible batch separately (number, dates, cost kept; no-batch units too), keeps every total, leaves expired /
archived stock where it is, runs only once, refuses stale previews, and leaves POS / later transfers working."""
from datetime import timedelta

import pytest

from app import models
from app.services import finance

TODAY = finance.today_ist()


@pytest.fixture
def owner(login):
    return login("owner")


def entry(c, pid, **kw):
    if kw.get("kind") == "received":
        kw.setdefault("unit_cost", "10")  # goods received always carry a purchase cost
    r = c.post(f"/api/inventory/products/{pid}/stock", json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def product(owner, name, unit="piece"):
    return owner.post("/api/products", json={"name": name, "category": "Snacks", "price": 20, "unit": unit}).json()["id"]


def levels(db):
    db.expire_all()
    out = {}
    for p in db.query(models.Product).all():
        g = db.get(models.LocationStock, (p.id, models.GODOWN_ID))
        out[p.name] = (p.stock_quantity, g.quantity if g else 0)
    return out


@pytest.fixture
def shop(owner, db):
    """Biscuit: 3 batches in the Store (10 + 5 + 5) and 100 in the Godown. Cake: 7 counted without a batch + an expired
    batch of 3. Rice (kg): 5. Old: archived with 4."""
    bis = product(owner, "Biscuit")
    entry(owner, bis, kind="count", quantity=0)
    for num, n, days in (("B001", 10, 40), ("B002", 5, 80), ("B003", 5, 100)):
        entry(owner, bis, kind="received", quantity=n, batch_number=num, unit_cost="8.50",
              manufactured_on=str(TODAY - timedelta(days=5)), expires_on=str(TODAY + timedelta(days=days)))
    entry(owner, bis, kind="received", quantity=100, location="godown", batch_number="G100", expires_on=str(TODAY + timedelta(days=200)))
    cake = product(owner, "Cake")
    entry(owner, cake, kind="count", quantity=7)
    entry(owner, cake, kind="received", quantity=3, batch_number="OLD-C", expires_on=str(TODAY + timedelta(days=1)))
    db.query(models.StockBatch).filter_by(batch_number="OLD-C").update({"expires_on": TODAY - timedelta(days=2)})
    db.commit()
    rice = product(owner, "Rice", unit="kg")
    entry(owner, rice, kind="count", quantity=5)
    old = product(owner, "Old")
    entry(owner, old, kind="count", quantity=4)
    db.query(models.Product).filter_by(id=old).update({"is_active": False})
    db.commit()
    return {"bis": bis, "cake": cake, "rice": rice, "old": old}


def test_preview_changes_nothing_and_lists_exclusions(owner, shop, db):
    before = levels(db)
    pv = owner.get("/api/inventory/consolidation").json()
    assert levels(db) == before and pv["already_done"] is None
    moving = {m["name"]: (m["move"], m["unbatched_units"], [b["batch_number"] for b in m["batches"]]) for m in pv["moving"]}
    assert moving == {"Biscuit": (20, 0, ["B001", "B002", "B003"]), "Cake": (7, 7, []), "Rice": (5, 5, [])}
    assert pv["units_moving"] == 32 and pv["batches_moving"] == 3 and pv["moving_by_unit"] == {"piece": 27, "kg": 5}
    ex = {(e["name"], e["units"]) for e in pv["excluded"]}
    assert ex == {("Cake", 3), ("Old", 4)}                     # the expired batch and the archived product stay
    assert pv["store_after_by_unit"] == {"piece": 7, "kg": 0}


def test_execute_once_moves_every_batch_and_keeps_totals(owner, shop, db, login):
    before = levels(db)
    total = {k: sum(x or 0 for x in v) for k, v in before.items()}
    pv = owner.get("/api/inventory/consolidation").json()
    manager = login("manager")
    assert manager.post("/api/inventory/consolidation", json={"confirm": True, "expected_units": 32}).status_code == 403
    assert owner.post("/api/inventory/consolidation", json={"confirm": False, "expected_units": 32}).status_code == 422
    assert owner.post("/api/inventory/consolidation", json={"confirm": True, "expected_units": 31}).status_code == 409   # stale
    assert levels(db) == before
    r = owner.post("/api/inventory/consolidation", json={"confirm": True, "expected_units": pv["units_moving"]})
    assert r.status_code == 200, r.text
    t = r.json()
    assert (t["status"], t["from"]["name"], t["to"]["name"], t["reason"]) == ("received", "Store", "Godown", "Initial Store stock consolidation into Godown")
    assert t["totals"]["requested"] == t["totals"]["received"] == 32
    after = levels(db)
    assert after == {"Biscuit": (0, 120), "Cake": (3, 7), "Rice": (0, 5), "Old": (4, 0)}
    assert {k: sum(x or 0 for x in v) for k, v in after.items()} == total          # nothing created or lost
    # each batch arrived separately with its own dates and cost; the Store batches are used up, not deleted
    g = {b.batch_number: b for b in db.query(models.StockBatch).filter_by(product_id=shop["bis"], location_id=models.GODOWN_ID)}
    s = {b.batch_number: b for b in db.query(models.StockBatch).filter_by(product_id=shop["bis"], location_id=models.STORE_ID)}
    for num, n in (("B001", 10), ("B002", 5), ("B003", 5)):
        assert g[num].remaining_quantity == n and s[num].remaining_quantity == 0
        assert (g[num].expires_on, g[num].manufactured_on, g[num].unit_cost) == (s[num].expires_on, s[num].manufactured_on, s[num].unit_cost)
        assert g[num].source_batch_id == s[num].id
    assert g["G100"].remaining_quantity == 100                                     # not merged
    # ledger and transfer record
    moves = db.query(models.StockMovement).filter(models.StockMovement.transfer_id == t["id"]).all()
    assert sorted((m.movement_type, m.location_id, m.quantity_change) for m in moves if m.product_id == shop["bis"]) == [
        ("transfer_in", models.GODOWN_ID, 20), ("transfer_out", models.STORE_ID, -20)]
    assert owner.get("/api/transfers", params={"status": "received"}).json()["items"][0]["ref"] == t["ref"]
    # only once
    again = owner.post("/api/inventory/consolidation", json={"confirm": True, "expected_units": 32})
    assert again.status_code == 409 and t["ref"] in again.json()["detail"]
    assert owner.get("/api/inventory/consolidation").json()["already_done"]["ref"] == t["ref"]


def test_after_consolidation_pos_sells_store_only_and_transfers_work(owner, shop, db, login):
    pv = owner.get("/api/inventory/consolidation").json()
    owner.post("/api/inventory/consolidation", json={"confirm": True, "expected_units": pv["units_moving"]})
    cashier = login("cashier")
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A", "payment_method": "cash",
                                                     "amount_tendered": 100, "items": [{"product_id": shop["bis"], "quantity": 1}]})
    assert r.status_code == 409 and "Godown" in r.json()["detail"]
    b001 = db.query(models.StockBatch).filter_by(product_id=shop["bis"], batch_number="B001", location_id=models.GODOWN_ID).one()
    r = owner.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "reason": "Back on the shelf", "move_now": True,
                                           "items": [{"product_id": shop["bis"], "quantity": 4, "batch_id": b001.id}]})
    assert r.status_code == 201 and r.json()["status"] == "received"
    assert levels(db)["Biscuit"] == (4, 116)
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A", "payment_method": "cash",
                                                     "amount_tendered": 100, "items": [{"product_id": shop["bis"], "quantity": 1}]})
    assert r.status_code == 200, r.text
    assert levels(db)["Biscuit"] == (3, 116)
