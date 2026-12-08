"""Damage & Loss: quantities, purchase cost vs selling price, recovery, inventory and the ledger, end to end through the API.

Sunflower Oil 1L (from tests.test_vendors.world): selling price ₹180, product purchase cost ₹140, Store counted at 0.
Every expected value below is worked out by hand from the batches each test creates."""
import uuid
from decimal import Decimal

import pytest

from app import models
from app.services import damage, finance, inventory_views, stock
from app.schemas.inventory import StockEntryIn
from tests.test_vendors import receive, vendor, world  # noqa: F401  (fixture)

TODAY = finance.today_ist()


def line(pid, batch, qty, location="store", reason="leakage", **kw):
    return {"product_id": pid, "batch_id": batch, "location": location, "quantity": qty, "reason": reason, **kw}


def report(client, *lines, rid=None):
    r = client.post("/api/damage/batch", json={"client_request_id": str(rid or uuid.uuid4()), "items": list(lines)})
    assert r.status_code == 201, r.text
    return r.json()


def approve(owner, did, ok=200):
    r = owner.post(f"/api/damage/{did}/approve", json={})
    assert r.status_code == ok, r.text
    return r.json()


def entries(db, did=None, source=("damage", "damage_recovery")):
    """{source_key: {(account, debit, credit)}} for damage entries, and checks each one balances."""
    E, L = models.JournalEntry, models.JournalLine
    acc = {a.id: a.system_key for a in db.query(models.LedgerAccount)}
    q = db.query(E).filter(E.source_type.in_(source))
    out = {}
    for e in q:
        lines = db.query(L).filter_by(entry_id=e.id).all()
        assert sum(ln.debit for ln in lines) == sum(ln.credit for ln in lines), e.source_key   # debit = credit
        out[e.source_key] = {(acc[ln.account_id], float(ln.debit), float(ln.credit)) for ln in lines}
    return out


def account_balance(db, key):
    E, L = models.JournalEntry, models.JournalLine
    a = db.query(models.LedgerAccount).filter_by(system_key=key).one()
    d = sum((ln.debit for ln in db.query(L).filter_by(account_id=a.id)), Decimal(0))
    c = sum((ln.credit for ln in db.query(L).filter_by(account_id=a.id)), Decimal(0))
    return float(d - c)


def value(db, loc, pid):
    db.expire_all()
    return round(inventory_views.valuation(db, loc, [pid])[pid]["value"], 2)


@pytest.fixture
def oil(world, db):
    """Store: batch A 10 @ ₹140, batch B 10 @ ₹150. Godown: batch G 8 @ ₹100 (a different lot)."""
    owner, pid = world["owner"], world["pid"]
    a = receive(owner, pid, 10, cost="140", batch_number="A-1")
    b = receive(owner, pid, 10, cost="150", batch_number="B-1")
    owner.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 0, "location": "godown"})
    g = receive(owner, pid, 8, cost="100", batch_number="G-1", location="godown")
    return {**world, "a": a, "b": b, "g": g}


def test_form_shows_the_real_costs_prices_and_stock(oil, db):
    m, pid = oil["manager"], oil["pid"]
    info = m.get(f"/api/damage/product/{pid}").json()
    assert (info["selling_price"], info["purchase_cost"], info["gst_rate"], info["unit"]) == (180.0, 140.0, 5.0, "piece")
    st, gd = info["locations"]["store"], info["locations"]["godown"]
    assert st["quantity"] == 20 and gd["quantity"] == 8 and st["unbatched"]["quantity"] == 0
    assert [(b["batch_number"], b["unit_cost"], b["available"]) for b in st["batches"]] == [("A-1", 140.0, 10), ("B-1", 150.0, 10)]
    assert [(b["batch_number"], b["unit_cost"]) for b in gd["batches"]] == [("G-1", 100.0)]
    assert oil["cashier"].get(f"/api/damage/product/{pid}").status_code == 403


