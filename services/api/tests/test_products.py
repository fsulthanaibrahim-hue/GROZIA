import models

PRODUCT = {"name": "Milk 1L", "category": "Dairy", "price": 62.5}


def test_create_and_list_product(login, db):
    owner = login("owner")
    r = owner.post("/api/products", json=PRODUCT)
    assert r.status_code == 200, r.text

    listed = owner.get("/api/products").json()
    assert listed == [{"id": r.json()["id"], "name": "Milk 1L", "category": "Dairy", "price": 62.5}]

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


def test_unknown_supplier_is_422_not_500(login):
    owner = login("owner")
    r = owner.post("/api/products", json={**PRODUCT, "supplier_id": 999})
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown supplier"


def test_product_with_existing_supplier(login):
    owner = login("owner")
    sid = owner.post("/api/suppliers", json={"name": "Fresh Farms", "contact_email": "orders@fresh.example"}).json()["id"]
    assert owner.post("/api/products", json={**PRODUCT, "supplier_id": sid}).status_code == 200


def test_supplier_email_is_validated(login):
    owner = login("owner")
    r = owner.post("/api/suppliers", json={"name": "X", "contact_email": "not-an-email"})
    assert r.status_code == 422


def test_cashier_is_read_only(login):
    cashier = login("cashier")
    assert cashier.get("/api/products").status_code == 200
    assert cashier.post("/api/products", json=PRODUCT).status_code == 403
    assert cashier.post("/api/suppliers", json={"name": "X", "contact_email": "a@b.co"}).status_code == 403


def test_page_permission_is_enforced(login):
    accountant = login("accountant")  # has only the customers page
    assert accountant.get("/api/products").status_code == 403
