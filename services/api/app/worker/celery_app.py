"""GROZIA's one Celery application: the broker (Redis), the worker's tasks and the Celery Beat schedule.

  worker:  celery -A app.worker.celery_app worker --loglevel=INFO          (Windows host: add --pool=solo)
  beat:    celery -A app.worker.celery_app beat --loglevel=INFO --schedule <file>   (exactly ONE beat process)

Settings (services/api/.env or the container environment):
  CELERY_BROKER_URL              default redis://127.0.0.1:6379/0 (Compose: redis://redis:6379/0)
  EXPIRY_SCAN_TIME               daily run, Asia/Kolkata local time, HH:MM (default 07:00)
  EXPIRY_SCAN_INTERVAL_SECONDS   TESTING ONLY: run every N seconds instead of daily (leave unset in normal use)
The schedule is evaluated in Asia/Kolkata; expiry dates are compared with the IST calendar date (finance.today_ist)."""
import logging
import os
import re

from celery import Celery
from celery.schedules import crontab

import app.core.config  # noqa: F401  (loads services/api/.env, like the API)

TIMEZONE = "Asia/Kolkata"
EXPIRY_TASK = "grozia.expiry_scan"


def scan_time() -> tuple[int, int]:
    raw = os.getenv("EXPIRY_SCAN_TIME", "07:00").strip()
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", raw)
    if not m:
        logging.getLogger("grozia.worker").warning("EXPIRY_SCAN_TIME=%r is not HH:MM; using 07:00", raw)
        return 7, 0
    return int(m.group(1)), int(m.group(2))


def expiry_schedule():
    every = os.getenv("EXPIRY_SCAN_INTERVAL_SECONDS", "").strip()
    if every.isdigit() and int(every) >= 10:
        return float(every)                       # testing only
    hour, minute = scan_time()
    return crontab(hour=hour, minute=minute)      # every day, in TIMEZONE


celery = Celery("grozia", broker=os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0"), include=["app.worker.tasks"])
celery.conf.update(
    timezone=TIMEZONE,
    enable_utc=True,
    task_ignore_result=True,                  # results live in job_runs (the database), not in the broker
    task_acks_late=True,                      # a task lost with a crashed worker is redelivered (the scan is idempotent)
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "expiry-scan-daily": {
            "task": EXPIRY_TASK,
            "schedule": expiry_schedule(),
            "kwargs": {"trigger": "beat"},
            # a run that could not start within 6 hours (worker down) is dropped; the next day's run catches up
            "options": {"expires": 6 * 3600},
        },
    },
)