def test_godown_and_store_damage_each_from_its_own_location_batch_and_cost(oil, db):
    owner, m, pid = oil["owner"], oil["manager"], oil["pid"]
    store_before, godown_before = value(db, models.STORE_ID, pid), value(db, models.GODOWN_ID, pid)
    assert (store_before, godown_before) == (2900.0, 800.0)                 # 10x140 + 10x150 ; 8x100
    # (1) Godown: 3 of G-1 @ ₹100 = ₹300 cost; ₹540 at the selling price (information only)
    gd = report(m, line(pid, oil["g"], 3, location="godown", reason="handling_damage"))["items"][0]
    assert (gd["unit_cost"], gd["cost_value"], gd["potential_sales_value"], gd["unit_price"]) == (100.0, 300.0, 540.0, 180.0)
    # (2) Store: 2 of B-1 @ ₹150 = ₹300
    sd = report(m, line(pid, oil["b"], 2))["items"][0]
    assert sd["cost_value"] == 300.0 and sd["location"] == "Store"
    assert value(db, models.STORE_ID, pid) == 2900.0                        # nothing moves before approval
    approve(owner, gd["id"])
    approve(owner, sd["id"])
    db.expire_all()
    assert stock_at(db, pid) == (18, 5)                                     # Store 20-2, Godown 8-3: kept separate
    assert db.get(models.StockBatch, oil["g"]).remaining_quantity == 5 and db.get(models.StockBatch, oil["b"]).remaining_quantity == 8
    assert db.get(models.StockBatch, oil["a"]).remaining_quantity == 10     # the other batch is untouched
    # (13)(14) valuation falls by exactly the written-off cost, per location
    assert value(db, models.STORE_ID, pid) == 2900.0 - 300.0 and value(db, models.GODOWN_ID, pid) == 800.0 - 300.0
    je = entries(db)
    assert je[f"damage:{gd['id']}:write_off"] == {("write_off", 300.0, 0.0), ("inventory", 0.0, 300.0)}
    assert je[f"damage:{sd['id']}:write_off"] == {("write_off", 300.0, 0.0), ("inventory", 0.0, 300.0)}


def stock_at(db, pid):
    p = db.get(models.Product, pid)
    from app.services import locations
    return p.stock_quantity, locations.quantity(db, p, models.GODOWN_ID)


def test_several_products_and_batches_with_different_costs_in_one_submission(oil, db, login):
    owner, m, pid = oil["owner"], oil["manager"], oil["pid"]
    rice = owner.post("/api/products", json={"name": "Rice 5kg", "category": "Grocery", "price": 500, "cost_price": 420}).json()["id"]
    owner.post(f"/api/inventory/products/{rice}/stock", json={"kind": "count", "quantity": 0})
    r1 = receive(owner, rice, 6, cost="410.50", batch_number="R-1")
    out = report(m, line(pid, oil["a"], 2), line(pid, oil["b"], 3, reason="spoiled"), line(rice, r1, 1, reason="accidental_breakage"))
    # 2x140 + 3x150 + 1x410.50 = 280 + 450 + 410.50
    assert [i["cost_value"] for i in out["items"]] == [280.0, 450.0, 410.5]
    assert out["totals"] == {"damage_cost": 1140.5, "missing_cost_lines": 0, "potential_sales_value": 2*180 + 3*180 + 500.0}
    for i in out["items"]:
        approve(owner, i["id"])
    t = owner.get("/api/damage").json()["totals"]
    assert (t["damage_cost_total"], t["confirmed_recovery_total"], t["net_loss_total"]) == (1140.5, 0.0, 1140.5)
    assert t["ledger_net_loss"] == 1140.5 and t["ledger_matches"] is True
    # (16) Profit & Loss: Inventory Write-offs = the same net loss
    pl = oil["acc"].get("/api/ledger/pnl").json()
    assert next(x["amount"] for x in pl["cost_lines"] if x["name"] == "Inventory Write-offs") == 1140.5


def test_quantity_checks_never_allow_more_than_is_available(oil, db):
    m, pid = oil["manager"], oil["pid"]
    r = m.post("/api/damage", json=line(pid, oil["a"], 11))
    assert r.status_code == 409 and "only 10" in r.json()["detail"]
    # two lines of one submission on the same batch cannot add up to more than it holds; nothing is saved
    r = m.post("/api/damage/batch", json={"items": [line(pid, oil["a"], 6), line(pid, oil["a"], 5)]})
    assert r.status_code == 409 and db.query(models.DamageReport).count() == 0
    # (7) whole units only: no decimal quantity, no negative or zero
    for bad in (1.5, 0, -2):
        assert m.post("/api/damage", json=line(pid, oil["a"], bad)).status_code == 422
    # a batch at the other location, or of another product, is refused
    assert m.post("/api/damage", json=line(pid, oil["g"], 1)).status_code == 422
    # units waiting in a pending report are reserved
    report(m, line(pid, oil["a"], 7))
    r = m.post("/api/damage", json=line(pid, oil["a"], 4))
    assert r.status_code == 409 and "already reported" in r.json()["detail"]


