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
# No real mail from the test suite, whatever services/api/.env says: tests that send point SMTP_* at their own local
# SMTP server (tests/smtp_server.py). An empty value set here wins over .env (load_dotenv never overrides).
for _k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM_EMAIL", "SMTP_FROM_NAME", "SMTP_USE_TLS", "SMTP_USE_SSL"):
    os.environ[_k] = ""
sys.path.insert(0, str(API_DIR))
os.chdir(API_DIR)

import bcrypt  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models
from app.db.session import SessionLocal, engine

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
        # Restore the seed data that migration 0006 creates (TRUNCATE removed it).
        conn.execute(text("""
            INSERT INTO alert_rules (name, description, trigger_event, alert_type, conditions, priority,
                                     recipient_roles, is_active, is_system, created_at)
            VALUES ('Cashier Product Return Request',
                    'Raised automatically when a cashier submits a product return request that passes validation.',
                    'return_request.created', 'return_request', '{}'::jsonb, 'normal',
                    '["Store Manager", "Owner"]'::jsonb, true, true, now())
        """))
        # ... and the Store / Godown locations that migration 0025 creates
        conn.execute(text("INSERT INTO stock_locations (id, code, name) VALUES (1, 'STORE', 'Store'), (2, 'GODOWN', 'Godown')"))
        conn.execute(text("SELECT setval(pg_get_serial_sequence('stock_locations', 'id'), 2)"))


@pytest.fixture(autouse=True)
def fresh_ai_status():
    """The AI status is remembered per API process; every test starts unverified."""
    from app.services import ai
    ai._state.update(status=None, detail=None, checked_at=None, key=None)
    yield


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


def clock_in(client, opening_cash=0) -> dict:
    """Open this user's own shift (D1: Owner, Store Manager and Cashier sell only during their own open shift).
    Called explicitly by every test that sells as the Owner or Store Manager, so a missing shift is never hidden."""
    r = client.post("/api/shifts/open", json={"opening_cash": opening_cash})
    assert r.status_code == 201, r.text
    return r.json()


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
    from app.main import app as fastapi_app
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
        "owner": ("Owner", ["billing", "products", "customers", "complaints", "alerts", "accounts", "settings"]),
        "manager": ("Store Manager", ["billing", "products", "customers", "complaints", "alerts"]),
        "accountant": ("Accountant", ["customers", "accounts"]),
        "cashier": ("Cashier", ["billing", "returns", "products", "customers"]),
    }
    clients = []

    def _login(key: str, email: str | None = None, open_shift: bool = True) -> TestClient:
        """A Cashier clocks in (opening cash 0) unless open_shift=False: cashiers bill only during a shift."""
        role, pages = roles[key]
        email = email or f"{key}@test.local"
        make_user(email, role, pages)
        c = TestClient(app)
        r = c.post("/api/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        if role == "Cashier" and open_shift:
            r = c.post("/api/shifts/open", json={"opening_cash": 0})
            assert r.status_code == 201, r.text
        clients.append(c)
        return c

    yield _login
    for c in clients:
        c.close()


# ------------------------------------------------------------------ shared by the AI finance tests

from app.services import finance
from datetime import timedelta  # noqa: E402

TODAY = finance.today_ist()
YESTERDAY = TODAY - timedelta(days=1)


def _set_dates(module, today):
    """The date names a test module uses, recomputed for `today` (TODAY keeps its type: a date, or an ISO string)."""
    if isinstance(getattr(module, "TODAY", None), str):
        module.TODAY = today.isoformat()
    elif hasattr(module, "TODAY"):
        module.TODAY = today
    if hasattr(module, "YESTERDAY"):
        module.YESTERDAY = today - timedelta(days=1)
    if hasattr(module, "LAST_MONTH"):
        module.LAST_MONTH = today.replace(day=1) - timedelta(days=1)


@pytest.fixture(autouse=True)
def current_dates():
    """Every test sees today's date (Asia/Kolkata) as of the moment it starts, not as of when the test files were
    imported: a run that crosses midnight would otherwise compare yesterday's constants with the app's today.
    Refreshes TODAY / YESTERDAY / LAST_MONTH in this module and in every test module (several copy them at import)."""
    today = finance.today_ist()
    tests_dir = str(Path(__file__).resolve().parent)
    for mod in list(sys.modules.values()):
        if getattr(mod, "__file__", None) and str(Path(mod.__file__).resolve().parent) == tests_dir:
            _set_dates(mod, today)
    yield


def at(day, hour=11):
    return finance.day_start(day) + timedelta(hours=hour)


@pytest.fixture
def books(db, login):
    """Today: cash bill 2 Milk + 1 Rice with Rs.10 bill discount (664.00) and a cash bill of 1 Bread (45.00, no cost, no GST
    rate); rent Rs.300 by bank. Yesterday: UPI bill 1 Milk (62.50); electricity Rs.100 paid in cash; cash counted Rs.10 short."""
    milk = models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5, cost_price=50)
    rice = models.Product(name="Rice 5kg", category="Grocery", price=549, gst_rate=18, cost_price=480)
    bread = models.Product(name="Bread", category="Bakery", price=45)
    db.add_all([milk, rice, bread])
    db.commit()
    cashier, owner, acc = login("cashier"), login("owner"), login("accountant")

    def bill(items, when, method="cash", **extra):
        r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya", "items": items,
                                                       "payment_method": method, "amount_tendered": 2000 if method == "cash" else None, **extra})
        assert r.status_code == 200, r.text
        b = db.get(models.Bill, r.json()["bill"]["id"])
        b.created_at = when
        db.commit()

    bill([{"product_id": milk.id, "quantity": 2}, {"product_id": rice.id, "quantity": 1}], at(TODAY), bill_discount=10)
    bill([{"product_id": bread.id, "quantity": 1}], at(TODAY, 12))
    bill([{"product_id": milk.id, "quantity": 1}], at(YESTERDAY, 19), method="upi")
    for d, cat, amt, mode in ((TODAY, "rent", 300, "bank"), (YESTERDAY, "utilities", 100, "cash")):
        r = acc.post("/api/accounts/expenses", json={"expense_date": d.isoformat(), "category": cat, "description": cat.title(),
                                                     "amount": amt, "payment_mode": mode})
        assert r.status_code == 201, r.text
    r = acc.post("/api/accounts/cash/verifications", json={"business_date": YESTERDAY.isoformat(), "opening_cash": 1000, "actual_cash": 890})
    assert r.status_code == 201, r.text
    return {"owner": owner, "acc": acc, "cashier": cashier}


@pytest.fixture
def claude(monkeypatch):
    """Point the real Anthropic SDK at a stand-in transport (tests/fake_claude.py); returns (install, recorder)."""
    import anthropic
    from app.services import ai
    from tests import fake_claude as fc
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-TEST-ONLY-not-a-real-key-0000000000000000000000")
    rec = fc.Recorder()

    def install(reply):
        monkeypatch.setattr(ai, "_client", anthropic.AsyncAnthropic(
            api_key="sk-ant-api03-TEST-ONLY-not-a-real-key-0000000000000000000000", base_url="https://claude.test", max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=fc.transport(reply, rec))))
    return install, rec
