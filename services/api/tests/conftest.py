"""Test setup: a disposable PostgreSQL database, migrated with Alembic.

Postgres (not SQLite) is required: the app relies on row locks, partial and
unique indexes, ON CONFLICT and timezone-aware timestamps.

Start a throwaway database before running the tests:

    docker run -d --rm --name grozia-test-db -e POSTGRES_USER=t -e POSTGRES_PASSWORD=t \
        -e POSTGRES_DB=t -p 127.0.0.1:55439:5432 postgres:15-alpine

Override with TEST_DB_HOST / TEST_DB_PORT / TEST_DB_USER / TEST_DB_PASSWORD / TEST_DB_NAME.
"""
import os
import sys
from pathlib import Path

import pytest

API_DIR = Path(__file__).resolve().parents[1]

TEST_DB = {
    "DB_HOST": os.getenv("TEST_DB_HOST", "127.0.0.1"),
    "DB_PORT": os.getenv("TEST_DB_PORT", "55439"),
    "DB_USER": os.getenv("TEST_DB_USER", "t"),
    "DB_PASSWORD": os.getenv("TEST_DB_PASSWORD", "t"),
    "DB_NAME": os.getenv("TEST_DB_NAME", "t"),
}

# Never let the suite (which wipes every table) touch the real database.
if TEST_DB["DB_NAME"] == "grozia" or TEST_DB["DB_PORT"] == "5433":
    raise RuntimeError("Refusing to run tests against the application database (grozia / port 5433).")

# Must happen before any app module is imported: database.py reads these at import time,
# and load_dotenv() never overrides variables that are already set.
os.environ.update(TEST_DB)
os.environ["SECRET_KEY"] = "test-secret-key-that-is-at-least-32-characters"
sys.path.insert(0, str(API_DIR))
os.chdir(API_DIR)

import bcrypt  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import models  # noqa: E402
from database import SessionLocal, engine  # noqa: E402

PASSWORD = "password123"
_HASH = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()


def alembic_config() -> Config:
    return Config(str(API_DIR / "alembic.ini"))


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment problem, not a test failure
        pytest.exit(f"Test database not reachable ({exc.__class__.__name__}). See tests/conftest.py.", 2)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    command.upgrade(alembic_config(), "head")
    yield


@pytest.fixture(autouse=True)
def clean_tables():
    """Every test starts with empty tables."""
    yield
    names = ", ".join(t.name for t in reversed(models.Base.metadata.sorted_tables))
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def make_user(db):
    def _make(email: str, role: str, pages: list[str]):
        user = models.User(email=email, hashed_password=_HASH, role=role)
        db.add(user)
        db.flush()
        for page in pages:
            db.add(models.UserPage(user_id=user.id, page=page))
        db.commit()
        return user
    return _make


@pytest.fixture
def app():
    from main import app as fastapi_app
    yield fastapi_app
    fastapi_app.dependency_overrides.clear()


@pytest.fixture
def client(app):
    """Anonymous client."""
    with TestClient(app) as c:
        yield c


@pytest.fixture
def login(app, make_user):
    """login("owner") -> a TestClient holding that role's session cookie."""
    roles = {
        "owner": ("Owner", ["billing", "products", "customers", "complaints", "settings"]),
        "manager": ("Store Manager", ["billing", "products", "customers", "complaints"]),
        "accountant": ("Accountant", ["customers"]),
        "cashier": ("Cashier", ["billing", "products", "customers"]),
    }
    clients = []

    def _login(key: str, email: str | None = None) -> TestClient:
        role, pages = roles[key]
        email = email or f"{key}@test.local"
        make_user(email, role, pages)
        c = TestClient(app)
        r = c.post("/api/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        clients.append(c)
        return c

    yield _login
    for c in clients:
        c.close()