def test_missing_cost_blocks_approval_until_a_verified_cost_is_recorded(oil, db):
    owner, m, acc, pid = oil["owner"], oil["manager"], oil["acc"], oil["pid"]
    nc = receive(owner, pid, 5, cost="1", batch_number="NC-1")
    db.query(models.StockBatch).filter_by(id=nc).update({"unit_cost": None})   # an old batch saved without a cost
    db.commit()
    d = report(m, line(pid, nc, 2))
    item = d["items"][0]
    assert item["cost_value"] is None and item["cost_missing"] is True and d["totals"]["missing_cost_lines"] == 1
    assert item["potential_sales_value"] == 360.0                          # the selling price is never used as the cost
    r = owner.post(f"/api/damage/{item['id']}/approve", json={})
    assert r.status_code == 409 and r.json()["detail"].startswith("Missing cost")
    db.expire_all()
    assert db.get(models.StockBatch, nc).remaining_quantity == 5 and not entries(db)     # nothing changed
    assert owner.get("/api/damage?missing_cost=true").json()["total"] == 1
    # an authorised user records the verified cost; then the approval values the units at it
    assert acc.put(f"/api/inventory/batches/{nc}/cost", json={"unit_cost": "120", "reason": "Supplier bill 77 found"}).status_code == 200
    done = approve(owner, item["id"])
    assert done["cost_value"] == 240.0 and entries(db)[f"damage:{item['id']}:write_off"] == {("write_off", 240.0, 0.0), ("inventory", 0.0, 240.0)}


def test_damage_approved_before_its_cost_was_known_is_written_off_when_the_cost_is_recorded(oil, db):
    """The live DMG-00001 case: approved while the batch had no cost, so nothing reached the ledger."""
    owner, acc, pid = oil["owner"], oil["acc"], oil["pid"]
    nc = receive(owner, pid, 15, cost="1", batch_number="CAKE-2")
    db.query(models.StockBatch).filter_by(id=nc).update({"unit_cost": None})
    db.commit()
    p = db.query(models.Product).filter_by(id=pid).with_for_update().one()
    key = uuid.uuid4()
    stock.apply_entry(db, p, StockEntryIn(kind="adjustment", quantity=-12, reason="Damaged (old)", batch_id=nc, client_request_id=key),
                      "owner@test.local")
    mv = db.query(models.StockMovement).filter_by(client_request_id=key).one()
    oid = db.query(models.User.id).filter_by(email="owner@test.local").scalar()
    legacy = models.DamageReport(product_id=pid, batch_id=nc, location_id=models.STORE_ID, quantity=12, reason="expired", status="approved",
                                 reported_by=oid, decided_by=oid, decided_at=models.utcnow(), movement_id=mv.id)
    db.add(legacy)
    db.commit()
    t = owner.get("/api/damage").json()["totals"]
    assert t["approved_missing_cost"] == 1 and t["net_loss_total"] == 0.0
    r = acc.put(f"/api/inventory/batches/{nc}/cost", json={"unit_cost": "55.25", "reason": "Verified from the bakery's bill"})
    assert r.status_code == 200
    je = entries(db)
    assert je[f"damage:{legacy.id}:write_off"] == {("write_off", 663.0, 0.0), ("inventory", 0.0, 663.0)}    # 12 x 55.25
    db.expire_all()
    assert float(db.get(models.DamageReport, legacy.id).cost_value) == 663.0
    # the batch cost entry debits Inventory for all 15 received; the catch-up credits the 12 damaged: 3 x 55.25 remain
    batch_je = [k for k in entries(db, source=("batch_cost",))]
    assert len(batch_je) == 1
    # a later correction moves the write-off by the difference only (12 x ₹4.75), as a new entry
    assert acc.put(f"/api/inventory/batches/{nc}/cost", json={"unit_cost": "60", "reason": "Corrected bill"}).status_code == 200
    assert entries(db)[f"damage:{legacy.id}:cost:1"] == {("write_off", 57.0, 0.0), ("inventory", 0.0, 57.0)}
    t = owner.get("/api/damage").json()["totals"]
    assert t["damage_cost_total"] == 720.0 and t["ledger_matches"] is True


