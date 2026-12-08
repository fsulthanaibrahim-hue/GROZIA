"""Seed the THROWAWAY test database (port 55439) with staff users and one product for browser testing."""
from e2e_paths import API_DIR  # repo-relative paths (tests/e2e/e2e_paths.py)
import os
import sys

os.environ.update(DB_HOST="127.0.0.1", DB_PORT="55439", DB_USER="t", DB_PASSWORD="t", DB_NAME="t",
                  SECRET_KEY="e2e-secret-key-that-is-at-least-32-characters")
sys.path.insert(0, API_DIR)
os.chdir(API_DIR)

import bcrypt  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402

assert engine.url.port == 55439 and engine.url.database == "t", engine.url

names = ", ".join(t.name for t in reversed(models.Base.metadata.sorted_tables) if t.name not in ("alert_rules", "stock_locations"))
with engine.begin() as conn:
    conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))

H = bcrypt.hashpw(b"password123", bcrypt.gensalt(rounds=4)).decode()
USERS = {
    "owner@e2e.local": ("Owner", ["billing", "products", "customers", "complaints", "alerts", "accounts", "settings"]),
    "manager@e2e.local": ("Store Manager", ["billing", "products", "customers", "complaints", "alerts"]),
    "accountant@e2e.local": ("Accountant", ["customers", "accounts"]),
    "cashier@e2e.local": ("Cashier", ["billing", "returns", "products", "customers"]),
}
db = SessionLocal()
for email, (role, pages) in USERS.items():
    u = models.User(email=email, hashed_password=H, role=role)
    db.add(u)
    db.flush()
    db.add_all([models.UserPage(user_id=u.id, page=p) for p in pages])
db.add(models.Product(name="Milk 1L", category="Dairy", price=60, gst_rate=5, cost_price=50))
db.commit()
print("seeded")
