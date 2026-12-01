import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run from anywhere: python scripts/assign_pages.py

from app import models
from app.core.permissions import DEFAULT_PAGES
from app.db.session import SessionLocal

db = SessionLocal()
for email, pages in DEFAULT_PAGES.items():
    u = db.query(models.User).filter(models.User.email == email).first()
    if not u:
        continue
    for p in pages:
        exists = db.query(models.UserPage).filter_by(user_id=u.id, page=p).first()
        if not exists:
            db.add(models.UserPage(user_id=u.id, page=p))
db.commit()
print("done")