def test_vendor_replacement_pending_then_received(oil, db):
    owner, m, acc, pid = oil["owner"], oil["manager"], oil["acc"], oil["pid"]
    v = vendor(acc)
    d = report(m, line(pid, oil["b"], 4, recovery_type="vendor_replacement", vendor_id=v["id"]))["items"][0]
    assert d["expected_quantity"] == 4 and d["recovery_status"] == "awaiting_approval"
    d = approve(owner, d["id"])
    # (9)(12) pending: written off in full; the expected replacement is shown as pending, never as recovered
    assert (d["cost_value"], d["recovered"], d["net_loss"], d["pending_recovery"]) == (600.0, 0.0, 600.0, 600.0)
    t = owner.get("/api/damage").json()["totals"]
    assert (t["net_loss_total"], t["confirmed_recovery_total"], t["pending_recovery_total"]) == (600.0, 0.0, 600.0)
    # only a Store Manager / the Owner receives goods; not more than were damaged
    rec = {"kind": "replacement", "quantity": 3, "location": "godown", "batch_number": "REP-1"}
    assert acc.post(f"/api/damage/{d['id']}/recoveries", json=rec).status_code == 403
    assert m.post(f"/api/damage/{d['id']}/recoveries", json={**rec, "quantity": 5}).status_code == 409
    godown_before = value(db, models.GODOWN_ID, pid)
    cid = str(uuid.uuid4())
    r = m.post(f"/api/damage/{d['id']}/recoveries", json={**rec, "client_request_id": cid})
    assert r.status_code == 201, r.text
    d = r.json()
    # (10) 3 units back into the Godown as a new batch at the damaged units' cost (₹150), loss reduced by ₹450
    assert (d["replaced_quantity"], d["recovered"], d["net_loss"], d["pending_recovery"]) == (3, 450.0, 150.0, 150.0)
    assert d["recovery_status"] == "partly_recovered" and d["recoveries"][0]["batch"]["location"] == "Godown"
    assert value(db, models.GODOWN_ID, pid) == godown_before + 450.0 and stock_at(db, pid)[1] == 8 + 3
    rep = db.query(models.DamageRecovery).one()
    je = entries(db)
    assert je[f"damage_recovery:{rep.id}"] == {("inventory", 450.0, 0.0), ("write_off", 0.0, 450.0)}
    # free goods are not owed to anyone: no Goods Received Not Invoiced entry for the replacement
    assert db.query(models.JournalEntry).filter_by(source_key=f"stock_movement:{rep.movement_id}:receipt").count() == 0
    # (17) the same submission again changes nothing
    assert m.post(f"/api/damage/{d['id']}/recoveries", json={**rec, "client_request_id": cid}).status_code == 201
    assert db.query(models.DamageRecovery).count() == 1 and stock_at(db, pid)[1] == 11
    # the replacement batch's cost is the damaged units' cost: it cannot be "corrected" into a GRNI entry
    assert acc.put(f"/api/inventory/batches/{rep.batch_id}/cost", json={"unit_cost": "10", "reason": "try"}).status_code == 409
    m.post(f"/api/damage/{d['id']}/recoveries", json={"kind": "replacement", "quantity": 1})
    final = owner.get(f"/api/damage/{d['id']}").json()
    assert (final["recovery_status"], final["net_loss"], final["pending_recovery"]) == ("recovered", 0.0, 0.0)
    t = owner.get("/api/damage").json()["totals"]
    assert (t["net_loss_total"], t["confirmed_recovery_total"], t["ledger_matches"]) == (0.0, 600.0, True)
    claims = acc.get(f"/api/vendors/{v['id']}").json()["damage_claims"]
    assert claims["recovered"] == 600.0 and claims["open_claims"] == 0


