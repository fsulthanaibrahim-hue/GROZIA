"""Sign in, sign out and the signed-in user (/api/login, /api/logout, /api/me, /api/me/theme)."""
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import get_current_user
from app.core.security import create_access_token, decode_access_token, verify_password
from app.db.session import get_db
from app.schemas.auth import LoginRequest
from app.services.audit import write_audit

router = APIRouter()
logger = logging.getLogger("grozia.api")

# The signed-in person's Light/Dark choice, mirrored into a readable cookie so the web app's server can render the
# right theme in the first HTML (no flash). It holds only "light" or "dark": no identity, nothing secret. The account
# setting (users.ui_theme) is the source of truth; login and /api/me re-sync the cookie, logout removes it.
THEME_COOKIE = "grozia_theme"
THEMES = ("light", "dark")


def _theme_of(user) -> str:
    return user.ui_theme if user.ui_theme in THEMES else "light"


def _set_theme_cookie(response: Response, theme: str) -> None:
    response.set_cookie(key=THEME_COOKIE, value=theme, httponly=False, samesite="lax", secure=False, path="/")


@router.post("/api/login")
def login(response: Response, body: LoginRequest | None = None,
          email: str | None = None, password: str | None = None,
          db: Session = Depends(get_db)):
    # Credentials come in the JSON body. Query parameters are still accepted for
    # older clients, but they leak passwords into URLs and logs, so avoid them.
    if body is not None:
        email, password = body.email, body.password
    email = (email or "").strip()
    if not email or not password:
        raise HTTPException(status_code=422, detail="Email and password are required")

    user = db.query(models.User).filter(func.lower(models.User.email) == email.lower()).first()
    try:
        valid = user is not None and verify_password(password, user.hashed_password)
    except ValueError:
        # Malformed hash stored for this user: treat as a failed login, but log it.
        logger.error("Unreadable password hash for user %s", user.email if user else email)
        valid = False
    if not valid:
        # Same message for unknown email and wrong password, so accounts can't be probed.
        raise HTTPException(status_code=401, detail="Invalid email or password")

    if not user.is_active:  # only after the password matched, so this does not reveal which emails exist
        write_audit(db, user.email, "LOGIN_REFUSED", "Deactivated account")
        db.commit()
        raise HTTPException(status_code=403, detail="This account has been deactivated. Contact the Owner.")

    token = create_access_token(user.email, user.role, user.token_version)
    user.last_login_at = models.utcnow()
    write_audit(db, user.email, "LOGIN", f"Role: {user.role}")
    db.commit()

    response.set_cookie(key="access_token", value=token, httponly=True, samesite="lax", secure=False, path="/")
    response.set_cookie(key="user_role", value=user.role, httponly=False, samesite="lax", secure=False, path="/")
    _set_theme_cookie(response, _theme_of(user))  # this account's own theme, replacing whoever signed in before
    return {"message": f"Welcome {user.role}!", "role": user.role}


@router.post("/api/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get("access_token")
    if token:  # record who signed out when the session was still valid; signing out always works
        try:
            email = decode_access_token(token).get("sub")
            if email and db.query(models.User.id).filter(models.User.email == email).first():
                write_audit(db, email, "LOGOUT", "")
                db.commit()
        except Exception:  # an expired or invalid token: nothing to record
            db.rollback()
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("user_role", path="/")
    response.delete_cookie(THEME_COOKIE, path="/")  # the sign-in page and the next person start from the default
    return {"message": "Logged out"}


# --- ME ---
@router.get("/api/me")
def get_me(response: Response, payload: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    # Same token check as every other endpoint. An expired session is a routine 401 (the app goes back to
    # the login page), not an error worth logging - uvicorn's access log already records the 401.
    user = db.query(models.User).filter(models.User.email == payload.get("sub")).first()
    if not user:
        raise HTTPException(status_code=401, detail="User no longer exists")
    pages = [p.page for p in db.query(models.UserPage).filter(models.UserPage.user_id == user.id).all()]
    theme = _theme_of(user)
    _set_theme_cookie(response, theme)  # keeps the cookie in step if it was cleared or changed on another device
    return {"id": user.id, "email": user.email, "role": user.role, "full_name": user.full_name, "pages": pages,
            "theme": theme}


class ThemeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["light", "dark"]


@router.put("/api/me/theme")
def set_my_theme(body: ThemeIn, response: Response, payload: dict = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Save the signed-in person's own theme. There is no user id in the request: it always changes the caller's own
    row, so one person's choice (the Owner's included) never changes anyone else's."""
    user = db.get(models.User, payload["uid"])  # the account behind this session, checked by get_current_user
    if user.ui_theme != body.theme:
        user.ui_theme = body.theme
        db.commit()
    _set_theme_cookie(response, body.theme)
    return {"theme": body.theme}
