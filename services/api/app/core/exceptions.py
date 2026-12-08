"""Errors turned into plain answers: database outages and a schema that is behind the code."""
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.db.session import engine

logger = logging.getLogger("grozia.api")
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def schema_behind() -> str | None:
    """'0013 < 0014' when the database has not been migrated to the code's Alembic head, else None."""
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        head = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
        with engine.connect() as conn:
            current = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
        return None if current == head else f"{current} < {head}"
    except Exception:  # never block start-up on this check
        return None


async def database_unavailable(request: Request, exc: OperationalError):
    # Connection refused, server restarting, network drop, etc. Report it as a
    # temporary outage instead of a generic 500 so clients can show a real message.
    logger.error("Database error on %s %s: %s", request.method, request.url.path, exc.orig)
    return JSONResponse(status_code=503, content={"detail": "Database is unavailable. Please try again shortly. "
                                                            "(If this continues, start Docker Desktop: the GROZIA database runs there.)"})


async def schema_mismatch(request: Request, exc: ProgrammingError):
    # A column or table the code expects is missing: the API was updated before `alembic upgrade head` ran (with
    # --reload this happens the moment a model changes). Say so in the log; users get a plain "being updated".
    if getattr(exc.orig, "pgcode", None) in ("42703", "42P01"):  # undefined column / undefined table
        logger.error("Database schema is behind the code (%s) on %s %s: %s. Run: alembic upgrade head",
                     schema_behind() or "version unknown", request.method, request.url.path, str(exc.orig).splitlines()[0])
        behind = schema_behind()
        detail = ("The database is not up to date with this version of GROZIA"
                  + (f" (database {behind.replace(' < ', ', code ')})" if behind else "")
                  + ". Nothing was saved. The administrator must run: alembic upgrade head") if behind else \
            "The system is being updated. Please try again in a minute."
        return JSONResponse(status_code=503, content={"detail": detail})
    raise exc


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(OperationalError, database_unavailable)
    app.add_exception_handler(ProgrammingError, schema_mismatch)
    behind = schema_behind()
    if behind:
        logger.error("Database schema is behind the code (%s). Run: alembic upgrade head", behind)
