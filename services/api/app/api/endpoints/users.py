"""Staff accounts and their page assignments (Owner only), plus the one-time demo seed."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_role
from app.core.permissions import ALL_PAGES, DEFAULT_PAGES
from app.core.security import hash_password
from app.db.session import get_db
from app.schemas.auth import PageAssignment
from app.services.audit import record, write_audit
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()


@router.get("/api/seed")
def seed_users(db: Session = Depends(get_db), user: dict = Depends(require_role(["Owner", "Store Manager"]))):
    if db.query(models.User).count() > 0:
        return {"message": "Users already exist!"}
    hashed_pw = hash_password("password123")
    owner = models.User(email="owner@grozia.com", hashed_password=hashed_pw, role="Owner")
    manager = models.User(email="manager@grozia.com", hashed_password=hashed_pw, role="Store Manager")
    accountant = models.User(email="accountant@grozia.com", hashed_password=hashed_pw, role="Accountant")
    cashier = models.User(email="cashier@grozia.com", hashed_password=hashed_pw, role="Cashier")
    db.add_all([owner, manager, accountant, cashier])
    db.flush()
    for u in (owner, manager, accountant, cashier):
        for p in DEFAULT_PAGES[u.email]:
            db.add(models.UserPage(user_id=u.id, page=p))
    write_audit(db, "system", "SEED", "Created 3 demo users")
    db.commit()
    return {"message": "Seeded Owner, Store Manager, Accountant, and Cashier successfully!"}


# --- PAGE ASSIGNMENT (Owner only) ---
@router.get("/api/users")
def list_users(p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
               user: dict = Depends(require_role(["Owner"]))):
    query = db.query(models.User).order_by(models.User.id)
    if p is None:
        rows, total = query.all(), None
    else:
        rows, total, p = paginate(query, p)
    pages_by_user: dict[int, list[str]] = {u.id: [] for u in rows}
    for uid, page in db.query(models.UserPage.user_id, models.UserPage.page).filter(models.UserPage.user_id.in_(list(pages_by_user))).all():
        pages_by_user[uid].append(page)
    out = [{"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "is_active": u.is_active,
            "pages": sorted(pages_by_user[u.id])} for u in rows]
    return out if p is None else envelope(out, total, p)


@router.put("/api/users/{user_id}/pages")
def set_user_pages(user_id: int, body: PageAssignment, db: Session = Depends(get_db),
                   user: dict = Depends(require_role(["Owner"]))):
    target = db.get(models.User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    invalid = [p for p in body.pages if p not in ALL_PAGES]
    if invalid:
        raise HTTPException(status_code=400, detail=f"Unknown pages: {invalid}")
    pages = sorted(set(body.pages))
    if target.email == user["sub"] and "settings" not in pages:
        raise HTTPException(status_code=400, detail="You cannot remove Settings from your own account")
    before = sorted(p for (p,) in db.query(models.UserPage.page).filter(models.UserPage.user_id == user_id).all())
    db.query(models.UserPage).filter(models.UserPage.user_id == user_id).delete()
    for p in pages:
        db.add(models.UserPage(user_id=user_id, page=p))
    record(db, user["sub"], "ASSIGN_PAGES", details=f"{target.email}: {pages}", entity_type="user", entity_id=target.id,
           old={"pages": before}, new={"pages": pages})
    db.commit()
    return {"user_id": user_id, "pages": pages}


@router.get("/api/pages")
def list_pages(user: dict = Depends(require_role(["Owner"]))):
    return ALL_PAGES
