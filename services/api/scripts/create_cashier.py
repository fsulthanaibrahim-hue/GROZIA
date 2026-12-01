import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run from anywhere: python scripts/create_cashier.py

import getpass

import bcrypt

from app import models
from app.core.permissions import DEFAULT_PAGES
from app.db.session import SessionLocal

EMAIL = "cashier@grozia.com"
ROLE = "Cashier"

db = SessionLocal()
if db.query(models.User).filter(models.User.email == EMAIL).first():
    print("Cashier already exists.")
    raise SystemExit

pw = getpass.getpass("Choose a password for the cashier (min 8 chars): ")
if len(pw) < 8:
    raise SystemExit("Password too short.")

hashed = bcrypt.hashpw(pw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
user = models.User(email=EMAIL, hashed_password=hashed, role=ROLE)
db.add(user)
db.flush()
for p in DEFAULT_PAGES[EMAIL]:
    db.add(models.UserPage(user_id=user.id, page=p))
db.add(models.AuditLog(user_email="system", action="CREATE_USER", details=f"{EMAIL} ({ROLE})"))
db.commit()
print("Cashier created with pages:", DEFAULT_PAGES[EMAIL])
