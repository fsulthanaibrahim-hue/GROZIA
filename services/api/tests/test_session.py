"""Expired or tampered login sessions: a clear 401, the same on every endpoint, and no alarming log output."""
from datetime import datetime, timedelta, timezone

from jose import jwt

from app.core.security import ALGORITHM, SECRET_KEY


def token(email: str, role: str, minutes: int, key: str = SECRET_KEY) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    return jwt.encode({"sub": email, "role": role, "exp": exp}, key, algorithm=ALGORITHM)


def test_expired_session(client, make_user, capsys):
    make_user("owner@test.local", "Owner", ["settings"])
    client.cookies.set("access_token", token("owner@test.local", "Owner", -5))
    for path in ("/api/me", "/api/products", "/api/ai/insights"):
        r = client.get(path)
        assert r.status_code == 401 and r.json()["detail"] == "Your session has expired. Please log in again.", path
    assert "CRITICAL" not in capsys.readouterr().out


def test_tampered_token_and_valid_token(client, make_user, capsys):
    make_user("owner@test.local", "Owner", ["settings"])
    client.cookies.set("access_token", token("owner@test.local", "Owner", 30, key="not-the-server-secret-but-32-chars-long"))
    r = client.get("/api/me")
    assert r.status_code == 401 and r.json()["detail"] == "Invalid token. Please log in again."
    client.cookies.set("access_token", token("owner@test.local", "Owner", 30))
    me = client.get("/api/me")
    assert me.status_code == 200 and me.json()["email"] == "owner@test.local" and me.json()["pages"] == ["settings"]
    assert "CRITICAL" not in capsys.readouterr().out


def test_no_cookie_and_deleted_user(client, make_user, db):
    assert client.get("/api/me").status_code == 401
    u = make_user("gone@test.local", "Cashier", [])
    client.cookies.set("access_token", token("gone@test.local", "Cashier", 30))
    db.delete(u)
    db.commit()
    assert client.get("/api/me").json()["detail"] == "User no longer exists"


def test_responses_close_the_connection(client):
    """The /api proxy must not reuse a connection the API may be closing (see main.CloseConnections)."""
    r = client.get("/api/health")
    assert r.status_code == 200 and r.headers["connection"] == "close"
    assert client.get("/api/me").headers["connection"] == "close"  # error responses too
