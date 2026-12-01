"""FastAPI dependencies for authentication (the session cookie) and access control (roles and assigned pages)."""
from fastapi import Depends, HTTPException, Request
from jose import ExpiredSignatureError, JWTError
from sqlalchemy.orm import Session

from app import models
from app.core.security import decode_access_token
from app.db.session import get_db


def get_current_user(request: Request, db: Session = Depends(get_db)) -> dict:
    """The signed-in user's claims, checked against the account on every request: a deactivated account, a changed
    role or a password reset (token_version) ends the session at once, not when the token expires."""
    token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = decode_access_token(token)
    except ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Your session has expired. Please log in again.")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token. Please log in again.")
    if not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Invalid token")
    U = models.User
    row = db.query(U.id, U.role, U.is_active, U.token_version).filter(U.email == payload["sub"]).first()
    if row is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    if not row.is_active:
        raise HTTPException(status_code=401, detail="This account has been deactivated. Contact the Owner.")
    if int(payload.get("ver", 0)) != row.token_version or payload.get("role") != row.role:
        raise HTTPException(status_code=401, detail="Your account was changed. Please log in again.")
    payload["uid"] = row.id
    return payload


def require_role(allowed_roles: list[str]):
    def role_checker(user: dict = Depends(get_current_user)):
        if user.get("role") not in allowed_roles:
            raise HTTPException(status_code=403, detail=f"Forbidden: Role {user.get('role')} not allowed")
        return user
    return role_checker


def require_page(page: str):
    def page_checker(user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        db_user = db.query(models.User).filter(models.User.email == user.get("sub")).first()
        if not db_user:
            raise HTTPException(status_code=401, detail="User no longer exists")
        assigned = (
            db.query(models.UserPage.id)
            .filter(models.UserPage.user_id == db_user.id, models.UserPage.page == page)
            .first()
        )
        if not assigned:
            raise HTTPException(status_code=403, detail=f"Forbidden: page '{page}' is not assigned to your account")
        return user
    return page_checker


def require_any_page(pages: list[str]):
    """Allow the request if at least one of `pages` is assigned to the user."""
    def page_checker(user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        db_user = db.query(models.User).filter(models.User.email == user.get("sub")).first()
        if not db_user:
            raise HTTPException(status_code=401, detail="User no longer exists")
        assigned = (
            db.query(models.UserPage.id)
            .filter(models.UserPage.user_id == db_user.id, models.UserPage.page.in_(pages))
            .first()
        )
        if not assigned:
            raise HTTPException(status_code=403, detail=f"Forbidden: none of {pages} is assigned to your account")
        return user
    return page_checker


def forbid_roles(blocked: list[str]):
    """Deny write endpoints to specific roles (e.g. read-only Cashier)."""
    def checker(user: dict = Depends(get_current_user)):
        if user.get("role") in blocked:
            raise HTTPException(status_code=403, detail=f"Forbidden: Role {user.get('role')} is read-only")
        return user
    return checker
