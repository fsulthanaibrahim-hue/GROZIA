"""Server-side pagination on every list endpoint: envelope, page sizes, clamping, filters/search applied
before paging, totals covering all pages, ordering without gaps or overlaps, permissions unchanged."""
import uuid
from datetime import date

import pytest

from app import models

ENVELOPE = {"items", "total", "page", "page_size", "pages"}


def pg(client, path, **params):
    r = client.get(path, params=params)
    assert r.status_code == 200, (path, params, r.text)
    body = r.json()
    assert ENVELOPE <= body.keys(), body.keys()
    return body


def walk(client, path, page_size=10, **params):
    """Every item across all pages, in order."""
    first = pg(client, path, page=1, page_size=page_size, **params)
    items = list(first["items"])
    for n in range(2, first["pages"] + 1):
        items += pg(client, path, page=n, page_size=page_size, **params)["items"]
    return first, items


@pytest.fixture
def owner(login):
    return login("owner")


def add_products(db, n, **kw):
    rows = [models.Product(name=f"{kw.get('prefix', 'Item')} {i:02d}", category=kw.get("category", "Grocery"),
                           price=10 + i, is_active=kw.get("active", True)) for i in range(n)]
    db.add_all(rows)
    db.commit()
    return rows


# ------------------------------------------------------------------ the shared rules

def test_page_size_and_page_number_are_validated(owner):
    for size in (10, 20, 50, 100):
        assert owner.get("/api/products", params={"page": 1, "page_size": size}).status_code == 200
    r = owner.get("/api/products", params={"page": 1, "page_size": 15})
    assert r.status_code == 422 and "10, 20, 50 or 100" in r.json()["detail"]
    assert owner.get("/api/products", params={"page": 0}).status_code == 422
    assert owner.get("/api/products", params={"page": -1}).status_code == 422
    assert owner.get("/api/products", params={"page": "x"}).status_code == 422


def test_products_pages_cover_everything_once_and_clamp(owner, db):
    add_products(db, 22)
    add_products(db, 3, prefix="Old", active=False)
    first, items = walk(owner, "/api/products")
    assert (first["total"], first["pages"], first["page_size"], first["active_count"]) == (22, 3, 10, 22)
    assert [len(pg(owner, "/api/products", page=n, page_size=10)["items"]) for n in (1, 2, 3)] == [10, 10, 2]
    ids = [p["id"] for p in items]
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == 22  # newest first, no gaps or repeats
    last = pg(owner, "/api/products", page=99, page_size=10)  # past the end -> last page
    assert last["page"] == 3 and len(last["items"]) == 2
    assert pg(owner, "/api/products", page=1, page_size=50, include_inactive=True)["total"] == 25
    found = pg(owner, "/api/products", page=1, page_size=10, search="Item 1")
    assert found["total"] == 10 and all("Item 1" in p["name"] for p in found["items"])  # Item 10..19
    assert isinstance(owner.get("/api/products").json(), list)  # no page -> the plain list callers already use


def test_empty_dataset(owner):
    body = pg(owner, "/api/products", page=1, page_size=10)
    assert (body["items"], body["total"], body["page"], body["pages"]) == ([], 0, 1, 1)


def test_billing_catalogue(login, db):
    cashier = login("cashier")
    add_products(db, 12, prefix="Milk", category="Dairy")
    add_products(db, 5, prefix="Bread", category="Bakery")
    add_products(db, 2, prefix="Gone", category="Bakery", active=False)
    body = pg(cashier, "/api/billing/products", page=1, page_size=10)
    assert body["total"] == 17 and body["on_sale"] == 17
    assert body["categories"] == [{"name": "Bakery", "count": 5}, {"name": "Dairy", "count": 12}]
    _, items = walk(cashier, "/api/billing/products")
    assert [p["name"] for p in items] == sorted(p["name"] for p in items)  # by name, across pages
    dairy = pg(cashier, "/api/billing/products", page=2, page_size=10, category="Dairy")
    assert dairy["total"] == 12 and len(dairy["items"]) == 2 and dairy["categories"][0]["count"] == 5  # chips unaffected
    assert pg(cashier, "/api/billing/products", page=1, page_size=10, q="bread")["total"] == 5


