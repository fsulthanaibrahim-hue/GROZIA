from sqlalchemy.exc import OperationalError

from app.db.session import get_db


def test_login_success_sets_session_cookie(client, make_user):
    make_user("owner@test.local", "Owner", ["products"])
    r = client.post("/api/login", json={"email": "owner@test.local", "password": "password123"})
    assert r.status_code == 200
    assert r.json() == {"message": "Welcome Owner!", "role": "Owner"}
    assert "access_token" in r.cookies

    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.json()["email"] == "owner@test.local"
    assert me.json()["pages"] == ["products"]


def test_login_email_is_case_and_space_insensitive(client, make_user):
    make_user("owner@test.local", "Owner", [])
    r = client.post("/api/login", json={"email": "  Owner@Test.Local ", "password": "password123"})
    assert r.status_code == 200


def test_wrong_password_and_unknown_account_get_the_same_401(client, make_user):
    make_user("owner@test.local", "Owner", [])
    wrong = client.post("/api/login", json={"email": "owner@test.local", "password": "nope"})
    unknown = client.post("/api/login", json={"email": "ghost@test.local", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid email or password"}


def test_empty_credentials_return_422(client):
    r = client.post("/api/login", json={"email": "", "password": ""})
    assert r.status_code == 422
    assert r.json()["detail"] == "Email and password are required"


def test_legacy_query_string_login_still_works(client, make_user):
    make_user("owner@test.local", "Owner", [])
    r = client.post("/api/login", params={"email": "owner@test.local", "password": "password123"})
    assert r.status_code == 200


def test_database_outage_returns_503_not_500(app, client):
    def broken_db():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = broken_db
    r = client.post("/api/login", json={"email": "owner@test.local", "password": "x"})
    assert r.status_code == 503
    assert r.json()["detail"].startswith("Database is unavailable. Please try again shortly.")
    assert "Docker Desktop" in r.json()["detail"] and "connection refused" not in r.text   # the cause, never internals


def test_protected_endpoint_requires_login(client):
    assert client.get("/api/products").status_code == 401
    assert client.get("/api/me").status_code == 401
