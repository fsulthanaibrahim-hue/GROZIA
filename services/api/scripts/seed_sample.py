import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run from anywhere: python scripts/seed_sample.py

from app import models
from app.db.session import SessionLocal

db = SessionLocal()
if db.query(models.Product).count() == 0:
    db.add_all([
        models.Product(name="Biscuit", category="Bakery", price=20, reorder_level=10),
        models.Product(name="Cake", category="Bakery", price=100, reorder_level=10),
    ])
if db.query(models.Customer).count() == 0:
    db.add_all([
        models.Customer(name="Rahul", credit_limit=5000),
        models.Customer(name="Fathima", credit_limit=1000),
    ])
if db.query(models.Complaint).count() == 0:
    db.add_all([
        models.Complaint(customer_name="Rahul", description="Biscuits out of stock", category="availability", status="open"),
        models.Complaint(customer_name="Fathima", description="Cake was stale", category="quality", status="open"),
    ])
db.commit()
print("sample data added")
