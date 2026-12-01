"""Settings from the environment. services/api/.env is loaded here, once, before anything reads a variable.

Variables already set in the environment win over .env (Docker Compose and the test suite rely on that).
"""
import os
from datetime import timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

# India has no daylight saving, so a fixed offset is exact (and avoids needing tzdata on Windows).
IST = timezone(timedelta(hours=5, minutes=30), "IST")

# Browsers allowed to call the API directly (the web app normally goes through its own /api proxy).
CORS_ORIGINS = ["http://localhost", "http://localhost:3000"]


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def shop_profile() -> dict:
    """Shop details printed on bills: the Owner's Settings > Business profile, else the SHOP_* variables.
    Nothing is invented: empty values are left off the receipt."""
    from app.services.settings import shop_profile as _from_settings  # late import: settings needs the database
    return _from_settings()
