"""The two-location Inventory page: Godown and Store lists, moving a chosen batch between them (Owner: at once;
Store Manager: only after the Owner approves), expired stock never moved, POS selling Store stock only (with a hint
when the Godown has more), archive rules, the stock ledger, the summary cards, the expiry plan and role permissions."""
import uuid
from datetime import timedelta

import pytest

from app import models
from app.services import finance

TODAY = finance.today_ist()


@pytest.fixture
def owner(login):
    return login("owner")


def product(owner, name="Rice 1kg", reorder_level=5, unit="kg"):
    r = owner.post("/api/products", json={"name": name, "category": "Grocery", "price": 80, "reorder_level": reorder_level, "unit": unit})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def entry(client, pid, **kw):
    if kw.get("kind") == "received":
        kw.setdefault("unit_cost", "10")  # goods received always carry a purchase cost
    r = client.post(f"/api/inventory/products/{pid}/stock", json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def stock(db, pid):
    db.expire_all()
    p = db.get(models.Product, pid)
    g = db.get(models.LocationStock, (pid, models.GODOWN_ID))
    return p.stock_quantity, (g.quantity if g else 0)


def batch_id(db, pid, number, location):
    return db.query(models.StockBatch.id).filter_by(product_id=pid, batch_number=number, location_id=location).scalar()


def rice(owner):
    """Rice: 20 kg in the Store (batch S-1, 40 days), 100 kg in the Godown (batch G-1, 60 days)."""
    pid = product(owner)
    entry(owner, pid, kind="count", quantity=0)
    entry(owner, pid, kind="received", quantity=20, batch_number="S-1", expires_on=str(TODAY + timedelta(days=40)),
          manufactured_on=str(TODAY - timedelta(days=10)))
    entry(owner, pid, kind="received", quantity=100, location="godown", batch_number="G-1", unit_cost="55",
          expires_on=str(TODAY + timedelta(days=60)), manufactured_on=str(TODAY - timedelta(days=5)))
    return pid


def move(client, pid, qty, batch, frm="godown", to="store", **kw):
    body = {"from_location": frm, "to_location": to, "items": [{"product_id": pid, "quantity": qty, "batch_id": batch}],
            "reason": "Needed on the shelf", **kw}
    return client.post("/api/transfers", json=body)


def test_godown_and_store_lists_are_separate(owner, db):
    pid = rice(owner)
    g = owner.get("/api/inventory/locations/godown", params={"page": 1, "page_size": 20}).json()
    s = owner.get("/api/inventory/locations/store", params={"page": 1, "page_size": 20}).json()
    gi, si = g["items"][0], s["items"][0]
    assert (gi["id"], gi["quantity"], gi["unit"], gi["other_location_quantity"]) == (pid, 100, "kg", 20)
    assert [(b["batch_number"], b["location"], b["remaining_quantity"]) for b in gi["batches"]] == [("G-1", "Godown", 100)]
    assert gi["purchase_cost"] == 55.0 and gi["last_received_at"] and gi["next_batch"]["manufactured_on"]
    assert (si["quantity"], si["other_location_quantity"], [b["batch_number"] for b in si["batches"]]) == (20, 100, ["S-1"])
    # a product received only into the Godown is not in the Store list
    other = product(owner, "Dal 1kg")
    entry(owner, other, kind="count", quantity=0)
    entry(owner, other, kind="received", quantity=10, location="godown")
    store = {x["name"]: x for x in owner.get("/api/inventory/locations/store", params={"page": 1, "page_size": 20}).json()["items"]}
    assert (store["Dal 1kg"]["quantity"], store["Dal 1kg"]["stock_status"]) == (0, "out")   # counted at 0: listed, out of stock
    hidden = {x["name"] for x in owner.get("/api/inventory/locations/store", params={"stock": "in_stock", "page": 1, "page_size": 20}).json()["items"]}
    assert "Dal 1kg" not in hidden and "Rice 1kg" in hidden                                  # only when asked


def test_owner_moves_30_from_godown_to_store_keeping_the_batch(owner, db):
    pid = rice(owner)
    g1 = batch_id(db, pid, "G-1", models.GODOWN_ID)
    rid = str(uuid.uuid4())
    r = move(owner, pid, 30, g1, move_now=True, client_request_id=rid)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "received" and r.json()["items"][0]["requested_batch"]["batch_number"] == "G-1"
    assert stock(db, pid) == (50, 70)
    # the batch arrived with the same number and dates; the Godown batch kept the rest
    src = db.get(models.StockBatch, g1)
    dst = db.query(models.StockBatch).filter_by(product_id=pid, batch_number="G-1", location_id=models.STORE_ID).one()
    assert (src.remaining_quantity, dst.remaining_quantity) == (70, 30)
    assert (dst.expires_on, dst.manufactured_on, dst.unit_cost) == (src.expires_on, src.manufactured_on, src.unit_cost)
    # a double click replays the first result instead of moving again
    again = move(owner, pid, 30, g1, move_now=True, client_request_id=rid)
    assert again.status_code == 201 and stock(db, pid) == (50, 70)
    # the ledger shows both sides with the batch and the transfer
    led = owner.get("/api/inventory/movements", params={"type": "transfer", "page": 1, "page_size": 10}).json()["items"]
    assert {(m["type"], m["from"], m["to"], m["change"], tuple(m["batches"])) for m in led} == {
        ("transfer_out", "Godown", "Store", -30, ("G-1",)), ("transfer_in", "Godown", "Store", 30, ("G-1",))}
    assert all(m["transfer"]["status"] == "Received" and m["by"] == "owner@test.local" for m in led)


def test_more_than_available_and_expired_batches_are_refused(owner, db):
    pid = rice(owner)
    g1 = batch_id(db, pid, "G-1", models.GODOWN_ID)
    r = move(owner, pid, 101, g1, move_now=True)
    assert r.status_code == 409 and "only 100" in r.json()["detail"]
    entry(owner, pid, kind="received", quantity=5, location="godown", batch_number="OLD", expires_on=str(TODAY + timedelta(days=1)))
    old = batch_id(db, pid, "OLD", models.GODOWN_ID)
    db.query(models.StockBatch).filter_by(id=old).update({"expires_on": TODAY - timedelta(days=1)})   # it has expired since
    db.commit()
    r = move(owner, pid, 5, old, move_now=True)
    assert r.status_code == 409 and "expired" in r.json()["detail"] and "Damage & Loss" in r.json()["detail"]
    assert move(owner, pid, 0, g1).status_code == 422
    assert stock(db, pid) == (20, 105)


def test_manager_move_waits_for_the_owner(owner, login, db):
    pid = rice(owner)
    manager = login("manager")
    g1 = batch_id(db, pid, "G-1", models.GODOWN_ID)
    assert move(manager, pid, 30, g1, move_now=True).status_code == 403       # cannot skip the approval
    r = move(manager, pid, 30, g1)
    assert r.status_code == 201 and r.json()["status"] == "pending_approval"
    assert stock(db, pid) == (20, 100)                                          # nothing moved yet
    tid = r.json()["id"]
    assert manager.post(f"/api/transfers/{tid}/approve", json={}).status_code == 403
    assert owner.post(f"/api/transfers/{tid}/approve", json={}).status_code == 200
    assert manager.post(f"/api/transfers/{tid}/dispatch", json={}).status_code == 200
    assert manager.post(f"/api/transfers/{tid}/receive", json={"items": [{"product_id": pid, "received": 30}]}).status_code == 200
    assert stock(db, pid) == (50, 70)
    assert db.query(models.StockBatch).filter_by(product_id=pid, batch_number="G-1", location_id=models.STORE_ID).one().remaining_quantity == 30


def test_store_back_to_godown_keeps_batch_and_expiry(owner, db):
    pid = rice(owner)
    s1 = batch_id(db, pid, "S-1", models.STORE_ID)
    r = move(owner, pid, 10, s1, frm="store", to="godown", move_now=True, reason="Close to expiry: keep back")
    assert r.status_code == 201, r.text
    assert stock(db, pid) == (10, 110)
    back = db.query(models.StockBatch).filter_by(product_id=pid, batch_number="S-1", location_id=models.GODOWN_ID).one()
    assert back.remaining_quantity == 10 and back.expires_on == TODAY + timedelta(days=40)


def test_pos_sells_store_stock_only_with_a_godown_hint(owner, login, db):
    pid = rice(owner)
    cashier = login("cashier")
    cashier.post("/api/shifts/open", json={"opening_cash": 0})
    row = cashier.get("/api/billing/products", params={"q": "Rice"}).json()[0]
    assert (row["stock"], row["godown_available"]) == (20, True)
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A", "payment_method": "cash",
                                                     "amount_tendered": 5000, "items": [{"product_id": pid, "quantity": 21}]})
    assert r.status_code == 409 and "only 20 left" in r.json()["detail"]
    assert "Additional stock of Rice 1kg is in the Godown: request a transfer to the Store." in r.json()["detail"]
    g1 = batch_id(db, pid, "G-1", models.GODOWN_ID)
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A", "payment_method": "cash",
                                                     "amount_tendered": 5000, "items": [{"product_id": pid, "quantity": 1, "batch_id": g1}]})
    assert r.status_code == 409 and "in the Godown" in r.json()["detail"]
    r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A", "payment_method": "cash",
                                                     "amount_tendered": 5000, "items": [{"product_id": pid, "quantity": 5}]})
    assert r.status_code == 200, r.text
    assert stock(db, pid) == (15, 100)                                          # Godown untouched
    assert db.get(models.StockBatch, batch_id(db, pid, "S-1", models.STORE_ID)).remaining_quantity == 15   # batch-level sale
    sale = owner.get("/api/inventory/movements", params={"type": "sale", "page": 1, "page_size": 10}).json()["items"][0]
    assert (sale["from"], sale["to"], sale["change"], sale["batches"]) == ("Store", "Customer", -5, ["S-1"])


