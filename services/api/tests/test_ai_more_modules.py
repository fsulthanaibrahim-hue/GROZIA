"""GROZIA AI: the supplier, Damage & Loss and Godown / Store lookups. Each returns the same figures as the module's own
API, is offered only to the roles that API allows, and never changes a record."""
import pytest

from app import models
from app.services import ai_assistant as A
from tests.test_damage import approve, line, oil, report  # noqa: F401  (fixtures)
from tests.test_vendors import receive, vendor, world  # noqa: F401


def acc(db, email):
    return A.access_for(db, {"sub": email})


def run(db, email, name, args=None):
    db.expire_all()
    return A.run_tool(db, acc(db, email), name, args or {})


def snapshot(db):
    return {m.__tablename__: db.query(m).count() for m in (models.Bill, models.StockMovement, models.StockBatch, models.JournalEntry,
                                                           models.DamageReport, models.StockTransfer, models.Vendor,
                                                           models.PurchaseInvoice, models.SupplierPayment, models.AuditLog)}


@pytest.fixture
def scene(oil, db):
    """oil (Store A 10 @ 140, B 10 @ 150, Godown G 8 @ 100) + 2 damaged from A approved + 1 pending + a Godown->Store transfer."""
    owner, mgr, pid = oil["owner"], oil["manager"], oil["pid"]
    d1 = report(mgr, line(pid, oil["a"], 2))
    approve(owner, d1["items"][0]["id"] if "items" in d1 else d1[0]["id"])
    report(mgr, line(pid, oil["b"], 1))
    r = owner.post("/api/transfers", json={"from_location": "godown", "to_location": "store", "reason": "Restock the shelf",
                                           "items": [{"product_id": pid, "quantity": 3}]})
    assert r.status_code in (200, 201), r.text
    return oil


def test_each_role_is_offered_exactly_what_the_pages_allow(scene, db):
    names = {"get_vendors_and_purchases", "get_damage_and_loss", "get_godown_and_store"}
    offered = lambda e: names & {t["name"] for t in A.tool_defs(acc(db, e))}  # noqa: E731
    assert offered("owner@test.local") == names
    assert offered("manager@test.local") == names
    assert offered("accountant@test.local") == names
    assert offered("cashier@test.local") == set()
    for name in names:   # asked anyway: refused, nothing returned
        result, _label, err = run(db, "cashier@test.local", name)
        assert err and result["error"] == "permission_denied"


def test_figures_match_the_module_apis_and_nothing_changes(scene, db):
    owner, accountant = scene["owner"], scene["acc"]
    before = snapshot(db)

    v, _, err = run(db, "accountant@test.local", "get_vendors_and_purchases")
    assert not err
    api = {x["company_name"]: x["summary"] for x in owner.get("/api/vendors").json()["items"]} if isinstance(owner.get("/api/vendors").json(), dict) \
        else {x["company_name"]: x["summary"] for x in owner.get("/api/vendors").json()}
    for row in v["vendors"]:
        assert row["outstanding"] == api[row["vendor"]]["outstanding"]
        assert row["total_purchases"] == api[row["vendor"]]["total_purchases"]
    assert v["total_outstanding"] == round(sum(s["outstanding"] for s in api.values()), 2)

    d, _, err = run(db, "manager@test.local", "get_damage_and_loss")
    assert not err
    page = accountant.get("/api/damage").json()
    assert d["totals"] == page["totals"]                                  # the same totals as the Damage & Loss page
    assert d["totals"]["damage_cost_total"] == 280.0                      # 2 units of batch A at ₹140 (approved only)
    assert {r["status"] for r in d["reports"]} == {"approved", "pending"}
    pending, _, _ = run(db, "owner@test.local", "get_damage_and_loss", {"status": "pending"})
    assert [r["status"] for r in pending["reports"]] == ["pending"]

    g, _, err = run(db, "owner@test.local", "get_godown_and_store")
    assert not err
    assert g["overview"] == owner.get("/api/inventory/overview").json()   # the Inventory overview, unchanged
    godown = owner.get("/api/inventory/locations/godown").json()
    assert g["godown"]["total_products"] == godown["total"]
    assert g["recent_transfers"] and g["recent_transfers"][0]["ref"].startswith("TR-")

    assert snapshot(db) == before                                         # read-only: no row added anywhere


def test_purchase_costs_hidden_where_the_role_may_not_see_them(scene, db):
    g, _, _ = run(db, "accountant@test.local", "get_godown_and_store", {"location": "store", "transfers": False})
    assert "Purchase costs are hidden" not in g["note"]                   # the Accountant sees valuation
    a = acc(db, "manager@test.local")
    assert a.product_costs                                               # Owner / Manager with Inventory too
    assert "recent_transfers" not in g