# ------------------------------------------------------------------ bills, customers, sales

@pytest.fixture
def bills(login, db):
    """12 bills: 7 for Priya (9876543210), 5 for Ravi (9123456780)."""
    cashier = login("cashier")
    p = add_products(db, 1, prefix="Rice")[0]
    for i in range(12):
        phone, name = ("9876543210", "Priya") if i < 7 else ("9123456780", "Ravi")
        r = cashier.post("/api/billing/checkout", json={"customer_phone": phone, "customer_name": name, "payment_method": "upi" if i % 3 else "cash",
                                                         "amount_tendered": 100, "items": [{"product_id": p.id, "quantity": 1}]})
        assert r.status_code == 200, r.text
    return cashier


def test_bill_history_search_and_customer_history(bills, owner, db):
    first, items = walk(owner, "/api/bills")
    assert first["total"] == 12 and [len(x) for x in (items,)] == [12]
    assert [b["id"] for b in items] == sorted((b["id"] for b in items), reverse=True)
    ravi = pg(owner, "/api/bills", page=1, page_size=10, search="9123456780")
    assert ravi["total"] == 5 and all(b["customer"]["name"] == "Ravi" for b in ravi["items"])
    priya_id = db.query(models.Customer).filter_by(phone="9876543210").one().id
    h = pg(owner, f"/api/customers/{priya_id}/history", page=1, page_size=10)
    assert h["total"] == 7 and h["customer"]["visits"] == 7 and len(h["items"]) == 7
    assert "bills" in owner.get(f"/api/customers/{priya_id}/history").json()  # unpaged shape unchanged
    d = pg(owner, "/api/customers/directory", page=1, page_size=10)
    assert d["total"] == 2
    assert pg(owner, "/api/customers/directory", page=1, page_size=10, search="Ravi")["total"] == 1


def test_daily_sales_pages_but_summary_covers_the_whole_day(bills, login):
    acc = login("accountant")
    today = date.today().isoformat()
    body = pg(acc, "/api/accounts/sales", page=2, page_size=10, date_from=today, date_to=today)
    assert (body["total"], len(body["items"]), body["summary"]["transactions"]) == (12, 2, 12)
    upi = pg(acc, "/api/accounts/sales", page=1, page_size=10, date_from=today, date_to=today, payment_method="upi")
    assert upi["total"] == 8 and all(t["payment_method"] == "upi" for t in upi["items"])
    legacy = acc.get("/api/accounts/sales", params={"date_from": today, "date_to": today, "limit": 5}).json()
    assert legacy["total_count"] == 12 and len(legacy["transactions"]) == 5


# ------------------------------------------------------------------ complaints, credit customers, users, expenses

def test_complaints_status_filter_counts_and_search(owner):
    for i in range(14):
        cat = "availability" if i % 2 else "quality"
        assert owner.post("/api/complaints", json={"customer_name": f"C{i}", "description": f"Issue {i}", "category": cat}).status_code in (200, 201)
    ids = [c["id"] for c in owner.get("/api/complaints").json()]
    for cid in ids[:4]:
        owner.patch(f"/api/complaints/{cid}", json={"status": "resolved"})
    body = pg(owner, "/api/complaints", page=1, page_size=10)
    assert body["total"] == 14 and body["counts"] == {"all": 14, "open": 10, "replied": 0, "resolved": 4}
    resolved = pg(owner, "/api/complaints", page=1, page_size=10, status="resolved")
    assert resolved["total"] == 4 and resolved["counts"]["all"] == 14
    assert pg(owner, "/api/complaints", page=1, page_size=10, search="out of stock")["total"] == 7  # by category label


