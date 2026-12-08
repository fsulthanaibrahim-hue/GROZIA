"""Database engine and sessions (PostgreSQL). Connection settings come from the DB_* environment variables."""
import os

from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.config import require_env

SQLALCHEMY_DATABASE_URL = URL.create(
    drivername="postgresql+psycopg2",
    username=require_env("DB_USER"),
    password=require_env("DB_PASSWORD"),
    host=os.getenv("DB_HOST", "127.0.0.1"),
    port=int(os.getenv("DB_PORT", "5433")),
    database=require_env("DB_NAME"),
)

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    pool_pre_ping=True,
    # Give up on a database that is not answering after 5 s (e.g. Docker Desktop still starting) instead of hanging the
    # request: the caller gets the "Database is unavailable" 503 at once, and the next request tries again.
    connect_args={"connect_timeout": 5},
    pool_size=5,
    max_overflow=10,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    """FastAPI dependency: one session per request, always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
