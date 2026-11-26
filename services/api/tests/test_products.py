import models

PRODUCT = {"name": "Milk 1L", "category": "Dairy", "price": 62.5}


def test_create_and_list_product(login, db):
    owner = login("owner")
    r = owner.post("/api/products", json=PRODUCT)
    assert r.status_code == 200, r.text

    listed = owner.get("/api/products").json()
    assert listed == [{"id": r.json()["id"], "name": "Milk 1L", "category": "Dairy", "price": 62.5, "gst_rate": None,
                       "reorder_level": 10, "is_active": True, "cost_price": None,
                       "stock_quantity": None, "lead_time_days": None, "stock_status": "not_recorded"}]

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
