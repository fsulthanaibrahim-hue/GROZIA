"""The GROZIA API application: middleware, error handlers and every route (app.api.router).

The database schema is managed by Alembic: run `alembic upgrade head` (see README).
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.services import audit  # noqa: F401  - registers the audit-log hook (user, role, module on every entry)
from app.core.config import CORS_ORIGINS
from app.core.exceptions import register_exception_handlers
from app.middleware.close_connections import CloseConnections

app = FastAPI(title="GROZIA API")

app.add_middleware(CloseConnections)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
register_exception_handlers(app)
app.include_router(api_router)
