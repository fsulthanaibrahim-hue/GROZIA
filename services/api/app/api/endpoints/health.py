"""Liveness check (/api/health), also reporting whether AI answers are available."""
from fastapi import APIRouter

from app.services.ai import ai_usable

router = APIRouter()


@router.get("/api/health")
def health_check():
    return {"status": "healthy", "agent_enabled": ai_usable()}  # the shared AI status (app.services.ai)
