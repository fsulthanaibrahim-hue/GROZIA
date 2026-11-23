"""Idempotent schema upgrades for existing databases.

The app creates tables with Base.metadata.create_all, which never alters
tables that already exist. These statements bring an older `customers`
table up to date; they are safe to run on every startup.
"""
from sqlalchemy import text

STATEMENTS = [
    "ALTER TABLE customers ADD COLUMN IF NOT EXISTS phone VARCHAR(15)",
    "ALTER TABLE customers ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT now()",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_customers_phone ON customers (phone)",
]


def run_migrations(engine):
    with engine.begin() as conn:
        for stmt in STATEMENTS:
            conn.execute(text(stmt))