def test_credit_customers_and_users(owner, login):
    for i in range(13):
        assert owner.post("/api/customers", json={"name": f"Shop {i:02d}", "credit_limit": 500, "phone": f"98000000{i:02d}"}).status_code in (200, 201)
    first, items = walk(owner, "/api/customers")
    assert first["total"] == 13 and [c["name"] for c in items] == sorted(c["name"] for c in items)
    assert pg(owner, "/api/customers", page=1, page_size=10, search="9800000007")["total"] == 1
    login("manager"); login("cashier"); login("accountant")
    users = pg(owner, "/api/users", page=1, page_size=10)
    assert users["total"] == 4 and all("pages" in u for u in users["items"])


def test_expenses_total_covers_every_page(login):
    acc = login("accountant")
    today = date.today().isoformat()
    for i in range(12):
        assert acc.post("/api/accounts/expenses", json={"expense_date": today, "category": "supplies", "description": f"Item {i}",
                                                         "amount": 100, "payment_mode": "cash"}).status_code == 201
    body = pg(acc, "/api/accounts/expenses", page=2, page_size=10, date_from=today, date_to=today)
    assert (body["total"], len(body["items"]), body["active_count"], body["active_total"]) == (12, 2, 12, 1200.0)
    v = pg(acc, "/api/accounts/cash/verifications", page=1, page_size=10)
    assert v["total"] == 0 and v["items"] == []


# ------------------------------------------------------------------ returns, alerts, actions, rules, notifications

def test_returns_alerts_actions_rules_notifications(login, db):
    cashier, manager, owner = login("cashier"), login("manager"), login("owner")
    p = add_products(db, 1, prefix="Oil")[0]
    bill = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                        "amount_tendered": 1000, "items": [{"product_id": p.id, "quantity": 30}]}).json()["bill"]
    line = cashier.get(f"/api/returns/bills/{bill['id']}").json()["lines"][0]
    for _ in range(12):
        r = cashier.post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": line["bill_item_id"], "quantity": 1,
                                               "reason": "damaged", "client_request_id": str(uuid.uuid4())})
        assert r.status_code == 201, r.text
    first_id = cashier.get("/api/returns").json()[-1]["id"]
    manager.post(f"/api/returns/{first_id}/approve", json={})

    mine = pg(cashier, "/api/returns", page=2, page_size=10, scope="mine")
    assert (mine["total"], len(mine["items"])) == (12, 2)
    assert pg(cashier, "/api/returns", page=1, page_size=10, status="approved")["total"] == 1

    alerts = pg(manager, "/api/alerts", page=2, page_size=10)
    assert (alerts["total"], len(alerts["items"])) == (12, 2)
    assert pg(manager, "/api/alerts", page=1, page_size=10, status="resolved")["total"] == 1
    assert pg(manager, "/api/alerts", page=1, page_size=10, unread=True)["total"] == 12

    actions = pg(owner, "/api/returns/actions", page=1, page_size=10)
    assert actions["total"] == 13 and len(actions["items"]) == 10  # 12 submitted + 1 approved
    assert pg(owner, "/api/returns/actions", page=1, page_size=10, action_type="approved")["total"] == 1

    rules = pg(owner, "/api/alert-rules", page=1, page_size=10)
    assert rules["total"] == 1 and rules["items"][0]["alerts_raised"] == 12

    notes = pg(owner, "/api/notifications", page=2, page_size=10)
    assert notes["total"] == 13 and len(notes["items"]) == 3  # 12 new alerts + "approved by manager"
    assert pg(cashier, "/api/notifications", page=1, page_size=10)["total"] == 1  # only their own


def test_pagination_does_not_widen_access(login):
    cashier, acc = login("cashier"), login("accountant")
    assert cashier.get("/api/alerts", params={"page": 1}).status_code == 403
    assert cashier.get("/api/returns/actions", params={"page": 1}).status_code == 403
    assert cashier.get("/api/users", params={"page": 1}).status_code == 403
    assert acc.get("/api/products", params={"page": 1}).status_code == 403
    assert cashier.get("/api/accounts/sales", params={"page": 1}).status_code == 403
