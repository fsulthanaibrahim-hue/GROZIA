"""Per-user Light/Dark theme: saved on the account, mirrored into the grozia_theme cookie, never shared between users."""
import pytest

from app import models

ROLES = [("Owner", []), ("Store Manager", ["products"]), ("Accountant", ["accounts"]), ("Cashier", ["billing"])]


def sign_in(client, email):
    r = client.post("/api/login", json={"email": email, "password": "password123"})
    assert r.status_code == 200
    return r


@pytest.mark.parametrize("role,pages", ROLES)
def test_every_role_can_save_and_get_back_its_theme(client, make_user, db, role, pages):
    u = make_user(f"{role.split()[0].lower()}@test.local", role, pages)
    r = sign_in(client, u.email)
    assert r.cookies.get("grozia_theme") == "light"  # every account starts on Light
    assert client.get("/api/me").json()["theme"] == "light"

    s = client.put("/api/me/theme", json={"theme": "dark"})
    assert s.status_code == 200 and s.json() == {"theme": "dark"}
    assert s.cookies.get("grozia_theme") == "dark"
    me = client.get("/api/me")
    assert me.json()["theme"] == "dark" and me.cookies.get("grozia_theme") == "dark"
    db.expire_all()
    assert db.get(models.User, u.id).ui_theme == "dark"


def test_choice_is_per_user_and_follows_the_account_switch(client, make_user, db):
    owner = make_user("owner@test.local", "Owner", [])
    cashier = make_user("cashier@test.local", "Cashier", ["billing"])

    sign_in(client, owner.email)
    client.put("/api/me/theme", json={"theme": "dark"})
    client.post("/api/logout")
    assert "grozia_theme" not in client.cookies  # signed out: the login page uses the default

    r = sign_in(client, cashier.email)  # the Owner's choice did not change the cashier's
    assert r.cookies.get("grozia_theme") == "light"
    assert client.get("/api/me").json()["theme"] == "light"

    # switching straight to another account (no logout) replaces the cookie with that account's theme
    r = sign_in(client, owner.email)
    assert r.cookies.get("grozia_theme") == "dark"
    db.expire_all()
    assert db.get(models.User, cashier.id).ui_theme == "light"
    assert db.get(models.User, owner.id).ui_theme == "dark"


def test_me_resyncs_a_stale_cookie(client, make_user):
    u = make_user("acc@test.local", "Accountant", ["accounts"])
    sign_in(client, u.email)
    client.put("/api/me/theme", json={"theme": "dark"})
    client.cookies.set("grozia_theme", "light")  # e.g. changed on another device
    assert client.get("/api/me").cookies.get("grozia_theme") == "dark"


def test_only_light_or_dark_and_only_for_yourself(client, make_user, db):
    owner = make_user("owner@test.local", "Owner", [])
    other = make_user("cashier@test.local", "Cashier", ["billing"])
    assert client.put("/api/me/theme", json={"theme": "dark"}).status_code == 401  # signed out

    sign_in(client, owner.email)
    assert client.put("/api/me/theme", json={"theme": "blue"}).status_code == 422
    assert client.put("/api/me/theme", json={"theme": "dark", "user_id": other.id}).status_code == 422
    db.expire_all()
    assert db.get(models.User, other.id).ui_theme == "light"
    assert db.get(models.User, owner.id).ui_theme == "light"
