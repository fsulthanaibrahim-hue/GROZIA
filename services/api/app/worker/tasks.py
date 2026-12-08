"""Celery tasks. Each one opens its own database session; its work and result are recorded in job_runs."""
import logging

from sqlalchemy.exc import OperationalError

from app.db.session import SessionLocal
from app.services import expiry_alerts
from app.worker.celery_app import EXPIRY_TASK, celery

log = logging.getLogger("grozia.worker")


@celery.task(name=EXPIRY_TASK, bind=True, autoretry_for=(OperationalError,), retry_backoff=30, retry_backoff_max=600,
             max_retries=3)
def expiry_scan(self, trigger: str = "worker") -> dict:
    """Scan every Godown and Store batch for expiry and raise the alerts / notifications / emails that are due.
    Safe to run again or to retry: alerts are unique per batch, location, level and expiry date."""
    trigger = trigger if trigger in ("beat", "manual", "worker") else "worker"
    db = SessionLocal()
    try:
        out = expiry_alerts.run_job(db, trigger, task_id=self.request.id)
        log.info("expiry scan (%s) done: %s", trigger, {k: out[k] for k in ("date", "batches_checked", "alerts_created", "duration_ms")})
        out.pop("alert_ids", None)
        return out
    finally:
        db.close()
