"""/api/health tells the truth about the database: healthy only when a query works; 503 'degraded' (no secrets) when
PostgreSQL cannot be reached, which is what made login and every other API answer 503 while Docker was stopped. Login
then answers 503 with a plain message, and a wrong password is still a 401 (never a 503) when the database is up."""
from sqlalchemy.exc import OperationalError

from app.api.endpoints import health


def test_health_reports_the_database(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "healthy" and r.json()["database"] == "ok"


def test_health_is_503_when_the_database_is_down(client, monkeypatch):
    class Down:
        def connect(self):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(health, "engine", Down())
    r = client.get("/api/health")
    assert r.status_code == 503 and r.json()["database"] == "unavailable"
    assert "Docker Desktop" in r.json()["detail"] and "password" not in r.text.lower() and "5433" not in r.text


def test_login_statuses(client, make_user, monkeypatch):
    make_user("owner2@test.local", "Owner", ["billing"])
    assert client.post("/api/login", json={"email": "owner2@test.local", "password": "wrong-password"}).status_code == 401
    assert client.post("/api/login", json={"email": "owner2@test.local"}).status_code == 422
    from app.db import session as db_session

    def broken():
        raise OperationalError("SELECT", {}, Exception("connection refused"))

    from app.main import app
    from app.db.session import get_db

    def down_db():
        broken()
        yield None

    app.dependency_overrides[get_db] = down_db
    try:
        r = client.post("/api/login", json={"email": "owner2@test.local", "password": "wrong-password"})
        assert r.status_code == 503 and "Database is unavailable" in r.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_db, None)
    del db_session