def test_archive_needs_empty_locations(owner, db):
    pid = rice(owner)
    r = owner.delete(f"/api/products/{pid}")
    assert r.status_code == 409 and "20 in the Store and 100 in the Godown" in r.json()["detail"]
    entry(owner, pid, kind="count", quantity=0, reason="Written off")
    entry(owner, pid, kind="count", quantity=0, location="godown", reason="Written off")
    assert owner.delete(f"/api/products/{pid}").status_code == 200
    assert db.get(models.Product, pid).is_active is False                       # archived, history kept
    assert owner.get(f"/api/inventory/products/{pid}/stock", params={"page": 1, "page_size": 10}).json()["total"] >= 4


def test_overview_counts_per_unit(owner, db):
    rice(owner)
    milk = product(owner, "Milk 1L", unit="litre")
    entry(owner, milk, kind="count", quantity=3)
    o = owner.get("/api/inventory/overview").json()
    assert o["active_products"] == 2
    assert {(u["unit"], u["quantity"]) for u in o["store"]["units"]} == {("kg", 20), ("litre", 3)}   # never one mixed total
    assert o["godown"]["units"] == [{"unit": "kg", "quantity": 100, "products": 1}]
    assert o["low_stock"] == 1 and o["restock_from_godown"] == 0 and o["pending_transfers"]["total"] == 0