def test_vendor_compensation_money_and_credit_note(oil, db):
    owner, m, acc, pid = oil["owner"], oil["manager"], oil["acc"], oil["pid"]
    v = vendor(acc)
    d = report(m, line(pid, oil["a"], 5, recovery_type="vendor_compensation", vendor_id=v["id"], expected_amount="700"))["items"][0]
    # a recovery before approval, or for an own loss, is refused
    assert acc.post(f"/api/damage/{d['id']}/recoveries", json={"kind": "compensation", "amount": "100", "method": "cash"}).status_code == 409
    d = approve(owner, d["id"])
    assert (d["cost_value"], d["pending_recovery"]) == (700.0, 700.0)
    comp = {"kind": "compensation", "amount": "250.50", "method": "bank", "reference": "NEFT 991"}
    assert m.post(f"/api/damage/{d['id']}/recoveries", json=comp).status_code == 403              # money: Accountant / Owner
    assert acc.post(f"/api/damage/{d['id']}/recoveries", json={**comp, "amount": "700.01"}).status_code == 409  # more than the loss
    d = acc.post(f"/api/damage/{d['id']}/recoveries", json=comp).json()
    assert (d["compensation_received"], d["net_loss"], d["pending_recovery"]) == (250.5, 449.5, 449.5)
    rec = db.query(models.DamageRecovery).one()
    assert entries(db)[f"damage_recovery:{rec.id}"] == {("bank", 250.5, 0.0), ("write_off", 0.0, 250.5)}
    # (11) the rest as a supplier credit note: it reduces what the shop owes the vendor, and the vendor ledger still reconciles
    before = acc.get(f"/api/vendors/{v['id']}").json()["summary"]["outstanding"]
    d = acc.post(f"/api/damage/{d['id']}/recoveries", json={"kind": "compensation", "amount": "449.50", "method": "credit_note"}).json()
    assert d["recovery_status"] == "recovered" and d["net_loss"] == 0.0
    s = acc.get(f"/api/vendors/{v['id']}").json()["summary"]
    assert s["outstanding"] == before - 449.5 and s["damage_credit_notes"] == 449.5
    st = acc.get(f"/api/vendors/{v['id']}/ledger").json()
    assert any(r["type"] == "damage_credit" and r["debit"] == 449.5 for r in st["rows"]) and st["reconciled"] is True
    own = report(m, line(pid, oil["a"], 1))["items"][0]
    approve(owner, own["id"])
    assert acc.post(f"/api/damage/{own['id']}/recoveries", json={**comp, "amount": "10"}).status_code == 409
    # (8)(16) own loss ₹140 + compensated case ₹0 net: P&L write-offs = ₹140 = the page total = the ledger
    t = owner.get("/api/damage").json()["totals"]
    assert (t["damage_cost_total"], t["confirmed_recovery_total"], t["net_loss_total"], t["ledger_matches"]) == (840.0, 700.0, 140.0, True)
    pl = acc.get("/api/ledger/pnl").json()
    assert next(x["amount"] for x in pl["cost_lines"] if x["name"] == "Inventory Write-offs") == 140.0


def test_duplicate_submissions_and_approvals_never_count_twice(oil, db):
    owner, m, pid = oil["owner"], oil["manager"], oil["pid"]
    rid = uuid.uuid4()
    first = report(m, line(pid, oil["a"], 2), line(pid, oil["g"], 1, location="godown"), rid=rid)
    again = report(m, line(pid, oil["a"], 2), line(pid, oil["g"], 1, location="godown"), rid=rid)
    assert first["created"] is True and again["created"] is False
    assert [i["id"] for i in again["items"]] == [i["id"] for i in first["items"]] and db.query(models.DamageReport).count() == 2
    approve(owner, first["items"][0]["id"])
    approve(owner, first["items"][0]["id"], ok=409)
    db.expire_all()
    assert db.get(models.StockBatch, oil["a"]).remaining_quantity == 8
    assert len([k for k in entries(db) if k.startswith(f"damage:{first['items'][0]['id']}:")]) == 1
    # Inventory in the ledger still equals the stock value of every batch (all costs known, no sales in this test)
    db.expire_all()
    total = sum(value(db, loc, pid) for loc in (models.STORE_ID, models.GODOWN_ID))
    assert account_balance(db, "inventory") == total


