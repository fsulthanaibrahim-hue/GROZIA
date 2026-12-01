from app import models

PRODUCT = {"name": "Milk 1L", "category": "Dairy", "price": 62.5}


def test_create_and_list_product(login, db):
    owner = login("owner")
    r = owner.post("/api/products", json=PRODUCT)
    assert r.status_code == 200, r.text

    listed = owner.get("/api/products").json()
    assert listed[0]["barcode"].startswith("200") and len(listed[0]["barcode"]) == 13   # generated automatically
    assert listed == [{"id": r.json()["id"], "name": "Milk 1L", "category": "Dairy", "price": 62.5, "gst_rate": None,
                       "reorder_level": 10, "is_active": True, "cost_price": None,
                       "stock_quantity": None, "lead_time_days": None, "stock_status": "not_recorded", "barcode": listed[0]["barcode"], "image_url": None, "unit": "piece",
                       "product_ref": f"GRZ-PROD-{r.json()['id']:05d}",
                       "expiry": {"next_expiry": None, "expiry_status": "no_expiry", "batches_recorded": 0, "batches_in_stock": 0,
                                  "units_in_batches": 0, "units_expired": 0, "units_expiring_7_days": 0,
                                  "earliest_expired": None, "has_expired_stock": False},
                       "godown_quantity": 0}]

    # F6: the audit trail names the real user, not "api"
    entry = db.query(models.AuditLog).filter_by(action="CREATE_PRODUCT").one()
    assert entry.user_email == "owner@test.local"


def test_names_are_trimmed(login):
    owner = login("owner")
    owner.post("/api/products", json={**PRODUCT, "name": "  Bread  "})
    assert owner.get("/api/products").json()[0]["name"] == "Bread"


def test_invalid_product_input_is_rejected(login):
    owner = login("owner")
    for bad in (
        {**PRODUCT, "price": 0},
        {**PRODUCT, "price": -5},
        {**PRODUCT, "price": 1.234},
        {**PRODUCT, "name": "   "},
        {**PRODUCT, "category": ""},
        {**PRODUCT, "reorder_level": -1},
    ):
        assert owner.post("/api/products", json=bad).status_code == 422, bad
    assert owner.get("/api/products").json() == []


def test_supplier_management_is_gone(login):
    owner = login("owner")
    assert owner.get("/api/suppliers").status_code == 404
    assert owner.post("/api/suppliers", json={"name": "X", "contact_email": "a@b.co"}).status_code == 404
    # An old client still sending supplier_id is not rejected; the field is simply ignored.
    r = owner.post("/api/products", json={**PRODUCT, "supplier_id": 3})
    assert r.status_code == 200
    assert "supplier_id" not in owner.get("/api/products").json()[0]


def test_cashier_is_read_only(login):
    cashier = login("cashier")
    assert cashier.get("/api/products").status_code == 200
    assert cashier.post("/api/products", json=PRODUCT).status_code == 403


def test_page_permission_is_enforced(login):
    accountant = login("accountant")  # has only the customers page
    assert accountant.get("/api/products").status_code == 403


# ------------------------------------------------------------------ removed categories (Personal care, Household)

import pytest  # noqa: E402

from app import models as _models


@pytest.mark.parametrize("cat", ["Personal care", "Household", "personal  CARE", " household "])
def test_removed_categories_are_refused(login, cat):
    owner = login("owner")
    r = owner.post("/api/products", json={"name": "Soap", "category": cat, "price": 40})
    assert r.status_code == 422 and "no longer product categories" in r.text
    pid = owner.post("/api/products", json={"name": "Soap", "category": "Grocery", "price": 40}).json()["id"]
    assert owner.put(f"/api/products/{pid}", json={"name": "Soap", "category": cat, "price": 40}).status_code == 422


def test_other_categories_still_work_and_old_rows_are_untouched(login, db):
    owner = login("owner")
    for cat in ("Dairy", "Bakery", "Beverages", "Snacks", "Produce", "Grocery", "Frozen foods"):
        assert owner.post("/api/products", json={"name": f"Item {cat}", "category": cat, "price": 10}).status_code == 200
    old = _models.Product(name="Old Soap", category="Household", price=40, stock_quantity=7)  # e.g. from an old backup
    db.add(old)
    db.commit()
    listed = {p["name"]: p for p in owner.get("/api/products").json()}
    assert listed["Old Soap"]["category"] == "Household" and listed["Old Soap"]["stock_quantity"] == 7   # still listed, nothing lost
    # moving it to a current category works; keeping the removed one is refused
    assert owner.put(f"/api/products/{old.id}", json={"name": "Old Soap", "category": "Household", "price": 40}).status_code == 422
    assert owner.put(f"/api/products/{old.id}", json={"name": "Old Soap", "category": "Grocery", "price": 40}).json()["category"] == "Grocery"


# ------------------------------------------------------------------ category filter on the Products page

def _shop(login):
    owner = login("owner")
    ids = {}
    for name, cat in (("Bread", "Bakery"), ("Bun", "Bakery"), ("Cake", "Bakery"), ("Milk", "Dairy"), ("Curd", "Dairy"), ("Rice", "Grocery")):
        ids[name] = owner.post("/api/products", json={"name": name, "category": cat, "price": 10}).json()["id"]
    return owner, ids


def test_category_filter_with_search_and_pages(login):
    owner, ids = _shop(login)
    page = lambda **q: owner.get("/api/products", params={"page": 1, "page_size": 10, **q}).json()
    assert {p["name"] for p in page(category="Bakery")["items"]} == {"Bread", "Bun", "Cake"}
    assert {p["name"] for p in page(category="dairy")["items"]} == {"Milk", "Curd"}            # any capitalisation
    assert page()["total"] == 6                                                                # All Categories
    assert [p["name"] for p in page(category="Bakery", search="bu")["items"]] == ["Bun"]       # with search
    assert page(category="Frozen")["total"] == 0
    for i in range(9):                                                                         # 12 Bakery products in all
        owner.post("/api/products", json={"name": f"Pastry {i}", "category": "Bakery", "price": 15})
    p1 = owner.get("/api/products", params={"category": "Bakery", "page": 1, "page_size": 10}).json()
    p2 = owner.get("/api/products", params={"category": "Bakery", "page": 2, "page_size": 10}).json()
    assert (p1["total"], p1["pages"], len(p1["items"]), len(p2["items"])) == (12, 2, 10, 2)    # paging after filtering
    names = [x["name"] for x in p1["items"] + p2["items"]]
    assert len(set(names)) == 12 and {"Bread", "Bun", "Cake"} <= set(names) and "Milk" not in names


def test_category_list_comes_from_products_on_sale(login, db):
    owner, ids = _shop(login)
    owner.delete(f"/api/products/{ids['Rice']}")                                               # removed from sale
    cats = owner.get("/api/products", params={"page": 1, "page_size": 10}).json()["categories"]
    assert cats == [{"name": "Bakery", "count": 3}, {"name": "Dairy", "count": 2}]             # Grocery has nothing on sale
    names = {p["name"] for p in owner.get("/api/products", params={"page": 1, "page_size": 10}).json()["items"]}
    assert "Rice" not in names
    # the removed product itself is kept (soft delete): restorable, and its history is untouched
    db.expire_all()
    assert db.get(_models.Product, ids["Rice"]).is_active is False
    assert owner.post(f"/api/products/{ids['Rice']}/restore").status_code == 200
    assert login("cashier").get("/api/products", params={"category": "Bakery"}).status_code == 200
