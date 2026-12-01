"""Passwords (bcrypt) and the session token (JWT in the httponly access_token cookie)."""
import os
from datetime import datetime, timedelta, timezone

import bcrypt
from jose import jwt

from app.core import config  # noqa: F401  - loads .env before SECRET_KEY is read

# No fallback: refuse to start without a real secret.
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY or len(SECRET_KEY) < 32:
    raise RuntimeError("SECRET_KEY must be set in .env and be at least 32 characters")
ALGORITHM = "HS256"
TOKEN_LIFETIME = timedelta(hours=1)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    """True when the password matches. Raises ValueError for an unreadable stored hash."""
    return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))


def create_access_token(email: str, role: str, version: int = 0) -> str:
    """ver: the account's token_version when signing in. A password reset or deactivation raises it, which ends this
    session (app.api.dependencies.get_current_user compares them on every request)."""
    expire = datetime.now(timezone.utc) + TOKEN_LIFETIME
    return jwt.encode({"sub": email, "role": role, "ver": version, "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    """The token's claims. Raises jose's ExpiredSignatureError / JWTError for an expired or invalid token."""
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], options={"require_exp": True})
