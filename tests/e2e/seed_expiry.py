"""THROWAWAY test DB (port 55439): staff from seed_testdb.py plus batches around their expiry, in Godown and Store."""
from e2e_paths import API_DIR  # repo-relative paths (tests/e2e/e2e_paths.py)
import os
import runpy
import sys
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).parent
runpy.run_path(str(HERE / "seed_testdb.py"))          # truncates the test DB and adds the 4 staff users + Milk

os.environ.update(DB_HOST="127.0.0.1", DB_PORT="55439", DB_USER="t", DB_PASSWORD="t", DB_NAME="t")
sys.path.insert(0, API_DIR)
from app import models  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.services import finance  # noqa: E402

assert engine.url.port == 55439 and engine.url.database == "t", engine.url
today = finance.today_ist()
db = SessionLocal()
milk = db.query(models.Product).filter_by(name="Milk 1L").one()
butter = models.Product(name="Butter 100g", category="Dairy", price=58, cost_price=45, unit="piece")
cheese = models.Product(name="Cheese Slices", category="Dairy", price=140, cost_price=110, unit="pack")
db.add_all([butter, cheese])
db.flush()


def put(p, loc, number, qty, days, cost):
    db.add(models.StockBatch(product_id=p.id, batch_number=number, location_id=loc, received_quantity=max(qty, 1), remaining_quantity=qty,
                             received_on=today - timedelta(days=5), expires_on=today + timedelta(days=days), unit_cost=cost))
    if loc == models.STORE_ID:
        p.stock_quantity = (p.stock_quantity or 0) + qty
    else:
        row = db.query(models.LocationStock).filter_by(product_id=p.id, location_id=loc).first()
        if row is None:
            db.add(models.LocationStock(product_id=p.id, location_id=loc, quantity=qty))
        else:
            row.quantity += qty


put(milk, models.GODOWN_ID, "MILK-001", 20, 2, 50)      # Godown, 2 days
put(milk, models.STORE_ID, "MILK-002", 8, 1, 50)        # same product in the Store, tomorrow
put(butter, models.STORE_ID, "BUT-005", 10, 2, 45)      # Store, 2 days
put(cheese, models.GODOWN_ID, "CHS-009", 6, 0, None)    # Godown, today, missing cost
put(cheese, models.STORE_ID, "CHS-007", 3, -1, 110)     # Store, expired yesterday
put(butter, models.GODOWN_ID, "BUT-001", 0, 1, 45)      # zero quantity: no alert
db.commit()
print("seeded expiry batches for", today)
