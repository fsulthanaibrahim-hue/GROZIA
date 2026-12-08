"""Health check (/api/health): is the API up AND can it reach its database, plus whether AI answers are available.

200 {"status": "healthy", "database": "ok"} when a trivial query succeeds; 503 {"status": "degraded", "database":
"unavailable"} when PostgreSQL cannot be reached (for example Docker Desktop is not running), so the health check never
reports "healthy" while every real request fails. No connection details or errors are returned to the caller; the
reason is logged on the server."""
import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.exceptions import schema_behind
from app.db.session import engine
from app.services.ai import ai_usable

router = APIRouter()
logger = logging.getLogger("grozia.api")


@router.get("/api/health")
def health_check():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - any failure means the database cannot serve requests
        logger.error("Health check: database unavailable: %s", exc.__class__.__name__)
        return JSONResponse(status_code=503, content={
            "status": "degraded", "database": "unavailable", "agent_enabled": ai_usable(),
            "detail": "The database cannot be reached. Start Docker Desktop (the GROZIA database runs there) and try again."})
    behind = schema_behind()
    return {"status": "healthy", "database": "ok", "schema": "behind: run alembic upgrade head" if behind else "up to date",
            "agent_enabled": ai_usable()}  # the shared AI status (app.services.ai)
