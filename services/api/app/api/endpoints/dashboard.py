"""Dashboard summary (/api/dashboard/stats)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import require_role
from app.db.session import get_db
from app.services.dashboard import dashboard_stats
from app.services.operations import operations

router = APIRouter()


@router.get("/api/dashboard/stats")
def get_dashboard_stats(db: Session = Depends(get_db), user: dict = Depends(require_role(["Owner", "Store Manager"]))):
    return dashboard_stats(db)


@router.get("/api/dashboard/operations")
def get_operations(db: Session = Depends(get_db), user: dict = Depends(require_role(["Owner", "Store Manager"]))):
    """Daily operations for the Manager (and Owner) dashboard: every figure is counted from the records, Store and
    Godown kept apart."""
    return operations(db)
