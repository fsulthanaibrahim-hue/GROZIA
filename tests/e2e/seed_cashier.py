"""Seed the THROWAWAY test database (port 55439) for the Cashier-module browser test: staff, three products with counted
stock (one with a dated batch), nothing else. Refuses to touch any other database."""
from e2e_paths import API_DIR  # repo-relative paths (tests/e2e/e2e_paths.py)
import os
import sys
from datetime import timedelta

os.environ.update(DB_HOST="127.0.0.1", DB_PORT="55439", DB_USER="t", DB_PASSWORD="t", DB_NAME="t",
                  SECRET_KEY="e2e-secret-key-that-is-at-least-32-characters")
sys.path.insert(0, API_DIR)
os.chdir(API_DIR)

import bcrypt  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.services import finance  # noqa: E402

assert engine.url.port == 55439 and engine.url.database == "t", engine.url
command.upgrade(Config("alembic.ini"), "head")

names = ", ".join(t.name for t in reversed(models.Base.metadata.sorted_tables) if t.name not in ("alert_rules", "stock_locations"))
with engine.begin() as conn:
    conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))

H = bcrypt.hashpw(b"password123", bcrypt.gensalt(rounds=4)).decode()
USERS = {
    "owner@e2e.local": ("Owner", ["billing", "products", "customers", "complaints", "alerts", "accounts", "settings"]),
    "manager@e2e.local": ("Store Manager", ["billing", "products", "customers", "complaints", "alerts"]),
    "accountant@e2e.local": ("Accountant", ["customers", "accounts"]),
    "cashier@e2e.local": ("Cashier", ["billing", "returns", "products", "customers"]),
    "cashier2@e2e.local": ("Cashier", ["billing", "returns", "products", "customers"]),
}
db = SessionLocal()
ids = {}
for email, (role, pages) in USERS.items():
    u = models.User(email=email, hashed_password=H, role=role)
    db.add(u)
    db.flush()
    ids[email] = u.id
    db.add_all([models.UserPage(user_id=u.id, page=p) for p in pages])

today = finance.today_ist()
for name, cat, price, gst, cost, stock, reorder, code in (
    ("Milk 1L", "Dairy", 60, 5, 50, 20, 5, "8901234567890"),
    ("Basmati Rice 5kg", "Grocery", 500, 5, 440, 3, 2, "8909876543210"),
    ("Brown Bread", "Bakery", 45, 0, 30, 10, 2, None),
):
    p = models.Product(name=name, category=cat, price=price, gst_rate=gst, cost_price=cost, reorder_level=reorder, barcode=code,
                       stock_quantity=stock)
    db.add(p)
    db.flush()
    mv = models.StockMovement(product_id=p.id, movement_type="count", quantity_change=stock, quantity_after=stock,
                              reason="Opening stock count", created_by=ids["owner@e2e.local"])
    db.add(mv)
    db.flush()
    if name == "Milk 1L":  # 8 of the 20 units in a dated batch
        db.add(models.StockBatch(product_id=p.id, batch_number="MLK-2611", manufactured_on=today - timedelta(days=2),
                                 expires_on=today + timedelta(days=5), received_quantity=8, remaining_quantity=8,
                                 received_on=today - timedelta(days=1), created_by=ids["owner@e2e.local"]))
db.commit()
print("seeded", ids)