def test_expiry_plan_suggests_without_moving(owner, db):
    pid = product(owner, "Curd")
    entry(owner, pid, kind="count", quantity=0)
    entry(owner, pid, kind="received", quantity=10, batch_number="STORE-LATE", expires_on=str(TODAY + timedelta(days=40)))
    entry(owner, pid, kind="received", quantity=10, location="godown", batch_number="GOD-SOON", expires_on=str(TODAY + timedelta(days=2)))
    entry(owner, pid, kind="received", quantity=4, location="godown", batch_number="GOD-OLD", expires_on=str(TODAY + timedelta(days=1)))
    db.query(models.StockBatch).filter_by(batch_number="GOD-OLD").update({"expires_on": TODAY - timedelta(days=3)})
    db.commit()
    plan = owner.get("/api/inventory/expiry-plan", params={"page": 1, "page_size": 20}).json()
    adv = {i["batch_number"]: (i["bucket"], i["advice"]["action"]) for i in plan["items"]}
    assert adv == {"GOD-OLD": ("expired", "write_off"), "GOD-SOON": ("expiring_7", "move_to_store"), "STORE-LATE": ("valid", "none")}
    assert plan["counts"]["expired"] == 1 and plan["counts"]["expiring_7"] == 1
    only = owner.get("/api/inventory/expiry-plan", params={"bucket": "expired", "page": 1, "page_size": 20}).json()["items"]
    assert [i["batch_number"] for i in only] == ["GOD-OLD"]
    assert stock(db, pid) == (10, 14)                                           # suggestions never move stock


