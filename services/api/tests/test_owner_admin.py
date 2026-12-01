"""Owner administration: staff accounts (create, edit, roles, deactivate, password reset, Owner protection), the
append-only audit log (automatic user/role/module, filters, export, no edits) and business settings (validation,
receipts, payment methods at the till, nothing historical rewritten)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import models
from tests.conftest import PASSWORD


def _login(app, email, password=PASSWORD):
    c = TestClient(app)
    r = c.post("/api/login", json={"email": email, "password": password})
    return c, r


@pytest.fixture
def owner(login):
    return login("owner")


def new_staff(owner, **kw):
    body = {"email": "ravi@shop.in", "full_name": "Ravi Kumar", "role": "Cashier", "password": "Till2026pass", **kw}
    return owner.post("/api/staff", json=body)


# ------------------------------------------------------------------ staff

def test_owner_creates_staff_without_ever_exposing_passwords(owner, app, db):
    r = new_staff(owner)
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["pages"] == ["billing", "customers", "products", "returns"] and s["is_active"] and s["full_name"] == "Ravi Kumar"
    for resp in (r, owner.get("/api/staff"), owner.get(f"/api/staff/{s['id']}"), owner.get("/api/users")):
        assert "Till2026pass" not in resp.text and "hashed" not in resp.text and "$2b$" not in resp.text
    row = db.query(models.User).filter_by(email="ravi@shop.in").one()
    assert row.hashed_password.startswith("$2b$") and row.created_at is not None
    a = db.query(models.AuditLog).filter_by(action="STAFF_CREATE").one()
    assert (a.module, a.role, a.entity_id, a.new_value["role"]) == ("staff", "Owner", str(s["id"]), "Cashier")
    assert "password" not in str(a.new_value).lower()

    assert new_staff(owner, email="RAVI@shop.in").status_code == 409                      # one login per address
    assert new_staff(owner, email="x@shop.in", password="short1").status_code == 422
    assert new_staff(owner, email="y@shop.in", password="onlyletters").status_code == 422
    assert new_staff(owner, email="z@shop.in", role="Admin").status_code == 422
    c, r = _login(app, "ravi@shop.in", "Till2026pass")
    assert r.status_code == 200 and c.get("/api/me").json()["role"] == "Cashier"


def test_only_the_owner_manages_staff_settings_and_audit(login, client):
    for key in ("manager", "accountant", "cashier"):
        c = login(key)
        for method, url, body in (("get", "/api/staff", None), ("post", "/api/staff", {}), ("post", "/api/staff/1/deactivate", {"reason": "xyz"}),
                                  ("post", "/api/staff/1/reset-password", {"new_password": "abcd1234"}), ("patch", "/api/staff/1", {"role": "Owner"}),
                                  ("get", "/api/settings", None), ("put", "/api/settings/profile", {"name": "X"}),
                                  ("get", "/api/audit-logs", None), ("get", "/api/audit-logs/export", None), ("put", "/api/users/1/pages", {"pages": []})):
            r = getattr(c, method)(url, **({"json": body} if body is not None else {}))
            assert r.status_code == 403, (key, url, r.status_code)
    for url in ("/api/staff", "/api/settings", "/api/audit-logs"):
        assert client.get(url).status_code == 401


def test_deactivation_ends_sessions_and_blocks_login(owner, app, db):
    sid = new_staff(owner).json()["id"]
    c, _ = _login(app, "ravi@shop.in", "Till2026pass")
    assert c.get("/api/me").status_code == 200
    assert owner.post(f"/api/staff/{sid}/deactivate", json={"reason": "no"}).status_code == 422          # reason required
    r = owner.post(f"/api/staff/{sid}/deactivate", json={"reason": "Left the job"})
    assert r.status_code == 200 and r.json()["is_active"] is False and r.json()["deactivation_reason"] == "Left the job"
    assert c.get("/api/me").status_code == 401                                                           # signed out at once
    _, r = _login(app, "ravi@shop.in", "Till2026pass")
    assert r.status_code == 403 and "deactivated" in r.json()["detail"]
    assert owner.post(f"/api/staff/{sid}/deactivate", json={"reason": "Again here"}).status_code == 409
    assert owner.post(f"/api/staff/{sid}/activate").status_code == 200
    assert _login(app, "ravi@shop.in", "Till2026pass")[1].status_code == 200
    assert [a.action for a in db.query(models.AuditLog).filter_by(entity_type="user", entity_id=str(sid)).order_by(models.AuditLog.id)] == \
        ["STAFF_CREATE", "STAFF_DEACTIVATE", "STAFF_ACTIVATE"]


def test_owner_accounts_are_protected(owner, app, db):
    me = db.query(models.User).filter_by(email="owner@test.local").one()
    assert owner.post(f"/api/staff/{me.id}/deactivate", json={"reason": "Testing it"}).status_code == 403
    assert owner.patch(f"/api/staff/{me.id}", json={"role": "Cashier"}).status_code == 403
    o2 = new_staff(owner, email="partner@shop.in", role="Owner").json()
    assert o2["pages"] == ["accounts", "alerts", "billing", "complaints", "customers", "products", "settings"]
    c2, _ = _login(app, "partner@shop.in", "Till2026pass")
    # the second Owner may deactivate the first: one active Owner remains
    assert c2.post(f"/api/staff/{me.id}/deactivate", json={"reason": "Sold the share"}).status_code == 200
    # now partner is the only active Owner: cannot deactivate or demote themselves
    assert c2.post(f"/api/staff/{o2['id']}/deactivate", json={"reason": "Testing it"}).status_code == 403
    assert db.query(models.User).filter_by(role="Owner", is_active=True).count() == 1


def test_password_reset_and_role_change_end_sessions(owner, app, db):
    sid = new_staff(owner).json()["id"]
    c, _ = _login(app, "ravi@shop.in", "Till2026pass")
    r = owner.post(f"/api/staff/{sid}/reset-password", json={"new_password": "NewPass2026"})
    assert r.status_code == 200 and "NewPass2026" not in r.text
    assert c.get("/api/me").status_code == 401
    assert _login(app, "ravi@shop.in", "Till2026pass")[1].status_code == 401
    c, r = _login(app, "ravi@shop.in", "NewPass2026")
    assert r.status_code == 200
    a = db.query(models.AuditLog).filter_by(action="STAFF_PASSWORD_RESET").one()
    assert "NewPass2026" not in f"{a.details}{a.old_value}{a.new_value}"

    r = owner.patch(f"/api/staff/{sid}", json={"role": "Accountant", "full_name": "  Ravi   K "})
    assert r.status_code == 200 and r.json()["pages"] == ["accounts", "customers"] and r.json()["full_name"] == "Ravi K"
    assert c.get("/api/me").status_code == 401                         # the old role's session ends
    a = db.query(models.AuditLog).filter_by(action="STAFF_ROLE_CHANGE").one()
    assert a.old_value["role"] == "Cashier" and a.new_value["role"] == "Accountant" and a.new_value["pages"] == ["accounts", "customers"]


def test_email_changes_only_before_the_account_is_used(owner, app):
    a = new_staff(owner, email="typo@shop.in").json()
    assert owner.patch(f"/api/staff/{a['id']}", json={"email": "fixed@shop.in"}).json()["email"] == "fixed@shop.in"
    _login(app, "fixed@shop.in", "Till2026pass")
    r = owner.patch(f"/api/staff/{a['id']}", json={"email": "again@shop.in"})
    assert r.status_code == 409 and "already been used" in r.json()["detail"]


def test_page_assignment_is_audited_with_old_and_new(owner, db, login):
    login("cashier")
    cid = db.query(models.User.id).filter_by(email="cashier@test.local").scalar()
    assert owner.put(f"/api/users/{cid}/pages", json={"pages": ["billing", "customers"]}).status_code == 200
    a = db.query(models.AuditLog).filter_by(action="ASSIGN_PAGES").one()
    assert a.old_value == {"pages": ["billing", "customers", "products", "returns"]} and a.new_value == {"pages": ["billing", "customers"]}


# ------------------------------------------------------------------ audit log

def test_audit_entries_get_user_role_module_and_cannot_be_changed(owner, login, db):
    owner.post("/api/products", json={"name": "Milk 1L", "category": "Dairy", "price": 60, "reorder_level": 5})
    login("cashier").post("/api/logout")
    a = db.query(models.AuditLog).filter_by(action="CREATE_PRODUCT").one()   # written by older code (write_audit)
    assert (a.module, a.role, a.user_id is not None) == ("inventory", "Owner", True)
    assert db.query(models.AuditLog).filter_by(action="LOGOUT", user_email="cashier@test.local").count() == 1
    for sql in ("UPDATE audit_log SET details = 'x'", "DELETE FROM audit_log"):
        with pytest.raises(Exception, match="append-only"):
            db.execute(text(sql))
        db.rollback()


def test_audit_log_filters_pages_and_exports(owner, login):
    new_staff(owner)
    login("manager")
    r = owner.get("/api/audit-logs", params={"module": "staff", "page": 1, "page_size": 10}).json()
    assert r["total"] == 1 and r["items"][0]["action"] == "STAFF_CREATE" and r["items"][0]["user"] == "owner@test.local"
    assert owner.get("/api/audit-logs", params={"user": "manager@", "page": 1, "page_size": 10}).json()["items"][0]["action"] == "LOGIN"
    assert owner.get("/api/audit-logs", params={"date_from": "2026-12-31", "date_to": "2026-01-01"}).status_code == 422
    facets = owner.get("/api/audit-logs/facets").json()
    assert "staff" in facets["modules"] and "STAFF_CREATE" in facets["actions"]
    csv = owner.get("/api/audit-logs/export", params={"module": "staff"})
    assert csv.status_code == 200 and "STAFF_CREATE" in csv.text and csv.headers["content-type"].startswith("text/csv")
    assert owner.get("/api/audit-logs", params={"action": "EXPORT_AUDIT_LOG", "page": 1, "page_size": 10}).json()["total"] == 1
    # no route can change or delete an entry
    assert owner.delete("/api/audit-logs/1").status_code in (404, 405)
    assert owner.put("/api/audit-logs/1", json={}).status_code in (404, 405)


# ------------------------------------------------------------------ settings

def test_business_profile_validation_receipts_and_audit(owner, db):
    s = owner.get("/api/settings").json()
    assert s["profile"]["name"] == "GROZIA" and s["tax"]["prices_include_gst"] is True and s["payments"]["gateway"] is None
    bad = [({"name": "A", "gstin": "123"}, "GSTIN"), ({"name": "A", "postal_code": "012345"}, "PIN"),
           ({"name": "A", "logo_url": "javascript:alert(1)"}, "logo"), ({"name": ""}, "name"), ({"name": "A", "fax": "1"}, "fax")]
    for body, word in bad:
        r = owner.put("/api/settings/profile", json=body)
        assert r.status_code == 422 and word.lower() in r.text.lower(), (body, r.text)
    r = owner.put("/api/settings/profile", json={"name": "Kochi Fresh Mart", "address": "12 MG Road", "city": "Kochi", "state": "Kerala",
                                                  "postal_code": "682016", "gstin": "32abcde1234f1z5", "email": "Shop@Fresh.in"})
    assert r.status_code == 200 and r.json()["profile"]["gstin"] == "32ABCDE1234F1Z5"
    shop = owner.get("/api/shop-profile").json()
    assert shop["name"] == "Kochi Fresh Mart" and shop["address"] == "12 MG Road, Kochi, Kerala 682016" and shop["email"] == "shop@fresh.in"
    a = db.query(models.AuditLog).filter_by(action="SETTINGS_PROFILE").one()
    assert a.old_value["name"] == "GROZIA" and a.new_value["name"] == "Kochi Fresh Mart" and a.module == "settings"
    assert owner.put("/api/settings/invoice", json={"footer": "Visit again", "terms": "No returns after 7 days"}).status_code == 200
    assert owner.get("/api/shop-profile").json()["terms"] == "No returns after 7 days"
    assert owner.put("/api/settings/nonsense", json={}).status_code == 404


def test_hours_and_tax_validation(owner):
    days = {d: {"open": "08:00", "close": "21:00"} for d in ("mon", "tue", "wed", "thu", "fri", "sat")}
    r = owner.put("/api/settings/hours", json={"days": days})
    assert r.status_code == 422 and "sun" in r.text
    days["sun"] = {"closed": True}
    days["mon"] = {"open": "21:00", "close": "08:00"}
    assert owner.put("/api/settings/hours", json={"days": days}).status_code == 422
    days["mon"] = {"open": "08:00", "close": "21:00"}
    r = owner.put("/api/settings/hours", json={"days": days, "holidays": [{"date": "2026-12-25", "label": "Christmas"}]})
    assert r.status_code == 200 and r.json()["hours"]["days"]["sun"]["closed"] is True
    assert owner.put("/api/settings/tax", json={"default_gst_rate": 7}).status_code == 422
    assert owner.put("/api/settings/tax", json={"default_gst_rate": 5, "show_tax_breakup": False}).status_code == 200
    assert owner.get("/api/settings/product-defaults").json() == {"default_gst_rate": 5.0}
    assert owner.get("/api/shop-profile").json()["show_tax_breakup"] is False


def test_payment_methods_setting_is_enforced_at_the_till(owner, login, db):
    p = models.Product(name="Bread", category="Bakery", price=40, gst_rate=5)
    db.add(p)
    db.commit()
    c = login("cashier")
    bill = lambda **kw: c.post("/api/billing/checkout", json={"customer_phone": "9876500001", "customer_name": "Asha",
                                                              "items": [{"product_id": p.id, "quantity": 1}], **kw})
    first = bill(payment_method="upi").json()["bill"]
    assert owner.put("/api/settings/payments", json={"cash": False, "upi": False, "card": False}).status_code == 422
    assert owner.put("/api/settings/payments", json={"cash": True, "upi": False, "card": False, "split": True}).status_code == 422
    assert owner.put("/api/settings/payments", json={"cash": True, "upi": False, "card": True, "split": True}).status_code == 200
    assert c.get("/api/billing/settings").json()["payments"] == {"cash": True, "upi": False, "card": True, "split": True}
    r = bill(payment_method="upi")
    assert r.status_code == 422 and "UPI payment is turned off" in r.json()["detail"]
    assert bill(payments=[{"method": "cash", "amount": 20}, {"method": "upi", "amount": 20}]).status_code == 422
    assert bill(payment_method="cash", amount_tendered=50).status_code == 200
    # settings never rewrite a saved bill
    owner.put("/api/settings/tax", json={"show_tax_breakup": False, "default_gst_rate": 18})
    again = owner.get(f"/api/bills/{first['id']}").json()
    assert (again["total"], again["payment_method"], again["tax"]) == (first["total"], "upi", first["tax"])
