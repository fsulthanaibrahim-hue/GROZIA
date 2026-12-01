"""The audit log: who did what, written in the same transaction as the change.

Entries are append-only (a database trigger refuses UPDATE and DELETE). Any code that adds a models.AuditLog gets
user_id, role and module filled in automatically (before_insert below), so the older call sites that only pass
user_email / action / details are complete too. New code uses record() to add the entity, old / new values and reason.

Never put passwords, password hashes, tokens or API keys into an entry: sanitize() drops such keys from values.
"""
import re

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app import models

# action name -> module, first match wins (actions are UPPER_SNAKE names)
MODULE_RULES = [
    (r"^(LOGIN|LOGOUT)", "auth"),
    (r"^(STAFF_|ASSIGN_PAGES|CREATE_USER|SEED)", "staff"),
    (r"^SETTINGS_", "settings"),
    (r"^SHIFT_", "shifts"),
    (r"(RETURN)", "returns"),
    (r"(BILL|DISCOUNT_APPROV|PRINT_)", "billing"),
    (r"(PRODUCT|STOCK_|BATCH|DAMAGE)", "inventory"),
    (r"(TRANSFER|ADJUSTMENT_REQUEST)", "inventory"),
    (r"(PURCHASE|GRN|SUPPLIER)", "purchases"),
    (r"(CUSTOMER)", "customers"),
    (r"(EXPENSE|CASH|EXPORT_REPORT|VOID|JOURNAL|LEDGER|PERIOD_)", "accounts"),
    (r"(COMPLAINT)", "complaints"),
    (r"(ALERT)", "alerts"),
    (r"(MESSAGE|NOTIFICATION)", "notifications"),
    (r"^AI_", "ai"),
    (r"^EXPORT_AUDIT", "audit"),
]

MODULES = sorted({m for _, m in MODULE_RULES})

SECRET_KEYS = re.compile(r"(?i)password|hash|token|secret|api_?key")


def module_for(action: str) -> str:
    for pattern, module in MODULE_RULES:
        if re.search(pattern, action or ""):
            return module
    return "other"


def sanitize(value):
    """Copy of a value for the log without secret-looking keys."""
    if isinstance(value, dict):
        return {k: ("[hidden]" if SECRET_KEYS.search(str(k)) else sanitize(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    return value


@event.listens_for(models.AuditLog, "before_insert")
def _complete(mapper, connection, target: models.AuditLog):
    if target.module is None:
        target.module = module_for(target.action)
    if target.user_id is None and target.user_email and target.user_email != "system":
        U = models.User.__table__
        row = connection.execute(select(U.c.id, U.c.role).where(U.c.email == target.user_email)).first()
        if row:
            target.user_id = row.id
            target.role = target.role or row.role


def write_audit(db: Session, user_email: str, action: str, details: str = ""):
    db.add(models.AuditLog(user_email=user_email, action=action, details=details))


def record(db: Session, actor_email: str, action: str, *, details: str = "", entity_type: str | None = None,
           entity_id=None, old=None, new=None, reason: str | None = None, module: str | None = None) -> None:
    db.add(models.AuditLog(user_email=actor_email, action=action, details=details[:2000], module=module,
                           entity_type=entity_type, entity_id=None if entity_id is None else str(entity_id),
                           old_value=sanitize(old), new_value=sanitize(new), reason=reason))