def test_role_permissions(owner, login, db):
    pid = rice(owner)
    cashier, accountant = login("cashier"), login("accountant")
    for path in ("/api/inventory/locations/godown", "/api/inventory/overview", "/api/inventory/movements", "/api/inventory/expiry-plan"):
        assert cashier.get(path).status_code == 403, path
    store = cashier.get("/api/inventory/locations/store", params={"page": 1, "page_size": 10}).json()["items"][0]
    assert "purchase_cost" not in store and all("unit_cost" not in b for b in store["batches"])
    g1 = batch_id(db, pid, "G-1", models.GODOWN_ID)
    assert move(cashier, pid, 1, g1).status_code == 403
    assert move(accountant, pid, 1, g1).status_code == 403
    assert cashier.delete(f"/api/products/{pid}").status_code == 403
    assert stock(db, pid) == (20, 100)


def test_zero_stock_products_stay_listed_in_the_godown(owner, db):
    """Godown 100 Biscuit -> all 100 moved to the Store: Biscuit stays in the Godown list at 0 (out of stock) with its
    batch history; new stock can be added and moved again."""
    pid = product(owner, "Biscuit", unit="piece")
    entry(owner, pid, kind="count", quantity=0)
    entry(owner, pid, kind="received", quantity=100, location="godown", batch_number="BIS-1", expires_on=str(TODAY + timedelta(days=50)))
    b1 = batch_id(db, pid, "BIS-1", models.GODOWN_ID)
    assert move(owner, pid, 100, b1, move_now=True).status_code == 201
    assert stock(db, pid) == (100, 0)
    g = {x["name"]: x for x in owner.get("/api/inventory/locations/godown", params={"page": 1, "page_size": 20}).json()["items"]}
    row = g["Biscuit"]
    assert (row["quantity"], row["stock_status"], row["batches"]) == (0, "out", [])
    assert row["last_batch"]["batch_number"] == "BIS-1" and row["last_batch"]["remaining_quantity"] == 0
    assert db.get(models.StockBatch, b1) is not None and db.get(models.LocationStock, (pid, models.GODOWN_ID)) is not None
    out = owner.get("/api/inventory/locations/godown", params={"stock": "out", "page": 1, "page_size": 20}).json()["items"]
    assert [x["name"] for x in out] == ["Biscuit"]
    # a new batch for the same product, then move again
    entry(owner, pid, kind="received", quantity=40, location="godown", batch_number="BIS-2", unit_cost="9")
    assert stock(db, pid) == (100, 40)
    assert move(owner, pid, 15, batch_id(db, pid, "BIS-2", models.GODOWN_ID), move_now=True).status_code == 201
    assert stock(db, pid) == (115, 25)
    hist = owner.get("/api/inventory/movements", params={"product_id": pid, "page": 1, "page_size": 20}).json()["items"]
    assert [m["type"] for m in hist][:2] == ["transfer_in", "transfer_out"] and len(hist) == 7


def test_new_product_received_into_the_godown_can_be_moved_to_the_store(owner, login, db):
    """A product created without opening stock and received only into the Godown has no Store history: its first
    transfer starts the Store at 0. A product sold while never counted still has to be counted first."""
    r = owner.post("/api/products", json={"name": "Toor Dal 1kg", "category": "Grocery", "price": 160})
    pid = r.json()["id"]
    assert db.get(models.Product, pid).stock_quantity is None
    entry(owner, pid, kind="received", quantity=10, location="godown", batch_number="TD-1")
    r = move(owner, pid, 10, batch_id(db, pid, "TD-1", models.GODOWN_ID), move_now=True)
    assert r.status_code == 201, r.text
    assert stock(db, pid) == (10, 0)
    # never counted but already sold at the till: the shelf quantity is unknown, so a count is required first
    sold = owner.post("/api/products", json={"name": "Loose Sugar", "category": "Grocery", "price": 50}).json()["id"]
    cashier = login("cashier")
    assert cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "A", "payment_method": "cash",
                                                        "amount_tendered": 100, "items": [{"product_id": sold, "quantity": 1}]}).status_code == 200
    entry(owner, sold, kind="received", quantity=5, location="godown", batch_number="LS-1")
    r = move(owner, sold, 5, batch_id(db, sold, "LS-1", models.GODOWN_ID), move_now=True)
    assert r.status_code == 409 and "never counted" in r.json()["detail"]