def test_rejected_and_pending_reports_are_not_a_loss(oil, db):
    owner, m, pid = oil["owner"], oil["manager"], oil["pid"]
    a = report(m, line(pid, oil["a"], 1))["items"][0]
    b = report(m, line(pid, oil["b"], 1))["items"][0]
    owner.post(f"/api/damage/{b['id']}/reject", json={"note": "Found intact"})
    t = owner.get("/api/damage").json()["totals"]
    assert (t["pending"], t["rejected"], t["damage_cost_total"], t["net_loss_total"]) == (1, 1, 0.0, 0.0)
    assert not entries(db) and a["status"] == "pending"


def test_recording_a_batch_cost_refreshes_pending_reports_but_never_approved_ones(oil, db):
    """E3: a report waiting for approval shows the cost recorded after it was made (the page and the approve dialog read
    the report's figures); approved reports and their ledger entries are only moved by the catch-up entries, never edited."""
    owner, m, acc, pid = oil["owner"], oil["manager"], oil["acc"], oil["pid"]
    nc = receive(owner, pid, 6, cost="1", batch_number="NC-E3")
    db.query(models.StockBatch).filter_by(id=nc).update({"unit_cost": None})
    db.commit()
    pend = report(m, line(pid, nc, 2))["items"][0]
    assert pend["cost_missing"] is True and pend["cost_value"] is None
    # an approved report of another batch, with its write-off already posted
    done = approve(owner, report(m, line(pid, oil["a"], 1))["items"][0]["id"])
    before_je = entries(db)
    before_row = owner.get(f"/api/damage/{done['id']}").json()
    r = acc.put(f"/api/inventory/batches/{nc}/cost", json={"unit_cost": "88.50", "reason": "Supplier bill 901"})
    assert r.status_code == 200 and r.json()["pending_damage_reports"] == [pend["id"]]
    got = owner.get(f"/api/damage/{pend['id']}").json()
    assert got["cost_missing"] is False and got["cost_value"] == 177.0 and got["status"] == "pending"   # 2 x 88.50
    assert owner.get("/api/damage?missing_cost=true").json()["total"] == 0
    db.expire_all()
    assert db.get(models.DamageReport, pend["id"]).unit_cost == Decimal("88.50")
    assert entries(db) == before_je                                         # nothing posted for a pending report
    assert owner.get(f"/api/damage/{done['id']}").json() == before_row      # the approved report is untouched
    assert db.query(models.AuditLog).filter(models.AuditLog.details.contains(f"pending damage DMG-{pend['id']:05d}")).count() == 1
    # approval is no longer blocked and values the units at the recorded cost
    assert approve(owner, pend["id"])["cost_value"] == 177.0


def test_changing_the_product_purchase_cost_refreshes_pending_reports_of_units_in_no_batch(oil, db):
    owner, pid = oil["owner"], oil["pid"]
    p = db.get(models.Product, pid)
    p.cost_price = None
    oid = db.query(models.User.id).filter_by(email="owner@test.local").scalar()
    loose = models.DamageReport(product_id=pid, batch_id=None, location_id=models.STORE_ID, quantity=3, reason="leakage",
                                status="pending", reported_by=oid, unit_cost=None)
    batched = models.DamageReport(product_id=pid, batch_id=oil["b"], location_id=models.STORE_ID, quantity=1, reason="leakage",
                                  status="pending", reported_by=oid, unit_cost=Decimal("150.00"))
    db.add_all([loose, batched])
    db.commit()
    assert owner.get(f"/api/damage/{loose.id}").json()["cost_missing"] is True
    body = {"name": p.name, "category": p.category, "price": float(p.price), "gst_rate": float(p.gst_rate), "cost_price": 97}
    r = owner.put(f"/api/products/{pid}", json=body)
    assert r.status_code == 200, r.text
    got = owner.get(f"/api/damage/{loose.id}").json()
    assert got["cost_missing"] is False and got["cost_value"] == 291.0          # 3 x 97
    db.expire_all()
    assert db.get(models.DamageReport, batched.id).unit_cost == Decimal("150.00")   # a batch's report keeps the batch's cost
    assert not entries(db)
